"""Documento para impressão (HTML), com hash, QR Code e menções obrigatórias."""
import re
import base64
from datetime import datetime
import io
from decimal import Decimal as D
from html import escape

import qrcode
from qrcode.constants import ERROR_CORRECT_M

from . import rates
from .agt import qr_url
from .crypto import print_line
from .extenso import kwanzas_por_extenso

# Talão para impressora térmica de 80 mm
THERMAL_CSS = ("@page{size:80mm auto;margin:3mm}body{max-width:74mm;margin:0 auto;font-size:11px;padding:0}"
               "h2{font-size:14px}th,td{padding:2px}.top,.foot{flex-direction:column;align-items:flex-start}"
               ".foot img{width:90px;height:90px}")
TYPE_NAMES = {"FT": "Factura", "FR": "Factura/Recibo", "NC": "Nota de Crédito", "RC": "Recibo", "ND": "Nota de Débito", "FA": "Factura de Adiantamento", "FG": "Factura Global",
              "OR": "Orçamento", "PP": "Factura Proforma", "GT": "Guia de Transporte"}
WORKING = ("OR", "PP", "GT")
WORKING_NOTE = "DOCUMENTO NÃO FISCAL: NÃO SERVE DE FACTURA"
PAYMENT_NAMES = {"NU": "Numerário", "TB": "Transferência bancária", "MB": "Multicaixa", "CD": "Cartão de débito",
                 "CC": "Cartão de crédito", "CH": "Cheque", "OU": "Outro"}
CONTINGENCY_NOTE = "Emitido em contingência, pendente de autorização"


def qr_png_data_uri(document_no: str) -> str:
    """QR Code em PNG 350x350, correcção M, UTF-8.

    O diploma pede a versão 4 (33x33), mas o URL de consulta não cabe nela
    (a versão 4 em modo byte e nível M leva 62 caracteres; o URL tem mais de 70).
    Usa-se a menor versão que comporta o URL e fica por confirmar com a AGT.
    """
    qr = qrcode.QRCode(error_correction=ERROR_CORRECT_M, box_size=10, border=2)
    qr.add_data(qr_url(document_no).encode("utf-8"))
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white").convert("RGB").resize((350, 350))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


def kz(v) -> str:
    return f"{D(str(v)):,.2f}".replace(",", " ").replace(".", ",") + " Kz"


_COLOR = re.compile(r"#[0-9a-fA-F]{6}")
_LOGO = re.compile(r"data:image/(png|jpeg);base64,[A-Za-z0-9+/=]+")


def brand(company):
    """(cor, tag <img> do logótipo): voltam a ser validados aqui, mesmo já tendo sido na gravação."""
    color = company.get("brand_color") if _COLOR.fullmatch(company.get("brand_color") or "") else "#111111"
    logo = company.get("logo") or ""
    img = f'<img src="{logo}" alt="" style="max-height:64px;max-width:200px;display:block;margin-bottom:6px">' if _LOGO.fullmatch(logo) else ""
    return color, img


def num(v) -> str:
    """1 234,50 (sem «Kz»), como nas colunas do modelo."""
    return f"{D(str(v)):,.2f}".replace(",", " ").replace(".", ",")


def doc_numbers(doc: dict, lines: list) -> dict:
    """Totais para o rodapé: base por taxa, descontos, valor a pagar e valor por extenso."""
    taxes = {}
    discount = D(0)
    for l in lines:
        r = taxes.setdefault(D(str(l["tax_percentage"])), [D(0), D(0)])
        r[0] += D(str(l["net_amount"])); r[1] += D(str(l["tax_contribution"]))
        discount += D(str(l["discount"]))
    wh = D(str(doc["withholding_total"]))
    pay = D(str(doc["gross_total"])) - wh
    return dict(taxes=sorted(taxes.items()), discount=discount, before=D(str(doc["net_total"])) + discount,
                withholding=wh, to_pay=pay, words=kwanzas_por_extenso(pay) if pay >= 0 else "")


