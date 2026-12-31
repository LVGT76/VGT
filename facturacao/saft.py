"""Gerador do ficheiro SAF-T (AO) mensal de facturação.

AVISO: NÃO VALIDADO contra o XSD oficial (não foi possível obtê-lo). A estrutura (namespace, versão, ordem
e nome dos elementos) foi alinhada com um ficheiro SAF-T (AO) 1.01_01 real, produzido por um programa
certificado (ver tests/fixtures/saft_ao_estrutura.json e o teste de estrutura). Isso reduz o risco mas não o
elimina: o que não aparece nesse ficheiro (recibos, retenção, notas de crédito, IVA a taxa normal) segue o
SAF-T padrão e está por confirmar.
"""
import re
import xml.etree.ElementTree as ET
from datetime import date
from decimal import Decimal as D

from sqlalchemy import and_, select

from . import db, rates
from .service import now_tz

SAFT_VERSION = "1.01_01"
SAFT_NAMESPACE = "urn:OECD:StandardAuditFile-Tax:AO_1.01_01"
NOT_VALIDATED = "NÃO VALIDADO contra o XSD oficial do SAF-T (AO)"
UNKNOWN = "Desconhecido"


def _m(v) -> str:
    return f"{D(str(v)):.2f}"


def _qty(v) -> str:
    v = D(str(v))
    return f"{v:.2f}" if v == v.quantize(D("0.01")) else f"{v.normalize():f}"


def _ts(v: str) -> str:
    """Data e hora sem fuso horário (como no ficheiro de referência): 2026-11-02T09:19:37."""
    return v[:19]


def _sub(parent, tag, text=None):
    e = ET.SubElement(parent, tag)
    if text is not None:
        e.text = str(text)
    return e


def _address(parent, tag, address, city, country="AO", postal=None, province=None):
    a = _sub(parent, tag)
    _sub(a, "StreetName", address or UNKNOWN)
    _sub(a, "AddressDetail", address or UNKNOWN)
    _sub(a, "City", city or UNKNOWN)
    if postal:
        _sub(a, "PostalCode", postal)
    if province:
        _sub(a, "Province", province)
    _sub(a, "Country", country or "AO")


