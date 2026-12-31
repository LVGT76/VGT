"""Extracto de conta corrente de um cliente: facturas e notas de débito (débito), notas de crédito e recibos (crédito).

Só entra o que cria ou reduz dívida: FT, ND, FA e FG (débito), RC e NC sobre esses documentos (crédito).
A factura-recibo (FR) é paga na hora e fica de fora; documentos anulados também.
"""
import io
from decimal import Decimal as D
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from sqlalchemy import and_, select

from . import db
from .render import num

ZERO = D("0.00")
DEBIT = ("FT", "ND", "FA", "FG")


class StatementError(Exception):
    pass


def customer_statement(conn, company_id, customer_id, start, end):
    cust = conn.execute(select(db.customers).where(and_(db.customers.c.id == customer_id,
                                                        db.customers.c.company_id == company_id))).mappings().first()
    if not cust:
        raise StatementError("Cliente não encontrado.")
    c = db.documents.c
    docs = conn.execute(select(db.documents).where(and_(c.company_id == company_id, c.customer_id == customer_id,
                        c.document_type.in_(DEBIT + ("NC", "RC")))).order_by(c.document_date, c.id)).mappings().all()
    by_id = {d["id"]: d for d in docs}
    ref_cache = {}

    def ref_doc(d):
        rid = d["reference_document_id"]
        if rid in by_id:
            return by_id[rid]
        if rid not in ref_cache:
            ref_cache[rid] = conn.execute(select(db.documents).where(c.id == rid)).mappings().first()
        return ref_cache[rid]

    movs = []
    for d in docs:
        if d["annulled_at"]:
            continue
        t = d["document_type"]
        g = D(str(d["gross_total"]))
        if t in DEBIT:
            movs.append((d, g, ZERO))
        else:
            ref = ref_doc(d)
            if ref and ref["document_type"] in DEBIT and not ref["annulled_at"]:
                movs.append((d, ZERO, g))
    opening = sum((db_ - cr for d, db_, cr in movs if d["document_date"] < start), ZERO)
    bal, lines, td, tc = opening, [], ZERO, ZERO
    for d, debit, credit in movs:
        if not (start <= d["document_date"] <= end):
            continue
        bal += debit - credit
        td += debit; tc += credit
        lines.append(dict(date=d["document_date"], document_id=d["id"], document_no=d["document_no"], type=d["document_type"],
                          due_date=d["due_date"], debit=debit, credit=credit, balance=bal,
                          reference=(ref_doc(d)["document_no"] if d["document_type"] in ("NC", "RC") and ref_doc(d) else None)))
    return dict(customer=dict(id=cust["id"], name=cust["name"], tax_id=cust["tax_id"], address=cust["address"]), start=start, end=end,
                opening=opening, lines=lines, total_debit=td, total_credit=tc, closing=bal)


NAMES = {"FT": "Factura", "ND": "Nota de débito", "FA": "Factura de adiantamento", "FG": "Factura global", "NC": "Nota de crédito", "RC": "Recibo"}


def _f(d):
    return f"{d[8:10]}/{d[5:7]}/{d[:4]}" if d else ""


def statement_pdf(company, st, validation_number="", printed_at=""):
    ss = getSampleStyleSheet()
    n = ParagraphStyle("n", parent=ss["Normal"], fontSize=8, leading=10)
    out = io.BytesIO()
    doc = SimpleDocTemplate(out, pagesize=A4, leftMargin=14 * mm, rightMargin=14 * mm, topMargin=12 * mm, bottomMargin=14 * mm,
                            title="Extracto de conta corrente", author=company["name"])
    W = A4[0] - 28 * mm
    cu = st["customer"]
    head = Table([[Paragraph(f"<b>{escape(company['name'])}</b><br/>NIF: {escape(company['tax_registration_number'])}<br/>"
                             f"{escape(', '.join(x for x in (company.get('address'), company.get('city')) if x))}", n),
                   Paragraph(f"<b>EXTRACTO DE CONTA CORRENTE</b><br/>Período: {_f(st['start'])} a {_f(st['end'])}<br/>Impresso: {printed_at}",
                             ParagraphStyle("hr", parent=n, alignment=2))]], colWidths=[W * 0.55, W * 0.45])
    head.setStyle(TableStyle([("LINEBELOW", (0, 0), (-1, 0), 1.2, colors.black), ("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0)]))
    story = [head, Spacer(1, 6),
             Paragraph(f"<b>Cliente:</b> {escape(cu['name'])} &nbsp; <b>NIF:</b> {escape(cu['tax_id'] or '')}<br/>{escape(cu['address'] or '')}", n), Spacer(1, 8)]
    rows = [["Data", "Documento", "Tipo", "Vencimento", "Débito", "Crédito", "Saldo"],
            ["", "Saldo anterior", "", "", "", "", num(st["opening"])]]
    for l in st["lines"]:
        doc_txt = l["document_no"] + (f" (ref. {l['reference']})" if l["reference"] else "")
        rows.append([_f(l["date"]), Paragraph(escape(doc_txt), n), NAMES.get(l["type"], l["type"]), _f(l["due_date"]),
                     num(l["debit"]) if l["debit"] else "", num(l["credit"]) if l["credit"] else "", num(l["balance"])])
    rows.append(["", "TOTAIS", "", "", num(st["total_debit"]), num(st["total_credit"]), num(st["closing"])])
    cw = [20 * mm, 52 * mm, 30 * mm, 22 * mm, 22 * mm, 22 * mm, 24 * mm]
    s = W / sum(cw)
    t = Table(rows, colWidths=[c * s for c in cw], repeatRows=1)
    t.setStyle(TableStyle([("FONTSIZE", (0, 0), (-1, -1), 8), ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"), ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
                           ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#d9d9d9")), ("ALIGN", (4, 0), (-1, -1), "RIGHT"),
                           ("LINEBELOW", (0, 1), (-1, -2), 0.3, colors.lightgrey), ("LINEABOVE", (0, -1), (-1, -1), 1, colors.black), ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]))
    story += [t, Spacer(1, 10), Paragraph(f"<b>Saldo em dívida em {_f(st['end'])}: {num(st['closing'])} Kz</b>", n), Spacer(1, 4),
              Paragraph("Débito: facturas e notas de débito. Crédito: recibos e notas de crédito. Facturas-recibo (pagas na hora) e documentos anulados não entram.", n),
              Spacer(1, 4), Paragraph(f"Processado por programa validado Nº {validation_number}" if validation_number else "Processado por programa sem validação AGT", n)]
    doc.build(story)
    return out.getvalue()
