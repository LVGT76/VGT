"""Extracto de vendas (PDF A4 horizontal), no desenho do modelo: uma linha por documento, totais a transportar
entre páginas e quadro de resumo no fim.

Entram FT, FR, FA, FG, ND (crédito) e NC (débito). Anulados aparecem como «Anulada» e não somam.
Não inclui «Imposto de Selo»: o modelo mostra-o mas não há regra confirmada para o calcular (POR CONFIRMAR).
"""
import io
from decimal import Decimal as D
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from sqlalchemy import and_, select

from . import db
from .render import num
from .reports import SALES

ZERO = D("0.00")


def sales_extract(conn, company_id, start, end):
    docs = conn.execute(select(db.documents).where(and_(
        db.documents.c.company_id == company_id, db.documents.c.document_type.in_(SALES),
        db.documents.c.document_date >= start, db.documents.c.document_date <= end))
        .order_by(db.documents.c.document_date, db.documents.c.id)).mappings().all()
    disc, taxed = {}, {}
    if docs:
        for l in conn.execute(select(db.document_lines).where(db.document_lines.c.document_id.in_([d["id"] for d in docs]))).mappings():
            disc[l["document_id"]] = disc.get(l["document_id"], ZERO) + D(str(l["discount"]))
            if D(str(l["tax_percentage"])) > 0:
                taxed[l["document_id"]] = taxed.get(l["document_id"], ZERO) + D(str(l["net_amount"]))
    rows, tot = [], dict(net=ZERO, discount=ZERO, tax=ZERO, withholding=ZERO, wh_base=ZERO, credit=ZERO, debit=ZERO, taxable=ZERO, gross=ZERO, count=0)
    for d in docs:
        annulled = bool(d["annulled_at"])
        nc = d["document_type"] == "NC"
        r = dict(no=d["document_no"], date=d["document_date"], customer=d["customer_name"], status="Anulada" if annulled else "Activa",
                 net=D(str(d["net_total"])), discount=disc.get(d["id"], ZERO), tax=D(str(d["tax_payable"])), withholding=D(str(d["withholding_total"])),
                 credit=ZERO if nc else D(str(d["gross_total"])), debit=D(str(d["gross_total"])) if nc else ZERO)
        r["total"] = r["credit"] - r["debit"]
        rows.append(r)
        if annulled:
            continue
        s = -1 if nc else 1
        tot["count"] += 1
        tot["net"] += s * r["net"]; tot["discount"] += s * r["discount"]; tot["tax"] += s * r["tax"]
        tot["withholding"] += s * r["withholding"]
        if r["withholding"] > 0:
            tot["wh_base"] += s * r["net"]
        tot["credit"] += r["credit"]; tot["debit"] += r["debit"]; tot["taxable"] += s * taxed.get(d["id"], ZERO)
    tot["gross"] = tot["credit"] - tot["debit"]
    return rows, tot


def _fmt(d):
    return f"{d[8:10]}/{d[5:7]}/{d[:4]}"