def company_lines(company: dict) -> str:
    """Bloco do emitente como no modelo: nome, NIF, Tel, Província, Endereço, E-mail, País."""
    def row(label, value):
        return f"<b>{label}:</b> {escape(str(value))}<br>" if value else ""
    addr = ", ".join(x for x in (company.get("address"), company.get("neighborhood"), company.get("city")) if x)
    prov = company.get("province")
    return (f"<b>{escape(company['name'])}</b><br>" + row("NIF", company["tax_registration_number"]) + row("Tel", company.get("phone"))
            + row("Província", prov) + row("Endereço", addr) + row("Email", company.get("email"))
            + (f"<b>{escape(prov)} - Angola</b>" if prov else "<b>Angola</b>"))


def customer_box(doc: dict, extra: dict) -> str:
    c = (extra or {}).get("customer") or {}
    def row(label, value):
        return f"<b>{label}:</b> {escape(str(value))}<br>" if value else ""
    addr = ", ".join(x for x in (doc.get("customer_address"), c.get("neighborhood")) if x)
    return (row("Cliente", doc["customer_name"]) + row("NIF", doc["customer_tax_id"]) + row("Tel", c.get("phone"))
            + row("Província", c.get("province")) + row("Endereço", addr) + row("Cliente nº", c.get("id")))


def company_lines_plain(company: dict) -> str:
    """Igual a company_lines, para o PDF (reportlab aceita <b> e <br/>)."""
    return company_lines(company).replace("<br>", "<br/>")


def customer_lines_plain(doc: dict, extra: dict) -> str:
    return customer_box(doc, extra).replace("<br>", "<br/>")


def terms_line(doc: dict) -> str:
    if not doc.get("due_date"):
        return ""
    y, m, d = doc["due_date"].split("-")
    return f"Condições de pagamento: {doc.get('payment_terms') or ''} · Vencimento: {d}-{m}-{y}"


