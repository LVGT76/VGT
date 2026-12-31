"""Relatórios de fecho do mês. Valores em Decimal; notas de crédito contam com sinal negativo.

Contam como vendas: FT, FR, FA, FG, ND (+) e NC (−), sem os documentos anulados. Recibos e documentos
de trabalho (orçamentos, proformas, guias) não entram. POR CONFIRMAR com um contabilista: tratamento fiscal
das facturas de adiantamento (FA) no apuramento do IVA.
"""
import csv
import io
from collections import defaultdict
import calendar
from datetime import date
from decimal import Decimal as D

from sqlalchemy import and_, func, select

from . import db
from .service import RECEIVABLE, balance_of, now_tz

SALES = ("FT", "FR", "FA", "FG", "ND", "NC")
ZERO = D("0.00")


def _sign(doc_type) -> int:
    return -1 if doc_type == "NC" else 1


def _docs(conn, company_id, start, end):
    return conn.execute(select(db.documents).where(and_(
        db.documents.c.company_id == company_id, db.documents.c.document_type.in_(SALES),
        db.documents.c.annulled_at.is_(None), db.documents.c.document_date >= start,
        db.documents.c.document_date <= end)).order_by(db.documents.c.document_date, db.documents.c.id)).mappings().all()


def _lines(conn, ids):
    if not ids:
        return []
    return conn.execute(select(db.document_lines).where(db.document_lines.c.document_id.in_(ids))).mappings().all()


def sales_by_day(conn, company_id, start, end):
    out = defaultdict(lambda: dict(documents=0, net=ZERO, tax=ZERO, gross=ZERO))
    for d in _docs(conn, company_id, start, end):
        r, s = out[d["document_date"]], _sign(d["document_type"])
        r["documents"] += 1
        r["net"] += s * D(str(d["net_total"])); r["tax"] += s * D(str(d["tax_payable"])); r["gross"] += s * D(str(d["gross_total"]))
    return [dict(date=k, **v) for k, v in sorted(out.items())]


def sales_by_product(conn, company_id, start, end):
    docs = {d["id"]: d for d in _docs(conn, company_id, start, end)}
    out = {}
    for l in _lines(conn, list(docs)):
        s = _sign(docs[l["document_id"]]["document_type"])
        r = out.setdefault(l["product_code"], dict(code=l["product_code"], description=l["description"], quantity=D(0), net=ZERO, tax=ZERO))
        r["quantity"] += s * D(str(l["quantity"])); r["net"] += s * D(str(l["net_amount"])); r["tax"] += s * D(str(l["tax_contribution"]))
    rows = [dict(r, gross=r["net"] + r["tax"]) for r in out.values()]
    return sorted(rows, key=lambda r: r["net"], reverse=True)


def margin_by_product(conn, company_id, start, end):
    """Margem por produto = vendas líquidas − quantidade × ÚLTIMO custo de compra (aproximação).
    Produtos sem custo registado aparecem com custo 0 e a marca «sem_custo» para não enganar."""
    cost = {r["code"]: D(str(r["cost_price"])) for r in conn.execute(
        select(db.products.c.code, db.products.c.cost_price).where(db.products.c.company_id == company_id)).mappings()}
    out = []
    for r in sales_by_product(conn, company_id, start, end):
        c = cost.get(r["code"], D(0))
        total_cost = (r["quantity"] * c).quantize(D("0.01"))
        margin = r["net"] - total_cost
        pct = (margin / r["net"] * 100).quantize(D("0.1")) if r["net"] else D(0)
        out.append(dict(code=r["code"], description=r["description"], quantity=r["quantity"], net=r["net"],
                        unit_cost=c, cost=total_cost, margin=margin, margin_pct=pct, sem_custo=(c == 0)))
    return sorted(out, key=lambda x: x["margin"], reverse=True)