def extract_pdf(company, rows, tot, start, end, validation_number="", printed_at="", first=17, other=21):
    ss = getSampleStyleSheet()
    n = ParagraphStyle("n", parent=ss["Normal"], fontSize=7.5, leading=9)
    b = ParagraphStyle("b", parent=n, fontName="Helvetica-Bold")
    r = ParagraphStyle("r", parent=n, alignment=2, fontName="Helvetica-Bold")
    out = io.BytesIO()
    doc = SimpleDocTemplate(out, pagesize=landscape(A4), leftMargin=10 * mm, rightMargin=10 * mm, topMargin=8 * mm, bottomMargin=8 * mm,
                            title="Extracto de vendas", author=company["name"])
    W = landscape(A4)[0] - 20 * mm
    chunks, i, size = [], 0, first
    while i < len(rows) or not chunks:
        chunks.append(rows[i:i + size]); i += size; size = other
    pages = len(chunks)
    addr = ", ".join(x for x in (company.get("address"), company.get("city")) if x)
    prov = company.get("province")
    head_txt = (f"<b>{escape(company['name'])}</b><br/><b>NIF: {escape(company['tax_registration_number'])}</b><br/>"
                + (f"<b>Província: {escape(prov)}</b><br/>" if prov else "") + f"<b>Endereço: {escape(addr)}</b><br/>"
                + (f"<b>Tel: {escape(company['phone'])}</b><br/>" if company.get("phone") else "") + f"<b>{escape(prov or '')}{' - ' if prov else ''}Angola</b>")
    prog = (f"Processado por programa validado Nº {validation_number}" if validation_number else "Processado por programa sem validação AGT")
    cols = ["Nº Doc", "Data", "Cliente", "Estado", "Valor da Venda", "Descontos", "Imposto (IVA)", "Retenção", "Crédito", "Débito", "V. Total"]
    cw = [34 * mm, 18 * mm, 58 * mm, 16 * mm, 26 * mm, 20 * mm, 24 * mm, 20 * mm, 26 * mm, 20 * mm, 26 * mm]
    scale = W / sum(cw); cw = [c * scale for c in cw]
    story, carried = [], ZERO
    for p, chunk in enumerate(chunks, start=1):
        hdr = Table([[Paragraph(head_txt, n), Paragraph(f"<b>Pág {p} / {pages}</b> &nbsp; <b>Impresso:</b> {printed_at}<br/><br/><br/><b>Extracto de todas vendas de: {_fmt(start)} a {_fmt(end)}</b>",
                                                       ParagraphStyle("hr", parent=n, alignment=2, fontSize=8))]], colWidths=[W * 0.5, W * 0.5])
        hdr.setStyle(TableStyle([("LINEBELOW", (0, 0), (-1, 0), 1.5, colors.black), ("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0)]))
        story += [hdr, Spacer(1, 4)]
        if carried:
            story.append(Paragraph(f"Total transportado: {num(carried)}", r))
        data = [cols] + [[x["no"], _fmt(x["date"]), Paragraph(escape(x["customer"]), n), x["status"], num(x["net"]), num(x["discount"]), num(x["tax"]),
                          num(x["withholding"]), num(x["credit"]), num(x["debit"]), num(x["total"])] for x in chunk]
        t = Table(data, colWidths=cw, repeatRows=1)
        t.setStyle(TableStyle([("FONTSIZE", (0, 0), (-1, -1), 7.5), ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                               ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#d9d9d9")), ("ALIGN", (4, 0), (-1, -1), "RIGHT"),
                               ("LINEBELOW", (0, 1), (-1, -1), 0.3, colors.lightgrey), ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]))
        story.append(t)
        carried += sum((x["total"] for x in chunk if x["status"] == "Activa"), ZERO)
        story.append(Spacer(1, 4))
        if p < pages:
            story += [Paragraph(f"Total a transportar: {num(carried)}", r), Spacer(1, 6), Paragraph(prog, n), PageBreak()]
        else:
            story += [Paragraph(f"Nº Doc: {tot['count']}", n), Spacer(1, 10), Paragraph(prog, n), Spacer(1, 3)]
            cells = [[f"TOTAL DAS VENDAS: {num(tot['net'])}", f"IVA COLETÁVEL: {num(tot['taxable'])}", f"TOTAL IVA: {num(tot['tax'])}Kz", f"TOTAL LÍQUIDO+IVA: {num(tot['gross'])}"],
                     [f"RETENÇÃO TRIBUTÁVEL: {num(tot['wh_base'])}", f"TOTAL DE RETENÇÃO: {num(tot['withholding'])}Kz", f"TOTAL DESCONTOS: {num(tot['discount'])}Kz", f"TOTAL LÍQUIDO: {num(tot['net'])}Kz"],
                     [f"TOTAL CRÉDITO: {num(tot['credit'])}", f"TOTAL DÉBITO: {num(tot['debit'])}", "DESCONTO FINANCEIRO: 0,00Kz", ""]]
            q = Table(cells, colWidths=[W / 4] * 4)
            q.setStyle(TableStyle([("FONTSIZE", (0, 0), (-1, -1), 8), ("FONTNAME", (0, 0), (-1, -1), "Helvetica-Bold"), ("BOX", (0, 0), (-1, -1), 1, colors.black),
                                   ("INNERGRID", (0, 0), (-1, -1), 0.5, colors.black), ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]))
            story += [q, Spacer(1, 4), Paragraph("Anulados não somam. Notas de crédito subtraem. Recibos e documentos sem valor fiscal não entram.", n)]
    doc.build(story)
    return out.getvalue()
