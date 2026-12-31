"""Construção do pedido registarFactura (DE 683/25, Anexo III).

Campos e obrigatoriedades tirados do texto do diploma. Pressupostos que ainda
têm de ser confirmados em homologação estão assinalados com "A CONFIRMAR".
"""
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import List, Optional

from . import crypto, rates
from .agt import MAX_DOCUMENTS_PER_CALL
from .tax import Line, Totals

SCHEMA_VERSION = "1.0"
RECEIPT_TYPES = {"AR", "RC", "RG"}   # sem linhas: levam paymentReceipt


@dataclass
class Software:
    product_id: str
    product_version: str
    validation_number: str          # número de certificação atribuído pela AGT


@dataclass
class IssuedDocument:
    document_no: str
    document_type: str
    document_date: str              # AAAA-MM-DD
    system_entry_date: str          # AAAA-MM-DDThh:mm:ss
    tax_registration_number: str    # NIF do emitente
    company_name: str               # A CONFIRMAR: o diploma diz "nome do contribuinte" (emitente)
    customer_tax_id: str = "999999999"
    customer_country: str = "AO"
    totals: Optional[Totals] = None
    status: str = "N"
    reference_no: Optional[str] = None      # NC: factura de origem
    reference_reason: Optional[str] = None
    withholding_type: str = "II"            # Imposto Industrial (exemplo); ver tabela do diploma
    withholding_description: Optional[str] = None
    # Recibos: documentos regularizados, [{"originating_no", "document_date", "net"}]
    sources: list = field(default_factory=list)


def _num(v) -> float:
    return float(Decimal(str(v)).quantize(Decimal("0.01")))


def _tax_code(line: Line) -> Optional[str]:
    if line.tax_type == "NS":
        return None
    if line.tax_code:
        return line.tax_code
    return rates.default_tax_code(line.tax_percentage)


def build_line(number: int, result, document_type: str) -> dict:
    l = result.line
    qty, price = Decimal(str(l.quantity)), Decimal(str(l.unit_price))
    base_unit = (result.net / qty) if qty else price
    tax = {
        "taxType": l.tax_type,
        "taxCountryRegion": l.tax_region,
        "taxPercentage": _num(l.tax_percentage) if l.tax_type != "NS" else 0,
        "taxContribution": _num(result.tax),
    }
    code = _tax_code(l)
    if code:
        tax["taxCode"] = code
    if l.tax_exemption_code:
        tax["taxExemptionCode"] = l.tax_exemption_code
    out = {
        "lineNumber": number,
        "productCode": l.product_code,
        "productDescription": l.description[:200],
        "quantity": float(qty),
        "unitOfMeasure": l.unit_of_measure,
        "unitPrice": float(price),
        "unitPriceBase": float(base_unit.quantize(Decimal("0.0001"))),
        "settlementAmount": _num(l.discount),
        "taxes": [tax],
    }
    # Só um dos dois pode estar preenchido. A CONFIRMAR: convenção do SAF-T,
    # vendas a crédito e notas de crédito a débito.
    out["debitAmount" if document_type == "NC" else "creditAmount"] = _num(result.net)
    return out


def signature_payload(doc: IssuedDocument) -> dict:
    """Campos incluídos na jwsDocumentSignature, pela ordem do diploma."""
    t = doc.totals
    return {
        "documentNo": doc.document_no,
        "taxRegistrationNumber": doc.tax_registration_number,
        "documentType": doc.document_type,
        "documentDate": doc.document_date,
        "customerTaxID": doc.customer_tax_id,
        "customerCountry": doc.customer_country,
        "companyName": doc.company_name,
        "documentTotals": {"taxPayable": _num(t.tax_payable), "netTotal": _num(t.net_total), "grossTotal": _num(t.gross_total)},
    }


def _withholding_list(doc: IssuedDocument):
    if doc.totals.withholding <= 0:
        return None
    item = {"withholdingTaxType": doc.withholding_type, "withholdingTaxAmount": _num(doc.totals.withholding)}
    if doc.withholding_description:
        item["withholdingTaxDescription"] = doc.withholding_description[:120]
    return [item]