def sales_by_customer(conn, company_id, start, end):
    out = {}
    for d in _docs(conn, company_id, start, end):
        s = _sign(d["document_type"])
        r = out.setdefault((d["customer_tax_id"], d["customer_name"]), dict(tax_id=d["customer_tax_id"], name=d["customer_name"], documents=0, net=ZERO, gross=ZERO))
        r["documents"] += 1; r["net"] += s * D(str(d["net_total"])); r["gross"] += s * D(str(d["gross_total"]))
    return sorted(out.values(), key=lambda r: r["gross"], reverse=True)


def vat_summary(conn, company_id, start, end):
    """Base tributável e IVA por taxa/isenção: o resumo que se usa para a declaração periódica."""
    docs = {d["id"]: d for d in _docs(conn, company_id, start, end)}
    out = {}
    for l in _lines(conn, list(docs)):
        s = _sign(docs[l["document_id"]]["document_type"])
        key = (l["tax_type"], str(D(str(l["tax_percentage"])).normalize()), l["tax_exemption_code"] or "")
        r = out.setdefault(key, dict(tax_type=key[0], rate=D(key[1]), exemption=key[2], base=ZERO, tax=ZERO))
        r["base"] += s * D(str(l["net_amount"])); r["tax"] += s * D(str(l["tax_contribution"]))
    return sorted(out.values(), key=lambda r: (r["tax_type"], r["rate"]))


def withholdings(conn, company_id, start, end):
    """Mapa de retenções na fonte: um documento por linha (NC com sinal negativo) e total no fim."""
    rows, tot_base, tot_wh = [], ZERO, ZERO
    for d in _docs(conn, company_id, start, end):
        wh = D(str(d["withholding_total"]))
        if wh <= 0:
            continue
        sg = _sign(d["document_type"])
        base = sg * D(str(d["net_total"]))
        rows.append(dict(date=d["document_date"], document_no=d["document_no"], customer=d["customer_name"],
                         tax_id=d["customer_tax_id"], rate=D(str(d["withholding_rate"])), base=base, withholding=sg * wh))
        tot_base += base; tot_wh += sg * wh
    if rows:
        rows.append(dict(date="", document_no="TOTAL", customer="", tax_id="", rate=None, base=tot_base, withholding=tot_wh))
    return rows


def sales_by_category(conn, company_id, start, end):
    """Vendas por categoria e marca (a classificação vem da ficha do produto)."""
    info = {r["code"]: (r["category"] or "Sem categoria", r["brand"] or "") for r in conn.execute(
        select(db.products.c.code, db.products.c.category, db.products.c.brand).where(db.products.c.company_id == company_id)).mappings()}
    out = {}
    for r in sales_by_product(conn, company_id, start, end):
        cat, brand = info.get(r["code"], ("Sem categoria", ""))
        o = out.setdefault((cat, brand), dict(category=cat, brand=brand, quantity=D(0), net=ZERO, tax=ZERO))
        o["quantity"] += r["quantity"]; o["net"] += r["net"]; o["tax"] += r["tax"]
    rows = [dict(o, gross=o["net"] + o["tax"]) for o in out.values()]
    return sorted(rows, key=lambda x: x["net"], reverse=True)


BUCKETS = (("0-30", 0, 30), ("31-60", 31, 60), ("61-90", 61, 90), (">90", 91, 10**6))


def receivables_aging(conn, company_id, today=None):
    """Valores por receber (FT, ND, FA, FG com saldo), por cliente e idade."""
    today = today or now_tz().date()
    rows = conn.execute(select(db.documents).where(and_(
        db.documents.c.company_id == company_id, db.documents.c.document_type.in_(RECEIVABLE),
        db.documents.c.annulled_at.is_(None))).order_by(db.documents.c.document_date)).mappings().all()
    out = {}
    for d in rows:
        bal = balance_of(conn, dict(d))
        if bal <= 0:
            continue
        age = (today - date.fromisoformat(d["document_date"])).days
        b = next(n for n, lo, hi in BUCKETS if lo <= age <= hi)
        r = out.setdefault(d["customer_name"], dict(customer=d["customer_name"], **{n: ZERO for n, _, _ in BUCKETS}, total=ZERO, overdue=ZERO))
        r[b] += bal; r["total"] += bal
        if d["due_date"] and d["due_date"] < today.isoformat():       # vencida: passou a data de vencimento
            r["overdue"] += bal
    return sorted(out.values(), key=lambda r: r["total"], reverse=True)



