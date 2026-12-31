"""PDF do documento (reportlab), com as mesmas menções obrigatórias que a versão HTML."""
import base64
import io
import re
from decimal import Decimal as D

import qrcode
from qrcode.constants import ERROR_CORRECT_M
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.platypus import Image, Paragraph, Spacer, Table, TableStyle
from xml.sax.saxutils import escape

from . import rates
from .agt import qr_url
from .crypto import print_line
from .render import CONTINGENCY_NOTE, PAYMENT_NAMES, WORKING, WORKING_NOTE, TYPE_NAMES


def _qr_image(document_no: str) -> Image:
    qr = qrcode.QRCode(error_correction=ERROR_CORRECT_M, box_size=10, border=2)
    qr.add_data(qr_url(document_no).encode("utf-8"))
    qr.make(fit=True)
    buf = io.BytesIO()
    qr.make_image(fill_color="black", back_color="white").convert("RGB").resize((350, 350)).save(buf, format="PNG")
    buf.seek(0)
    return Image(buf, width=32 * mm, height=32 * mm)


def _logo(company):
    m = re.fullmatch(r"data:image/(?:png|jpeg);base64,([A-Za-z0-9+/=]+)", company.get("logo") or "")
    if not m:
        return None
    try:
        raw = base64.b64decode(m.group(1), validate=True)
        w, h = ImageReader(io.BytesIO(raw)).getSize()
    except Exception:
        return None
    height = min(18 * mm, 18 * mm)
    width = height * w / h
    if width > 55 * mm:
        width, height = 55 * mm, 55 * mm * h / w
    return Image(io.BytesIO(raw), width=width, height=height, hAlign="LEFT")


class _Numbered:
    """Canvas que escreve «Pág x / y» no canto superior direito (precisa de saber o total de páginas)."""

    @staticmethod
    def make():
        from reportlab.pdfgen import canvas

        class C(canvas.Canvas):
            def __init__(self, *a, **k):
                super().__init__(*a, **k)
                self._saved = []

            def showPage(self):
                self._saved.append(dict(self.__dict__))
                self._startPage()

            def save(self):
                total = len(self._saved)
                for st in self._saved:
                    self.__dict__.update(st)
                    self.setFont("Helvetica-Bold", 7.5)
                    self.drawRightString(A4[0] - 15 * mm, A4[1] - 8 * mm, f"Pág {self._pageNumber} / {total}")
                    super().showPage()
                super().save()
        return C