def _build_receipt(doc: IssuedDocument, issuer_private_pem: bytes) -> dict:
    """Recibo (RC, RG, AR): sem linhas, com paymentReceipt (DE 683/25)."""
    if not doc.sources:
        raise ValueError("O recibo tem de indicar o documento que regulariza.")
    sig = signature_payload(doc)
    out = {
        "documentNo": doc.document_no,
        "documentStatus": doc.status,
        "jwsDocumentSignature": crypto.jws_sign(issuer_private_pem, sig),
        "documentDate": doc.document_date,
        "documentType": doc.document_type,
        "systemEntryDate": doc.system_entry_date,
        "customerCountry": doc.customer_country,
        "customerTaxID": doc.customer_tax_id,
        "companyName": doc.company_name[:200],
        "paymentReceipt": {"sourceDocuments": [
            {"lineNo": i, "sourceDocumentID": {"originatingON": s["originating_no"], "documentDate": s["document_date"]},
             "creditAmount": _num(s["net"])}                 # A CONFIRMAR: crédito para facturas
            for i, s in enumerate(doc.sources, start=1)]},
        "documentTotals": sig["documentTotals"],
    }
    wh = _withholding_list(doc)
    if wh:
        out["withholdingTaxList"] = wh
    return out


def build_document(doc: IssuedDocument, issuer_private_pem: bytes) -> dict:
    if doc.totals is None:
        raise ValueError("O documento não tem totais calculados.")
    if doc.document_type in RECEIPT_TYPES:
        return _build_receipt(doc, issuer_private_pem)
    if doc.totals is None or not doc.totals.lines:
        raise ValueError("O documento não tem linhas calculadas.")
    if doc.document_type == "NC" and not doc.reference_no:
        raise ValueError("A nota de crédito tem de indicar o documento de origem.")

    sig = signature_payload(doc)
    lines = []
    for i, res in enumerate(doc.totals.lines, start=1):
        line = build_line(i, res, doc.document_type)
        if doc.document_type == "NC":
            line["referenceInfo"] = {"reference": doc.reference_no, **({"reason": doc.reference_reason[:60]} if doc.reference_reason else {})}
        lines.append(line)

    out = {
        "documentNo": doc.document_no,
        "documentStatus": doc.status,
        "jwsDocumentSignature": crypto.jws_sign(issuer_private_pem, sig),
        "documentDate": doc.document_date,
        "documentType": doc.document_type,
        "systemEntryDate": doc.system_entry_date,
        "customerCountry": doc.customer_country,
        "customerTaxID": doc.customer_tax_id,
        "companyName": doc.company_name[:200],
        "lines": lines,
        "documentTotals": sig["documentTotals"],
    }
    wh = _withholding_list(doc)
    if wh:
        out["withholdingTaxList"] = wh
    return out


def build_register_request(tax_registration_number: str, documents: List[dict], software: Software,
                           producer_private_pem: bytes, now: Optional[datetime] = None) -> dict:
    if not 1 <= len(documents) <= MAX_DOCUMENTS_PER_CALL:
        raise ValueError(f"Cada chamada leva de 1 a {MAX_DOCUMENTS_PER_CALL} documentos.")
    now = now or datetime.now().astimezone()
    detail = {
        "productId": software.product_id,
        "productVersion": software.product_version,
        "softwareValidationNumber": software.validation_number,
    }
    return {
        "schemaVersion": SCHEMA_VERSION,
        "submissionGUID": str(uuid.uuid4()),
        "taxRegistrationNumber": tax_registration_number,
        "submissionTimeStamp": now.isoformat(timespec="seconds"),
        "softwareInfo": {
            "softwareInfoDetail": detail,
            "jwsSoftwareSignature": crypto.jws_sign(producer_private_pem, detail),
        },
        "numberOfEntries": len(documents),
        "documents": documents,
    }