TYPE_ORDER = ("FT", "FR", "FA", "FG", "ND", "NC", "RC", "OR", "PP", "GT")


def _number(document_no) -> int:
    return int(document_no.rsplit("/", 1)[-1])


def monthly_closing(conn, company_id, year, month):
    """Quadro único do mês para entregar ao contabilista: vendas, IVA, cobranças, anulações,
    estado perante a AGT e verificações de integridade (numeração sem falhas).
    As dívidas por receber são as de hoje (o saldo não guarda histórico)."""
    last = calendar.monthrange(year, month)[1]
    start, end = f"{year:04d}-{month:02d}-01", f"{year:04d}-{month:02d}-{last:02d}"
    allm = conn.execute(select(db.documents).where(and_(
        db.documents.c.company_id == company_id, db.documents.c.document_date >= start,
        db.documents.c.document_date <= end)).order_by(db.documents.c.id)).mappings().all()
    live = [d for d in allm if d["annulled_at"] is None]

    sales = dict(documents=0, net=ZERO, tax=ZERO, gross=ZERO)
    credits = dict(documents=0, net=ZERO, tax=ZERO, gross=ZERO)
    for d in live:
        if d["document_type"] in SALES:
            t = credits if d["document_type"] == "NC" else sales
            t["documents"] += 1
            t["net"] += D(str(d["net_total"])); t["tax"] += D(str(d["tax_payable"])); t["gross"] += D(str(d["gross_total"]))
    net_result = {k: sales[k] - credits[k] for k in ("net", "tax", "gross")}
    withholding = sum((D(str(d["withholding_total"])) for d in live if d["document_type"] in SALES and d["document_type"] != "NC"), ZERO)

    by_type = []
    for t in sorted({d["document_type"] for d in allm}, key=lambda x: TYPE_ORDER.index(x) if x in TYPE_ORDER else 99):
        ds = [d for d in allm if d["document_type"] == t]
        by_type.append(dict(type=t, issued=len(ds), annulled=sum(1 for d in ds if d["annulled_at"]),
                            gross=sum((D(str(d["gross_total"])) for d in ds if not d["annulled_at"]), ZERO)))

    cash = {}
    for d in live:   # cobrado no mês: factura/recibo e recibos, por forma de pagamento
        if d["document_type"] in ("FR", "RC"):
            m = d["payment_method"] or "NU"
            cash[m] = cash.get(m, ZERO) + D(str(d["gross_total"]))
    collected = [dict(method=m, amount=a) for m, a in sorted(cash.items())]

    agt = {}
    for d in live:
        if d["document_type"] in ("FT", "FR", "NC", "ND", "FA", "FG"):
            agt[d["agt_validation_status"]] = agt.get(d["agt_validation_status"], 0) + 1
    contingency = sum(1 for d in live if d["in_contingency"])

    # numeração: sem buracos dentro do mês, a partir do último número do mês anterior
    gaps = []
    series = {}
    for d in allm:
        series.setdefault(d["series_id"], []).append(d)
    for sid, ds in series.items():
        nums = {_number(d["document_no"]) for d in ds}
        prev = conn.execute(select(db.documents.c.document_no).where(and_(
            db.documents.c.series_id == sid, db.documents.c.document_date < start))).scalars().all()
        first = max((_number(n) for n in prev), default=0) + 1
        missing = sorted(set(range(first, max(nums) + 1)) - nums)
        if missing:
            gaps.append(dict(series=ds[0]["document_no"].rsplit("/", 1)[0], missing=missing[:20]))

    alerts = []
    if agt.get("PENDING"):
        alerts.append(f"{agt['PENDING']} documento(s) por comunicar à AGT.")
    if agt.get("INVALID"):
        alerts.append(f"{agt['INVALID']} documento(s) rejeitado(s) pela AGT: corrigir.")
    if contingency:
        alerts.append(f"{contingency} documento(s) emitido(s) em contingência.")
    if gaps:
        alerts.append("Falhas na numeração: " + "; ".join(f"{g['series']} (faltam {g['missing']})" for g in gaps))
    if not allm:
        alerts.append("Sem documentos neste mês.")

    return dict(period=dict(year=year, month=month, start=start, end=end), sales=sales, credit_notes=credits,
                net_result=net_result, withholding=withholding, by_type=by_type, vat=vat_summary(conn, company_id, start, end),
                collected=collected, agt_status=agt, in_contingency=contingency, numbering_gaps=gaps,
                annulled=[dict(document_no=d["document_no"], reason=d["annulled_reason"], gross=D(str(d["gross_total"])))
                          for d in allm if d["annulled_at"]],
                receivables=receivables_aging(conn, company_id), alerts=alerts)