def generate_saft(conn, company_id: int, year: int, month: int, software, now=None,
                  producer_nif: str = "", producer_name: str = "") -> bytes:
    if not 1 <= month <= 12:
        raise ValueError("Mês inválido.")
    now = now or now_tz()
    start = date(year, month, 1)
    end = date(year + (month == 12), month % 12 + 1, 1)
    last = date.fromordinal(end.toordinal() - 1)
    c = conn.execute(select(db.companies).where(db.companies.c.id == company_id)).mappings().one()
    docs = conn.execute(select(db.documents).where(and_(
        db.documents.c.company_id == company_id, db.documents.c.document_date >= start.isoformat(),
        db.documents.c.document_date <= last.isoformat())).order_by(db.documents.c.id)).mappings().all()
    ids = [d["id"] for d in docs]
    lines = conn.execute(select(db.document_lines).where(db.document_lines.c.document_id.in_(ids))
                         .order_by(db.document_lines.c.document_id, db.document_lines.c.line_number)).mappings().all() if ids else []
    by_doc = {}
    for l in lines:
        by_doc.setdefault(l["document_id"], []).append(l)
    by_id = {d["id"]: d for d in docs}
    users = {r.id: r.username for r in conn.execute(select(db.users.c.id, db.users.c.username).where(
        db.users.c.company_id == company_id))}
    who = lambda d: users.get(d["created_by"], "Admin")        # SourceID = utilizador que emitiu

    root = ET.Element("AuditFile", {"xmlns": SAFT_NAMESPACE})
    root.append(ET.Comment(f" {NOT_VALIDATED} "))
    h = _sub(root, "Header")
    _sub(h, "AuditFileVersion", SAFT_VERSION)
    _sub(h, "CompanyID", c["tax_registration_number"])         # POR CONFIRMAR: o programa de referência usa aqui o nº de validação
    _sub(h, "TaxRegistrationNumber", c["tax_registration_number"])
    _sub(h, "TaxAccountingBasis", "F")                          # facturação
    _sub(h, "CompanyName", c["name"])
    _address(h, "CompanyAddress", c["address"], c["city"], "AO", c["postal_code"], c["province"])
    _sub(h, "FiscalYear", year)
    _sub(h, "StartDate", start.isoformat())
    _sub(h, "EndDate", last.isoformat())
    _sub(h, "CurrencyCode", "AOA")
    _sub(h, "DateCreated", now.strftime("%Y-%m-%d"))
    _sub(h, "TaxEntity", "Global")
    _sub(h, "ProductCompanyTaxID", producer_nif or "PENDENTE")   # NIF de quem PRODUZ o software (não o do cliente)
    # o XSD só aceita «nº/AGT/ano» ou «0» (software ainda sem validação)
    vn = software.validation_number if re.fullmatch(r"\d+/AGT/\d{4}", software.validation_number or "") else "0"
    _sub(h, "SoftwareValidationNumber", vn)
    _sub(h, "ProductID", f"{software.product_id}/{producer_name or software.product_id}")   # o XSD exige «produto/produtor»
    _sub(h, "ProductVersion", software.product_version)
    if c["phone"]:
        _sub(h, "Telephone", c["phone"])

    mf = _sub(root, "MasterFiles")
    cust_ids = {}
    cust_rows = {r.id: r for r in conn.execute(select(db.customers).where(db.customers.c.company_id == company_id))}
    for d in docs:
        key = (d["customer_tax_id"], d["customer_name"])
        if key in cust_ids:
            continue
        crow = cust_rows.get(d["customer_id"])
        cust_ids[key] = len(cust_ids) + 1
        cu = _sub(mf, "Customer")
        _sub(cu, "CustomerID", cust_ids[key])
        _sub(cu, "AccountID", 0)
        _sub(cu, "CustomerTaxID", d["customer_tax_id"])
        _sub(cu, "CompanyName", d["customer_name"])
        _address(cu, "BillingAddress", d["customer_address"], crow.city if crow else None, d["customer_country"],
                 crow.postal_code if crow else None, crow.province if crow else None)
        if crow and crow.phone:
            _sub(cu, "Telephone", crow.phone)
        if crow and crow.email:
            _sub(cu, "Email", crow.email)
        _sub(cu, "SelfBillingIndicator", 0)
    prods = {}
    for l in lines:
        prods.setdefault(l["product_code"], l)
    for code, l in prods.items():
        p = _sub(mf, "Product")
        _sub(p, "ProductType", "S" if l["is_service"] else "P")
        _sub(p, "ProductCode", code)
        _sub(p, "ProductGroup", "Geral")
        _sub(p, "ProductDescription", l["description"])
        _sub(p, "ProductNumberCode", code)
    tt = _sub(mf, "TaxTable")
    taxes = {}
    for l in lines:
        taxes.setdefault((l["tax_type"], l["tax_region"], l["tax_code"], str(l["tax_percentage"])), l)
    for (ttype, region, code, pct), l in taxes.items():
        e = _sub(tt, "TaxTableEntry")
        _sub(e, "TaxType", ttype)
        _sub(e, "TaxCountryRegion", region)
        _sub(e, "TaxCode", code or "NOR")
        _sub(e, "Description", "IVA" if ttype == "IVA" else "Transmissão de bens e serviço não sujeita")
        _sub(e, "TaxExpirationDate", f"{year}-12-31")
        _sub(e, "TaxPercentage", _m(pct))

    sd = _sub(root, "SourceDocuments")
    sales = [d for d in docs if d["document_type"] in ("FT", "FR", "NC", "ND", "FA", "FG")]
    pays = [d for d in docs if d["document_type"] == "RC"]
    si = _sub(sd, "SalesInvoices")
    _sub(si, "NumberOfEntries", len(sales))
    _sub(si, "TotalDebit", _m(sum((D(str(d["net_total"])) for d in sales if d["document_type"] == "NC"), D(0))))
    _sub(si, "TotalCredit", _m(sum((D(str(d["net_total"])) for d in sales if d["document_type"] != "NC"), D(0))))
    for d in sales:
        cid = cust_ids[(d["customer_tax_id"], d["customer_name"])]
        inv = _sub(si, "Invoice")
        _sub(inv, "InvoiceNo", d["document_no"])
        ds = _sub(inv, "DocumentStatus")
        _sub(ds, "InvoiceStatus", "A" if d["annulled_at"] else d["status"])
        _sub(ds, "InvoiceStatusDate", _ts(d["annulled_at"] or d["system_entry_date"]))
        _sub(ds, "SourceID", who(d))
        _sub(ds, "SourceBilling", "P")
        _sub(inv, "Hash", d["hash"])
        _sub(inv, "HashControl", d["hash_control"])
        _sub(inv, "Period", int(d["document_date"][5:7]))
        _sub(inv, "InvoiceDate", d["document_date"])
        _sub(inv, "InvoiceType", d["document_type"])
        sr = _sub(inv, "SpecialRegimes")
        _sub(sr, "SelfBillingIndicator", 0)
        _sub(sr, "CashVATSchemeIndicator", 0)
        _sub(sr, "ThirdPartiesBillingIndicator", 0)
        _sub(inv, "SourceID", who(d))
        _sub(inv, "SystemEntryDate", _ts(d["system_entry_date"]))
        _sub(inv, "CustomerID", cid)
        _sub(inv, "MovementEndTime", _ts(d["system_entry_date"]))
        _sub(inv, "MovementStartTime", _ts(d["system_entry_date"]))
        for l in by_doc.get(d["id"], []):
            ln = _sub(inv, "Line")
            _sub(ln, "LineNumber", l["line_number"])
            _sub(ln, "ProductCode", l["product_code"])
            _sub(ln, "ProductDescription", l["description"])
            _sub(ln, "Quantity", _qty(l["quantity"]))
            _sub(ln, "UnitOfMeasure", l["unit"])
            _sub(ln, "UnitPrice", _m(l["unit_price"]))
            _sub(ln, "TaxPointDate", d["document_date"])
            _sub(ln, "Description", l["description"])
            _sub(ln, "DebitAmount" if d["document_type"] == "NC" else "CreditAmount", _m(l["net_amount"]))
            t = _sub(ln, "Tax")
            _sub(t, "TaxType", l["tax_type"])
            _sub(t, "TaxCountryRegion", l["tax_region"])
            _sub(t, "TaxCode", l["tax_code"] or "NOR")
            _sub(t, "TaxPercentage", _m(l["tax_percentage"]))
            if l["tax_exemption_code"]:
                _sub(ln, "TaxExemptionReason", rates.IVA_EXEMPTION_TEXT.get(l["tax_exemption_code"], l["tax_exemption_code"]))
                _sub(ln, "TaxExemptionCode", l["tax_exemption_code"])
            _sub(ln, "SettlementAmount", _m(l["discount"]))
        t = _sub(inv, "DocumentTotals")
        _sub(t, "TaxPayable", _m(d["tax_payable"]))
        _sub(t, "NetTotal", _m(d["net_total"]))
        _sub(t, "GrossTotal", _m(d["gross_total"]))
        if d["withholding_total"] > 0:
            w = _sub(inv, "WithholdingTax")
            _sub(w, "WithholdingTaxType", "II")
            _sub(w, "WithholdingTaxAmount", _m(d["withholding_total"]))

    works = [d for d in docs if d["document_type"] in ("OR", "PP", "GT")]
    wd = _sub(sd, "WorkingDocuments")                 # o ficheiro de referência inclui sempre esta secção
    _sub(wd, "NumberOfEntries", len(works))
    _sub(wd, "TotalDebit", "0.00")
    _sub(wd, "TotalCredit", _m(sum((D(str(d["net_total"])) for d in works), D(0))))
    for d in works:                                   # estrutura por confirmar: o ficheiro de referência não tem documentos de trabalho
        w = _sub(wd, "WorkDocument")
        _sub(w, "DocumentNumber", d["document_no"])
        ds = _sub(w, "DocumentStatus")
        _sub(ds, "WorkStatus", "N")
        _sub(ds, "WorkStatusDate", _ts(d["system_entry_date"]))
        _sub(ds, "SourceID", who(d))
        _sub(ds, "SourceBilling", "P")
        _sub(w, "Hash", d["hash"])
        _sub(w, "HashControl", d["hash_control"])
        _sub(w, "Period", int(d["document_date"][5:7]))
        _sub(w, "WorkDate", d["document_date"])
        _sub(w, "WorkType", d["document_type"])
        _sub(w, "SourceID", who(d))
        _sub(w, "SystemEntryDate", _ts(d["system_entry_date"]))
        _sub(w, "CustomerID", cust_ids[(d["customer_tax_id"], d["customer_name"])])
        for l in by_doc.get(d["id"], []):
            ln = _sub(w, "Line")
            _sub(ln, "LineNumber", l["line_number"])
            _sub(ln, "ProductCode", l["product_code"])
            _sub(ln, "ProductDescription", l["description"])
            _sub(ln, "Quantity", _qty(l["quantity"]))
            _sub(ln, "UnitOfMeasure", l["unit"])
            _sub(ln, "UnitPrice", _m(l["unit_price"]))
            _sub(ln, "TaxPointDate", d["document_date"])
            _sub(ln, "Description", l["description"])
            _sub(ln, "CreditAmount", _m(l["net_amount"]))
            t = _sub(ln, "Tax")
            _sub(t, "TaxType", l["tax_type"])
            _sub(t, "TaxCountryRegion", l["tax_region"])
            _sub(t, "TaxCode", l["tax_code"] or "NOR")
            _sub(t, "TaxPercentage", _m(l["tax_percentage"]))
            if l["tax_exemption_code"]:
                _sub(ln, "TaxExemptionReason", rates.IVA_EXEMPTION_TEXT.get(l["tax_exemption_code"], l["tax_exemption_code"]))
                _sub(ln, "TaxExemptionCode", l["tax_exemption_code"])
            _sub(ln, "SettlementAmount", _m(l["discount"]))
        t = _sub(w, "DocumentTotals")
        _sub(t, "TaxPayable", _m(d["tax_payable"]))
        _sub(t, "NetTotal", _m(d["net_total"]))
        _sub(t, "GrossTotal", _m(d["gross_total"]))

    if pays:                                          # o ficheiro de referência não tem recibos: estrutura por confirmar
        pm = _sub(sd, "Payments")
        _sub(pm, "NumberOfEntries", len(pays))
        _sub(pm, "TotalDebit", "0.00")
        _sub(pm, "TotalCredit", _m(sum((D(str(d["net_total"])) for d in pays), D(0))))
        for d in pays:
            p = _sub(pm, "Payment")
            _sub(p, "PaymentRefNo", d["document_no"])
            _sub(p, "Period", int(d["document_date"][5:7]))
            _sub(p, "TransactionDate", d["document_date"])
            _sub(p, "PaymentType", "RC")
            ds = _sub(p, "DocumentStatus")
            _sub(ds, "PaymentStatus", d["status"])
            _sub(ds, "PaymentStatusDate", _ts(d["system_entry_date"]))
            _sub(ds, "SourceID", who(d))
            _sub(ds, "SourcePayment", "P")
            pmt = _sub(p, "PaymentMethod")
            _sub(pmt, "PaymentMechanism", "OU")
            _sub(pmt, "PaymentAmount", _m(d["gross_total"]))
            _sub(pmt, "PaymentDate", d["document_date"])
            _sub(p, "SourceID", who(d))
            _sub(p, "SystemEntryDate", _ts(d["system_entry_date"]))
            _sub(p, "CustomerID", cust_ids[(d["customer_tax_id"], d["customer_name"])])
            src = by_id.get(d["reference_document_id"])
            if src is None:
                src = conn.execute(select(db.documents).where(db.documents.c.id == d["reference_document_id"])).mappings().first()
            ln = _sub(p, "Line")
            _sub(ln, "LineNumber", 1)
            sid = _sub(ln, "SourceDocumentID")
            _sub(sid, "OriginatingON", src["document_no"])
            _sub(sid, "InvoiceDate", src["document_date"])
            _sub(ln, "CreditAmount", _m(d["net_total"]))
            t = _sub(p, "DocumentTotals")
            _sub(t, "TaxPayable", _m(d["tax_payable"]))
            _sub(t, "NetTotal", _m(d["net_total"]))
            _sub(t, "GrossTotal", _m(d["gross_total"]))

    ET.indent(root)
    return b'<?xml version="1.0" encoding="utf-8"?>\n' + ET.tostring(root, encoding="utf-8")
