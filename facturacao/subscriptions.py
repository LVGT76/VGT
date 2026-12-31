"""Avenças: facturas que se repetem (renda, manutenção, contabilidade mensal...).

O programa NUNCA emite sozinho: mostra as avenças «a emitir» e uma pessoa confirma. Cada emissão é uma factura normal
(com hash, série e comunicação à AGT). Se faltarem períodos, cada confirmação emite um período.
"""
import calendar
from datetime import date
from decimal import Decimal as D
from typing import Optional

from sqlalchemy import and_, func, insert, select, update

from . import db, service


class SubscriptionError(Exception):
    pass


def add_months(d: date, n: int, day: int) -> date:
    m = d.month - 1 + n
    y, m = d.year + m // 12, m % 12 + 1
    return date(y, m, min(day, calendar.monthrange(y, m)[1]))


def create(conn, company_id, user_id, customer_id, title, items, every_months=1, day_of_month=1, start_date=None,
           end_date=None, payment_days=None, withholding_rate=D("0"), notes=None):
    title = (title or "").strip()
    if not title:
        raise SubscriptionError("Dê um nome à avença (ex.: «Avença mensal de contabilidade»).")
    if every_months not in (1, 2, 3, 6, 12):
        raise SubscriptionError("Periodicidade inválida (1, 2, 3, 6 ou 12 meses).")
    if not 1 <= day_of_month <= 28:
        raise SubscriptionError("O dia do mês tem de estar entre 1 e 28.")
    if payment_days is not None and not 0 <= payment_days <= 365:
        raise SubscriptionError("Prazo de pagamento inválido.")
    if not conn.execute(select(db.customers.c.id).where(and_(db.customers.c.id == customer_id, db.customers.c.company_id == company_id))).first():
        raise SubscriptionError("Cliente não encontrado.")
    if not items:
        raise SubscriptionError("A avença precisa de pelo menos uma linha.")
    try:
        start = date.fromisoformat(start_date) if start_date else service.now_tz().date()
        end = date.fromisoformat(end_date) if end_date else None
    except ValueError:
        raise SubscriptionError("Datas inválidas (AAAA-MM-DD).")
    if end and end < start:
        raise SubscriptionError("A data final é anterior à primeira emissão.")
    for it in items:
        if D(str(it["quantity"])) <= 0:
            raise SubscriptionError("A quantidade tem de ser positiva.")
        if not conn.execute(select(db.products.c.id).where(and_(db.products.c.id == it["product_id"], db.products.c.company_id == company_id))).first():
            raise SubscriptionError("Produto não encontrado.")
    sid = conn.execute(insert(db.subscriptions).values(
        company_id=company_id, customer_id=customer_id, title=title[:120], every_months=every_months, day_of_month=day_of_month,
        next_date=start.isoformat(), end_date=end.isoformat() if end else None, payment_days=payment_days,
        withholding_rate=withholding_rate, notes=(notes or "").strip()[:200] or None, active=True, created_by=user_id,
        created_at=service.now_tz().isoformat())).inserted_primary_key[0]
    for it in items:
        conn.execute(insert(db.subscription_items).values(subscription_id=sid, product_id=it["product_id"], quantity=D(str(it["quantity"])),
                                                          unit_price=D(str(it["unit_price"])) if it.get("unit_price") is not None else None,
                                                          discount=D(str(it["discount"])) if it.get("discount") is not None else None))
    service.audit(conn, company_id, user_id, "SUBSCRIPTION_CREATE", "subscription", sid, None)
    return sid


def list_all(conn, company_id, today: Optional[date] = None):
    today = today or service.now_tz().date()
    s = db.subscriptions.c
    out = []
    for r in conn.execute(select(db.subscriptions, db.customers.c.name.label("customer_name"))
                          .join(db.customers, db.customers.c.id == db.subscriptions.c.customer_id)
                          .where(s.company_id == company_id).order_by(s.active.desc(), s.next_date)).mappings():
        d = dict(r)
        d["items"] = [dict(i) for i in conn.execute(
            select(db.subscription_items, db.products.c.description, db.products.c.code)
            .join(db.products, db.products.c.id == db.subscription_items.c.product_id)
            .where(db.subscription_items.c.subscription_id == r["id"])).mappings()]
        d["due"] = bool(r["active"] and r["next_date"] <= today.isoformat())
        out.append(d)
    return out


def set_active(conn, company_id, user_id, sid, active):
    s = db.subscriptions.c
    if conn.execute(update(db.subscriptions).where(and_(s.id == sid, s.company_id == company_id)).values(active=bool(active))).rowcount == 0:
        raise SubscriptionError("Avença não encontrada.")
    service.audit(conn, company_id, user_id, "SUBSCRIPTION_ACTIVATE" if active else "SUBSCRIPTION_DEACTIVATE", "subscription", sid, None)


def run(conn, cfg, keys, company_id, user_id, ids=None, today: Optional[date] = None):
    """Emite uma factura por cada avença a emitir (ou só as indicadas). Cada uma é independente: se uma falhar, as outras seguem."""
    today = today or service.now_tz().date()
    results = []
    for sub in list_all(conn, company_id, today):
        if not sub["due"] or (ids is not None and sub["id"] not in ids):
            continue
        period = date.fromisoformat(sub["next_date"])
        items = [dict(product_id=i["product_id"], quantity=i["quantity"],
                      **({"unit_price": i["unit_price"]} if i["unit_price"] is not None else {}),
                      **({"discount": i["discount"]} if i["discount"] is not None else {})) for i in sub["items"]]
        note = f"Avença: {sub['title']} — {period.month:02d}/{period.year}" + (f". {sub['notes']}" if sub["notes"] else "")
        try:
            with conn.begin_nested():
                doc_id = service.issue_document(conn, cfg, keys, company_id, user_id, "FT", items, sub["customer_id"],
                                                sub["withholding_rate"], notes=note[:300], payment_days=sub["payment_days"])
                nxt = add_months(period, sub["every_months"], sub["day_of_month"])
                ended = bool(sub["end_date"] and nxt.isoformat() > sub["end_date"])
                conn.execute(update(db.subscriptions).where(db.subscriptions.c.id == sub["id"]).values(
                    next_date=nxt.isoformat(), last_document_id=doc_id, active=not ended))
            results.append(dict(id=sub["id"], title=sub["title"], ok=True, document_id=doc_id, ended=ended))
        except service.ServiceError as e:
            results.append(dict(id=sub["id"], title=sub["title"], ok=False, error=str(e)))
    return results


def due_count(conn, company_id, today=None):
    today = (today or service.now_tz().date()).isoformat()
    s = db.subscriptions.c
    return conn.execute(select(func.count()).select_from(db.subscriptions)
                        .where(and_(s.company_id == company_id, s.active == True, s.next_date <= today))).scalar()  # noqa: E712