def home_summary(conn, company_id, today=None):
    """Ecrã inicial: números do dia e do mês, pendentes, dívidas, stock baixo, últimos documentos e primeiros passos."""
    from . import stock
    today = today or now_tz().date()
    t, m0 = today.isoformat(), today.replace(day=1).isoformat()

    def tot(start, end):
        net = gross = ZERO
        n = 0
        for d in _docs(conn, company_id, start, end):
            sg = _sign(d["document_type"])
            net += sg * D(str(d["net_total"])); gross += sg * D(str(d["gross_total"]))
            n += 1 if d["document_type"] != "NC" else 0
        return dict(documents=n, net=net, gross=gross)

    week_start = (today - __import__("datetime").timedelta(days=6)).isoformat()
    by_day = {r["date"]: r["gross"] for r in sales_by_day(conn, company_id, week_start, t)}
    last7 = [dict(date=(today - __import__("datetime").timedelta(days=i)).isoformat()) for i in range(6, -1, -1)]
    for r in last7:
        r["gross"] = by_day.get(r["date"], ZERO)
    c = db.documents.c
    fiscal = ("FT", "FR", "NC", "ND", "FA", "FG")
    pending = conn.execute(select(func.count()).select_from(db.documents).where(and_(
        c.company_id == company_id, c.document_type.in_(fiscal), c.agt_validation_status == "PENDING",
        c.annulled_at.is_(None)))).scalar()
    ar = receivables_aging(conn, company_id, today)
    recent = conn.execute(select(db.documents).where(c.company_id == company_id).order_by(c.id.desc()).limit(6)).mappings().all()
    comp = conn.execute(select(db.companies).where(db.companies.c.id == company_id)).mappings().one()
    has = lambda tbl: bool(conn.execute(select(tbl.c.id).where(tbl.c.company_id == company_id).limit(1)).first())
    ncust = conn.execute(select(func.count()).select_from(db.customers).where(db.customers.c.company_id == company_id)).scalar()
    checklist = [
        dict(key="empresa", done=bool(comp["postal_code"] and comp["email"]), text="Completar os dados da empresa (código postal e e-mail)", view="empresa"),
        dict(key="series", done=has(db.document_series), text="Criar as séries dos documentos", view="series"),
        dict(key="produtos", done=has(db.products), text="Registar produtos ou serviços (ou importar do Excel)", view="produtos"),
        dict(key="clientes", done=ncust > 0, text="Registar clientes (ou importar do Excel)", view="clientes"),
        dict(key="documento", done=has(db.documents), text="Emitir o primeiro documento", view="novo"),
    ]
    td = __import__("datetime").timedelta
    by30 = {r["date"]: r["gross"] for r in sales_by_day(conn, company_id, (today - td(days=29)).isoformat(), t)}
    series30 = [dict(date=(today - td(days=i)).isoformat(), gross=by30.get((today - td(days=i)).isoformat(), ZERO)) for i in range(29, -1, -1)]
    nprod = conn.execute(select(func.count()).select_from(db.products).where(and_(db.products.c.company_id == company_id, db.products.c.active == True))).scalar()  # noqa: E712
    ncust_a = conn.execute(select(func.count()).select_from(db.customers).where(and_(db.customers.c.company_id == company_id, db.customers.c.active == True))).scalar()  # noqa: E712
    labels = {"LOGIN": "Início de sessão", "SETUP": "Instalação", "ISSUE": "Documento emitido", "ANNUL": "Documento anulado", "CREATE_CUSTOMER": "Cliente criado", "UPDATE_CUSTOMER": "Cliente alterado",
              "CREATE_PRODUCT": "Produto criado", "UPDATE_PRODUCT": "Produto alterado", "CREATE_SERIES": "Série criada", "PURCHASE_CREATE": "Compra registada",
              "SUPPLIER_CREATE": "Fornecedor criado", "UPDATE_COMPANY": "Dados da empresa alterados", "IMPORT_CUSTOMERS": "Clientes importados",
              "IMPORT_PRODUCTS": "Produtos importados", "CONTINGENCY_ON": "Contingência activada", "CONTINGENCY_NOTIFIED": "Contingência comunicada à AGT"}
    a = db.audit_logs.c
    acts = conn.execute(select(a.action, a.created_at, db.users.c.full_name).select_from(db.audit_logs.outerjoin(db.users, db.users.c.id == a.user_id))
                        .where(a.company_id == company_id).order_by(a.id.desc()).limit(8)).all()
    activity = [dict(text=labels.get(x[0], x[0].replace("_", " ").capitalize()), at=x[1], user=x[2] or "") for x in acts]
    low = [x for x in stock.levels(conn, company_id) if x["low"]]
    tasks = []
    from .subscriptions import due_count
    n_sub = due_count(conn, company_id)
    if n_sub:
        tasks.append(dict(text=f"{n_sub} avença(s) por emitir", view="avencas", level="amber"))
    if pending:
        tasks.append(dict(text=f"{pending} documento(s) por comunicar à AGT", view="docs", level="amber"))
    if ar:
        tasks.append(dict(text=f"{len(ar)} cliente(s) com valores por receber", view="relatorios", level="amber"))
    if low:
        tasks.append(dict(text=f"{len(low)} produto(s) com stock baixo", view="stock", level="bad"))
    top_products = [dict(description=r["description"], net=r["net"]) for r in sales_by_product(conn, company_id, m0, t)[:5]]
    top_customers = [dict(name=r["name"], gross=r["gross"]) for r in sales_by_customer(conn, company_id, m0, t)[:5]]
    by_type = {}
    for d in _docs(conn, company_id, str(today.year) + "-01-01", t):
        k = d["document_date"][:7]
        by_type.setdefault(k, {}).setdefault(d["document_type"], ZERO)
        by_type[k][d["document_type"]] += _sign(d["document_type"]) * D(str(d["gross_total"]))
    monthly = [dict(month=k, **{tp: v for tp, v in sorted(x.items())}) for k, x in sorted(by_type.items())]
    # comparação com o período anterior (variação mostrada nos cartões do Painel)
    pm_last = today.replace(day=1) - td(days=1)
    pm_first = pm_last.replace(day=1)
    pm_same = pm_first.replace(day=min(today.day, pm_last.day))
    month_prev = tot(pm_first.isoformat(), pm_same.isoformat())
    prev30 = sum((r["gross"] for r in sales_by_day(conn, company_id, (today - td(days=59)).isoformat(), (today - td(days=30)).isoformat())), ZERO)
    return dict(top_products=top_products, top_customers=top_customers, monthly=monthly, month_prev=month_prev, sales30_prev=prev30,
                today=tot(t, t), month=tot(m0, t), last7=last7, series30=series30, sales30=sum((r["gross"] for r in series30), ZERO),
                products_active=nprod, customers_active=ncust_a, activity=activity, tasks=tasks, pending_agt=pending,
                receivables_total=sum((r["total"] for r in ar), ZERO), receivables_customers=len(ar),
                low_stock=[x for x in stock.levels(conn, company_id) if x["low"]][:6],
                recent=[dict(id=d["id"], document_no=d["document_no"], customer_name=d["customer_name"],
                             gross_total=D(str(d["gross_total"])), document_type=d["document_type"],
                             document_date=d["document_date"], annulled=bool(d["annulled_at"]),
                             agt_validation_status=d["agt_validation_status"]) for d in recent],
                checklist=checklist)