def _a4(company, doc, lines, banner, copy_note, prog, ref, pay, ack, reference_no, extra, bcolor, logo_img, thermal_css=""):
    extra = extra or {}
    n = doc_numbers(doc, lines)
    printed = extra.get("printed_at", "")
    entry = doc["system_entry_date"]
    entry_date, entry_time = (entry[:10], entry[11:19]) if len(entry) >= 19 else (doc["document_date"], "")
    origin = escape(reference_no) if reference_no else ""
    qr = "" if doc["document_type"] in WORKING else f'<img alt="QR Code" width="86" height="86" src="{qr_png_data_uri(doc["document_no"])}">'
    rows = "".join(
        f"<tr><td>{escape(l['product_code'])}</td><td>{escape(l['description'])}</td><td class='n'>{num(l['quantity'])}</td>"
        f"<td class='n'>{num(l['unit_price'])}</td>"
        f"<td class='n'>{num((D(str(l['discount'])) / (D(str(l['quantity'])) * D(str(l['unit_price']))) * 100) if D(str(l['quantity'])) * D(str(l['unit_price'])) else 0)}</td>"
        f"<td class='n'>{num(l['tax_percentage'])}</td><td>{escape(l['tax_exemption_code'] or '') if D(str(l['tax_percentage'])) == 0 else ''}</td>"
        f"<td class='n'>{num(D(str(l['net_amount'])) + D(str(l['tax_contribution'])))}</td></tr>" for l in lines)
    items = ("" if doc["document_type"] == "RC" else
             f'<table class="items"><tr><th>Código</th><th>Descrição</th><th class="n">Qtde</th><th class="n">P.Unit</th><th class="n">Desc%</th>'
             f'<th class="n">Taxa%</th><th>Motivo Isenção</th><th class="n">Total</th></tr>{rows}</table>')
    tax_rows = "".join(f"<tr><td>{num(t)}%</td><td>Kz {num(b)}</td><td>Kz {num(i)}</td></tr>" for t, (b, i) in n["taxes"])
    wh_rate = num(doc["withholding_rate"]) if n["withholding"] > 0 else "0,00"
    wh_base = num(doc["net_total"]) if n["withholding"] > 0 else "0,00"
    pay_name = PAYMENT_NAMES.get(doc.get("payment_method") or "", "")
    notes = (f"<p class='notes'>{escape(terms_line(doc))}</p>" if terms_line(doc) else "") + (f"<p class='notes'>{escape(doc.get('notes') or '')}</p>" if doc.get("notes") else "")
    bk = "".join(f"<tr><td>{escape(b['bank'])}</td><td>{escape(b.get('account_no') or '')}</td><td>{escape(b.get('iban') or '')}</td></tr>"
                 for b in (extra.get("banks") or []))
    bank_html = (f"<table class='bank'><tr><th colspan='3'>Coordenadas bancárias</th></tr><tr><th>Banco</th><th>N.º de conta</th><th>IBAN</th></tr>{bk}</table>" if bk else "")
    foot = bank_html + (f"<p class='notes'>{escape(company.get('footer_note') or '')}</p>" if company.get("footer_note") else "")
    return f"""<!doctype html><html lang="pt"><head><meta charset="utf-8"><title>{escape(doc['document_no'])}</title>
<style>:root{{--c:{bcolor}}}*{{box-sizing:border-box}}@page{{size:A4;margin:10mm}}
body{{font:11px/1.35 Arial,Helvetica,sans-serif;color:#111;margin:0;padding:12px;background:#fff}}
.page{{max-width:190mm;margin:0 auto;min-height:275mm;display:flex;flex-direction:column}}.fill{{flex:1}}
.warn{{border:2px dashed #b03a2e;color:#b03a2e;font-weight:700;text-align:center;padding:6px;margin-bottom:8px}}
.head{{display:flex;justify-content:space-between;gap:12px}}.emit{{width:48%}}.right{{width:50%;text-align:right}}
.cbox{{border:1px solid #000;padding:6px;text-align:left;min-height:96px;margin-top:4px}}
.ref{{font-weight:700;margin-top:10px}}
.title{{display:flex;justify-content:space-between;align-items:center;margin-top:8px;border-bottom:2px solid #000;padding-bottom:4px}}
.title h2{{font-size:17px;margin:0;color:var(--c);text-transform:uppercase}}.title .dt b{{font-size:14px}}.title .hr{{border:1px solid #000;padding:2px 8px;font-size:14px;margin-left:6px}}
.meta{{display:flex;justify-content:space-between;margin:14px 0}}.meta div{{width:32%}}.meta b{{display:block;border-bottom:1px solid #000;padding-bottom:2px;margin-bottom:4px}}
table{{width:100%;border-collapse:collapse}}.items th{{background:#d9d9d9;text-align:left;padding:3px 4px;font-size:10px;border-bottom:1px solid #999}}
.items td{{padding:3px 4px;font-size:10px;vertical-align:top}}.n{{text-align:right}}
.sum{{display:flex;justify-content:space-between;gap:14px;border-top:2px solid #000;padding-top:4px;margin-top:10px}}.sum>div{{width:50%}}
.sum th{{text-align:left;padding:2px 0;border-bottom:1px solid #000}}.sum td{{padding:2px 0}}.sum .tot td{{font-weight:700;font-size:12px;border-top:1px solid #000}}
.tech{{border:1px solid #000;padding:4px 6px;margin-top:6px;width:48%}}
.small{{font-size:9px}}.bar{{display:flex;justify-content:space-between;border-top:2px solid #000;margin-top:6px;padding-top:2px;font-size:9px}}
.notes{{margin:8px 0 0;white-space:pre-line}}.bank{{margin-top:8px;font-size:10px}}.bank th,.bank td{{border:1px solid #999;padding:2px 5px;text-align:left}}.bank th{{background:#eee}}.noprint button{{margin-bottom:8px}}
@media print{{.noprint{{display:none}}body{{padding:0}}}}</style></head><body><div class="page">
{banner}<div class="noprint"><button onclick="print()">Imprimir</button></div>
<div class="head"><div class="emit">{logo_img}<div class="small" style="font-size:11px">{company_lines(company)}</div></div>
<div class="right"><b>{escape(copy_note)}</b><div style="float:right">{qr}</div>
<div class="cbox" style="clear:both">{customer_box(doc, extra)}</div>
<div class="ref">REF: {escape(doc['document_date'][:4])}{escape(doc['document_date'][5:7])}|{doc['id']} &nbsp; Pág 1 / 1</div></div></div>
<div class="title"><h2>{TYPE_NAMES.get(doc['document_type'], doc['document_type'])}</h2>
<div class="dt"><b>Data de Emissão:</b> {escape(entry_date)} <span class="hr">{escape(entry_time)}</span></div></div>
<div class="meta"><div><b>Nº de Documento</b>{escape(doc['document_no'])}</div><div><b>Data de vencimento</b>{escape(doc['document_date'])}</div><div><b>Doc. de Origem</b>{origin}</div></div>
{ref}{items}<div class="fill"></div>{notes}
<div class="small" style="display:flex;justify-content:space-between;border-top:2px solid #000;margin-top:10px;padding-top:2px"><span>{escape(extra.get('regime') or rates.regime_mention(lines))}</span><span>Os bens/serviços colocados à disposição do adquirente no local da compra a {escape(entry_date)} {escape(entry_time)}</span></div>
<div class="sum"><div><table><tr><th>Taxa</th><th>Base de Incidência</th><th>Montante de Imposto</th></tr>{tax_rows}
<tr><th colspan="3">Retenção</th></tr><tr><td>{wh_rate}%</td><td>Kz {wh_base}</td><td>Kz {num(n['withholding'])}</td></tr>
<tr><th>Meio de Pagamento</th><th></th><th>Operador</th></tr><tr><td colspan="2" style="text-transform:uppercase">{escape(pay_name)}</td><td>{escape(extra.get('operator', ''))}</td></tr></table></div>
<div><table><tr><th colspan="2">Resumo</th></tr><tr><td><b>Total S/ Desconto</b></td><td class="n"><b>{num(n['before'])}</b></td></tr>
<tr><td>Desconto Comercial:</td><td class="n">{num(n['discount'])}</td></tr><tr><td>Desconto Financeiro</td><td class="n">0,00</td></tr>
<tr><td><b>Total S/ Imposto:</b></td><td class="n"><b>{num(doc['net_total'])}</b></td></tr><tr><td>Total de Imposto:</td><td class="n">{num(doc['tax_payable'])}</td></tr>
<tr><td>Total Retenção:</td><td class="n">{num(n['withholding'])}</td></tr><tr class="tot"><td>Total a Pagar:</td><td class="n">{num(n['to_pay'])}</td></tr></table></div></div>
{ack}<div class="small" style="margin-top:6px">{escape(prog)}</div>
<div class="bar"><span><b>Valor extenso:</b> {escape(n['words'])}</span><span><b>Impresso:</b> {escape(printed)}</span></div>{foot}
<div class="small" style="margin-top:4px">Moeda: Kwanzas (AOA). Documento processado por computador.</div></div></body></html>"""