def render_pdf(company: dict, doc: dict, lines: list, validation_number: str, prints_before: int,
               reference_no: str = "", extra: dict = None) -> bytes:
    """A4 no desenho do modelo: emitente, caixa do cliente, tabela de linhas e rodapé com resumo de IVA e totais."""
    from datetime import datetime
    from reportlab.platypus import BaseDocTemplate, Frame, FrameBreak, PageTemplate
    from .render import company_lines_plain, customer_lines_plain, doc_numbers, num
    extra = dict(extra or {})
    printed = extra.get("printed_at") or datetime.now().strftime("%d-%m-%Y %H:%M:%S")
    validated = bool(validation_number)
    ss = getSampleStyleSheet()
    normal = ParagraphStyle("n", parent=ss["Normal"], fontSize=8, leading=10)
    small = ParagraphStyle("s", parent=normal, fontSize=7, leading=8.5)
    warn = ParagraphStyle("w", parent=normal, fontSize=8.5, textColor=colors.HexColor("#b03a2e"), alignment=1, fontName="Helvetica-Bold")
    right = ParagraphStyle("r", parent=normal, alignment=2)
    bold = ParagraphStyle("b", parent=normal, fontName="Helvetica-Bold")
    color = company.get("brand_color") if re.fullmatch(r"#[0-9a-fA-F]{6}", company.get("brand_color") or "") else "#000000"
    n = doc_numbers(doc, lines)
    out = io.BytesIO()
    W = A4[0] - 30 * mm
    foot_h = 92 * mm
    d = BaseDocTemplate(out, pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm, topMargin=12 * mm, bottomMargin=12 * mm,
                        title=doc["document_no"], author=company["name"])
    main = Frame(15 * mm, 12 * mm + foot_h, W, A4[1] - 24 * mm - foot_h, id="main", leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)
    foot = Frame(15 * mm, 12 * mm, W, foot_h, id="foot", leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)
    d.addPageTemplates([PageTemplate(id="a4", frames=[main, foot])])

    story = []
    if not validated:
        story += [Paragraph("SOFTWARE SEM NÚMERO DE VALIDAÇÃO DA AGT. ESTE DOCUMENTO NÃO TEM VALIDADE FISCAL.", warn), Spacer(1, 3)]
    if doc["document_type"] in WORKING:
        story += [Paragraph(WORKING_NOTE, warn), Spacer(1, 3)]
    if doc.get("annulled_at"):
        story += [Paragraph(escape(f"DOCUMENTO ANULADO EM {doc['annulled_at'][:10]}: {doc.get('annulled_reason') or ''}").upper(), warn), Spacer(1, 3)]
    if doc.get("in_contingency"):
        story += [Paragraph(CONTINGENCY_NOTE.upper(), warn), Spacer(1, 3)]
    copy_note = "ORIGINAL" if prints_before == 0 else "2.ª VIA, EM CONFORMIDADE COM A ORIGINAL"
    logo = _logo(company)
    emit = Paragraph(company_lines_plain(company), normal)
    qr = "" if doc["document_type"] in WORKING else _qr_image(doc["document_no"])
    box = Table([[Paragraph(customer_lines_plain(doc, extra), normal)]], colWidths=[W * 0.5], rowHeights=[26 * mm])
    box.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.8, colors.black), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    top_right = Table([[Paragraph(f"<b>{copy_note}</b>", normal), qr]], colWidths=[W * 0.5 - 22 * mm, 22 * mm])
    top_right.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("ALIGN", (1, 0), (1, 0), "RIGHT"),
                                   ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0)]))
    qr_w = 20 * mm
    if qr:
        qr.drawWidth = qr.drawHeight = qr_w
    ref = Paragraph(f"<b>REF: {doc['document_date'][:4]}{doc['document_date'][5:7]}|{doc['id']}</b>", right)
    head = Table([[[logo, emit] if logo else emit, [top_right, Spacer(1, 2), box, Spacer(1, 2), ref]]], colWidths=[W * 0.5, W * 0.5])
    head.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0)]))
    entry = doc["system_entry_date"]
    e_date, e_time = (entry[:10], entry[11:19]) if len(entry) >= 19 else (doc["document_date"], "")
    title = Table([[Paragraph(f"<font size=14 color='{color}'><b>{TYPE_NAMES.get(doc['document_type'], doc['document_type']).upper()}</b></font>", normal),
                    Paragraph(f"<font size=11><b>Data de Emissão:</b> {e_date}   <b>{e_time}</b></font>", right)]], colWidths=[W * 0.5, W * 0.5])
    title.setStyle(TableStyle([("LINEBELOW", (0, 0), (-1, 0), 1.2, colors.black), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                               ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0)]))
    meta = Table([[Paragraph("<b>Nº de Documento</b>", normal), Paragraph("<b>Data de vencimento</b>", normal), Paragraph("<b>Doc. de Origem</b>", normal)],
                  [Paragraph(escape(doc["document_no"]), normal), Paragraph(doc["document_date"], normal), Paragraph(escape(reference_no or ""), normal)]],
                 colWidths=[W * 0.4, W * 0.3, W * 0.3])
    meta.setStyle(TableStyle([("LINEBELOW", (0, 0), (-1, 0), 0.6, colors.black), ("LEFTPADDING", (0, 0), (-1, -1), 0)]))
    story += [head, Spacer(1, 4), title, Spacer(1, 6), meta, Spacer(1, 6)]
    if doc["document_type"] in ("NC", "ND"):
        story.append(Paragraph(f"Referente a {escape(reference_no)}. Motivo: {escape(doc['reason'] or '')}", normal))
    elif doc["document_type"] in ("FG", "GT"):
        story.append(Paragraph(escape(doc["reason"] or ""), normal))
    elif doc["document_type"] == "RC":
        story.append(Paragraph(f"Pagamento da factura <b>{escape(reference_no)}</b>. Meio de pagamento: {escape(doc['reason'] or '')}", normal))
    story.append(Spacer(1, 3))
    if lines:
        data = [["Código", "Descrição", "Qtde", "P.Unit", "Desc%", "Taxa%", "Motivo Isenção", "Total"]]
        for l in lines:
            qty, up, disc = D(str(l["quantity"])), D(str(l["unit_price"])), D(str(l["discount"]))
            dp = disc / (qty * up) * 100 if qty * up else D(0)
            data.append([Paragraph(escape(l["product_code"]), small), Paragraph(escape(l["description"]), small), num(qty), num(up), num(dp),
                         num(l["tax_percentage"]), l["tax_exemption_code"] or "" if D(str(l["tax_percentage"])) == 0 else "",
                         num(D(str(l["net_amount"])) + D(str(l["tax_contribution"])))])
        t = Table(data, colWidths=[18 * mm, 62 * mm, 14 * mm, 22 * mm, 12 * mm, 12 * mm, 20 * mm, 20 * mm], repeatRows=1)
        t.setStyle(TableStyle([("FONTSIZE", (0, 0), (-1, -1), 7), ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                               ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#d9d9d9")), ("ALIGN", (2, 0), (5, -1), "RIGHT"),
                               ("ALIGN", (7, 0), (7, -1), "RIGHT"), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                               ("LEFTPADDING", (0, 0), (-1, -1), 3), ("RIGHTPADDING", (0, 0), (-1, -1), 3)]))
        story.append(t)
    story.append(FrameBreak())

    # ---- rodapé ----
    if doc.get("due_date"):
        from .render import terms_line
        story += [Paragraph(escape(terms_line(doc)), normal), Spacer(1, 3)]
    if doc.get("notes"):
        story += [Paragraph(escape(doc["notes"]).replace("\n", "<br/>"), normal), Spacer(1, 4)]
    story.append(Table([[Paragraph(escape(extra.get("regime") or rates.regime_mention(lines)), small),
                         Paragraph(f"Os bens/serviços colocados à disposição do adquirente no local da compra a {e_date} {e_time}", ParagraphStyle("rs", parent=small, alignment=2))]],
                       colWidths=[W * 0.3, W * 0.7], style=[("LINEABOVE", (0, 0), (-1, 0), 1.2, colors.black), ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0)]))
    wh_on = n["withholding"] > 0
    tx = [["Taxa", "Base de Incidência", "Montante de Imposto"]]
    tx += [[f"{num(t)}%", f"Kz {num(b)}", f"Kz {num(i)}"] for t, (b, i) in n["taxes"]]
    tx += [["Retenção", "", ""], [f"{num(doc['withholding_rate']) if wh_on else '0,00'}%", f"Kz {num(doc['net_total']) if wh_on else '0,00'}", f"Kz {num(n['withholding'])}"],
           ["Meio de Pagamento", "", "Operador"], [PAYMENT_NAMES.get(doc.get("payment_method") or "", "").upper(), "", extra.get("operator", "")]]
    left_t = Table(tx, colWidths=[28 * mm, 34 * mm, 30 * mm])
    bold_rows = [0, len(n["taxes"]) + 1, len(n["taxes"]) + 3]
    left_t.setStyle(TableStyle([("FONTSIZE", (0, 0), (-1, -1), 7.5)] + [("FONTNAME", (0, r), (-1, r), "Helvetica-Bold") for r in bold_rows]
                                + [("LINEBELOW", (0, r), (-1, r), 0.5, colors.black) for r in bold_rows] + [("LEFTPADDING", (0, 0), (-1, -1), 0)]))
    sm = [["Resumo", ""], ["Total S/ Desconto", num(n["before"])], ["Desconto Comercial:", num(n["discount"])], ["Desconto Financeiro", "0,00"],
          ["Total S/ Imposto:", num(doc["net_total"])], ["Total de Imposto:", num(doc["tax_payable"])], ["Total Retenção:", num(n["withholding"])],
          ["Total a Pagar:", num(n["to_pay"])]]
    right_t = Table(sm, colWidths=[52 * mm, 36 * mm])
    right_t.setStyle(TableStyle([("FONTSIZE", (0, 0), (-1, -1), 8), ("ALIGN", (1, 0), (1, -1), "RIGHT"), ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                                 ("LINEBELOW", (0, 0), (-1, 0), 0.5, colors.black), ("FONTNAME", (0, 1), (-1, 1), "Helvetica-Bold"),
                                 ("FONTNAME", (0, 4), (-1, 4), "Helvetica-Bold"), ("FONTNAME", (0, 7), (-1, 7), "Helvetica-Bold"),
                                 ("FONTSIZE", (0, 7), (-1, 7), 10), ("LINEABOVE", (0, 7), (-1, 7), 0.8, colors.black)]))
    story.append(Table([[left_t, right_t]], colWidths=[W * 0.52, W * 0.48], style=[("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                                                                                 ("LINEABOVE", (0, 0), (-1, 0), 0.3, colors.white)]))
    prog = (print_line(doc["hash"], validation_number) if validated
            else f"{doc['hash_control']}-Processado por programa sem validação AGT")
    story += [Spacer(1, 4), Paragraph(escape(prog), small)]
    if doc["document_type"] == "NC":
        story += [Spacer(1, 6), Paragraph("Ciência do adquirente (nome, assinatura e NIF, ou carimbo): ________________________________", small)]
    story.append(Table([[Paragraph(f"<b>Valor extenso:</b> {escape(n['words'])}", small), Paragraph(f"<b>Impresso:</b> {printed}", ParagraphStyle('pr', parent=small, alignment=2))]],
                       colWidths=[W * 0.7, W * 0.3], style=[("LINEABOVE", (0, 0), (-1, 0), 1.2, colors.black), ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0)]))
    if extra.get("banks"):
        brows = [["Coordenadas bancárias", "", ""], ["Banco", "N.º de conta", "IBAN"]] + [[b["bank"], b.get("account_no") or "", b.get("iban") or ""] for b in extra["banks"][:4]]
        story += [Spacer(1, 4), Table(brows, colWidths=[W * 0.3, W * 0.3, W * 0.4], style=[
            ("FONTSIZE", (0, 0), (-1, -1), 7.5), ("FONTNAME", (0, 0), (-1, 1), "Helvetica-Bold"), ("SPAN", (0, 0), (-1, 0)),
            ("GRID", (0, 0), (-1, -1), 0.4, colors.grey), ("TOPPADDING", (0, 0), (-1, -1), 1), ("BOTTOMPADDING", (0, 0), (-1, -1), 1)])]
    if company.get("footer_note"):
        story += [Spacer(1, 4), Paragraph(escape(company["footer_note"]).replace("\n", "<br/>"), normal)]
    story.append(Paragraph("Moeda: Kwanzas (AOA). Documento processado por computador.", small))
    d.build(story, canvasmaker=_Numbered.make())
    return out.getvalue()