REPORTS = {"vendas-dia": sales_by_day, "vendas-produto": sales_by_product, "vendas-cliente": sales_by_customer, "margem": margin_by_product, "iva": vat_summary, "retencoes": withholdings, "vendas-categoria": sales_by_category}


def _safe_cell(v):
    """Excel executa como fórmula o texto que começa por = + - @ : prefixa-se com apóstrofo (nomes vêm de utilizadores)."""
    return "'" + v if isinstance(v, str) and v[:1] in ("=", "+", "-", "@", "\t", "\r") else v


class _SafeWriter:
    def __init__(self, w):
        self._w = w

    def writerow(self, row):
        self._w.writerow([_safe_cell(v) for v in row])


def to_csv(rows) -> bytes:
    """CSV para Excel em português: separador «;» e vírgula decimal, com BOM UTF-8."""
    buf = io.StringIO()
    if rows:
        w = _SafeWriter(csv.writer(buf, delimiter=";"))
        w.writerow(rows[0].keys())
        for r in rows:
            w.writerow([f"{v:f}".replace(".", ",") if isinstance(v, D) else v for v in r.values()])
    return b"\xef\xbb\xbf" + buf.getvalue().encode("utf-8")


def closing_csv(c) -> bytes:
    """O fecho mensal numa só folha de Excel (secção; descrição; valores)."""
    buf = io.StringIO()
    w = _SafeWriter(csv.writer(buf, delimiter=";"))
    f = lambda v: f"{v:f}".replace(".", ",") if isinstance(v, D) else v
    p = c["period"]
    w.writerow(["Fecho mensal", f"{p['year']}-{p['month']:02d}"])
    w.writerow([])
    w.writerow(["Resumo", "Documentos", "Sem IVA", "IVA", "Total"])
    for label, k in (("Vendas", "sales"), ("Notas de crédito", "credit_notes")):
        w.writerow([label, c[k]["documents"], f(c[k]["net"]), f(c[k]["tax"]), f(c[k]["gross"])])
    w.writerow(["Vendas líquidas", "", f(c["net_result"]["net"]), f(c["net_result"]["tax"]), f(c["net_result"]["gross"])])
    w.writerow(["Retenção na fonte", "", "", "", f(c["withholding"])])
    w.writerow([])
    w.writerow(["IVA por taxa", "Taxa %", "Isenção", "Base", "IVA"])
    for r in c["vat"]:
        w.writerow([r["tax_type"], f(r["rate"]), r["exemption"], f(r["base"]), f(r["tax"])])
    w.writerow([])
    w.writerow(["Documentos por tipo", "Emitidos", "Anulados", "Total"])
    for r in c["by_type"]:
        w.writerow([r["type"], r["issued"], r["annulled"], f(r["gross"])])
    w.writerow([])
    w.writerow(["Cobrado no mês", "Forma", "Valor"])
    for r in c["collected"]:
        w.writerow(["", r["method"], f(r["amount"])])
    w.writerow([])
    w.writerow(["Por receber (hoje)", "Total"])
    for r in c["receivables"]:
        w.writerow([r["customer"], f(r["total"])])
    w.writerow([])
    w.writerow(["Alertas"])
    for a in c["alerts"] or ["Sem alertas."]:
        w.writerow([a])
    return b"\xef\xbb\xbf" + buf.getvalue().encode("utf-8")