def render_document(company: dict, doc: dict, lines: list, validation_number: str, prints_before: int,
                    reference_no: str = "", thermal: bool = False, extra: dict = None) -> str:
    validated = bool(validation_number)
    banner = "" if validated else (
        '<div class="warn">SOFTWARE SEM NÚMERO DE VALIDAÇÃO DA AGT. ESTE DOCUMENTO NÃO TEM VALIDADE FISCAL.</div>')
    if doc["document_type"] in WORKING:
        banner += f'<div class="warn">{WORKING_NOTE}</div>'
    if doc.get("annulled_at"):
        banner += f'<div class="warn">DOCUMENTO ANULADO EM {escape(doc["annulled_at"][:10])}: {escape(doc.get("annulled_reason") or "")}</div>'
    if doc.get("in_contingency"):
        banner += f'<div class="warn">{CONTINGENCY_NOTE.upper()}</div>'
    copy_note = "Original" if prints_before == 0 else "2.ª via, em conformidade com a original"
    prog = (print_line(doc["hash"], validation_number) if validated
            else f"{doc['hash_control']}-Processado por programa sem validação AGT")
    rows = "".join(
        f"<tr><td>{escape(l['description'])}"
        f"{'<br><small>' + escape(l['tax_exemption_code']) + '</small>' if D(str(l['tax_percentage'])) == 0 and l['tax_exemption_code'] else ''}"
        f"</td><td class='n'>{l['quantity'].normalize():f}</td><td class='n'>{kz(l['unit_price'])}</td>"
        f"<td class='n'>{kz(l['discount'])}</td><td class='n'>{l['tax_percentage'].normalize():f}%</td>"
        f"<td class='n'>{kz(l['net_amount'])}</td></tr>" for l in lines)
    wh = (f"<br>Retenção na fonte ({doc['withholding_rate'].normalize():f}%): -{kz(doc['withholding_total'])}"
          f"<br><b>Valor a pagar: {kz(doc['gross_total'] - doc['withholding_total'])}</b>") if doc["withholding_total"] > 0 else ""
    ref = ""
    if doc["document_type"] == "NC":
        ref = f"<p>Referente a {escape(reference_no)}. Motivo: {escape(doc['reason'] or '')}</p>"
    elif doc["document_type"] == "GT":
        ref = f"<p>{escape(doc['reason'] or '')}</p>"
    elif doc["document_type"] == "FG":
        ref = f"<p>{escape(doc['reason'] or '')}</p>"
    elif doc["document_type"] == "ND":
        ref = f"<p>Referente a {escape(reference_no)}. Motivo: {escape(doc['reason'] or '')}</p>"
    elif doc["document_type"] == "RC":
        ref = f"<p>Pagamento da factura <b>{escape(reference_no)}</b>. Meio de pagamento: {escape(doc['reason'] or '')}</p>"
    pay = f"<p>Pagamento: {escape(PAYMENT_NAMES[doc['payment_method']])}</p>" if doc.get("payment_method") in PAYMENT_NAMES and doc["document_type"] == "FR" else ""
    ack = ('<p style="margin-top:28px;border-top:1px solid #999;padding-top:6px"><small>Ciência do adquirente (nome, assinatura e NIF, ou carimbo): '
           '(DP 71/25, art. 8.º n.º 5 e 6)</small></p>') if doc["document_type"] == "NC" else ""
    bcolor, logo_img = brand(company)
    extra = dict(extra or {})
    extra.setdefault("printed_at", datetime.now().strftime("%d-%m-%Y %H:%M:%S"))
    if not thermal:
        return _a4(company, doc, lines, banner, copy_note, prog, ref, pay, ack, reference_no, extra, bcolor, logo_img)
    return f"""<!doctype html><html lang="pt"><head><meta charset="utf-8"><title>{escape(doc['document_no'])}</title>
<style>:root{{--c:{bcolor}}}h2{{color:var(--c)}}th{{border-bottom:2px solid var(--c)!important}}body{{font:14px/1.4 system-ui,Arial,sans-serif;max-width:800px;margin:20px auto;padding:0 16px;color:#111}}
table{{width:100%;border-collapse:collapse}}th,td{{text-align:left;padding:6px;border-bottom:1px solid #ddd}}.n{{text-align:right}}
.warn{{border:2px dashed #b03a2e;color:#b03a2e;font-weight:700;text-align:center;padding:8px;margin-bottom:12px}}
.top{{display:flex;justify-content:space-between;gap:16px}}.foot{{display:flex;justify-content:space-between;align-items:end;margin-top:16px}}
@media print{{.noprint{{display:none}}}}
{THERMAL_CSS if thermal else ""}</style></head><body>
{banner}<div class="noprint"><button onclick="print()">Imprimir</button></div>
<div class="top"><div>{logo_img}<b>{escape(company['name'])}</b><br>NIF {escape(company['tax_registration_number'])}<br>
{escape(company['address'])}, {escape(company['city'])}</div>
<div><h2 style="margin:0">{TYPE_NAMES.get(doc['document_type'], doc['document_type'])}</h2><b>{escape(doc['document_no'])}</b><br>
Data: {doc['document_date']} (registo {doc['system_entry_date']})<br><i>{copy_note}</i></div></div>
<p>Cliente: <b>{escape(doc['customer_name'])}</b><br>NIF {escape(doc['customer_tax_id'])}<br>{escape(doc['customer_address'] or '')}</p>{ref}
{'' if doc['document_type'] == 'RC' else f'<table><tr><th>Descrição</th><th class="n">Qtd.</th><th class="n">Preço</th><th class="n">Desconto</th><th class="n">IVA</th><th class="n">Valor</th></tr>{rows}</table>'}
{pay}<p class="n">Total sem IVA: {kz(doc['net_total'])}<br>IVA: {kz(doc['tax_payable'])}<br><b>Total: {kz(doc['gross_total'])}</b>{wh}</p>
{ack}<div class="foot"><div><small>{escape(prog)}<br>Moeda: Kwanzas (AOA). Documento processado por computador.</small></div>
{'' if doc['document_type'] in WORKING else '<img alt="QR Code" width="120" height="120" src="' + qr_png_data_uri(doc['document_no']) + '">'}</div></body></html>"""
