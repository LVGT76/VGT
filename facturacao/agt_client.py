"""Cliente dos serviços REST da AGT (registarFactura, obterEstado, solicitarSerie).

ESTADO: NÃO TESTADO CONTRA A AGT. Os URLs base e a autenticação não constam do texto
a que tivemos acesso; configure-os com as credenciais do ambiente de homologação:
    AGT_BASE_URL   (ex.: o endereço indicado pela AGT no pedido de homologação)
    AGT_AUTH_TOKEN (cabeçalho Authorization, se a AGT o exigir)
Os caminhos dos serviços (/registarFactura, ...) são suposições e estão em PATHS.
O cliente funciona com qualquer "transporte"; os testes usam um simulador.
"""
import json
import os
import random
import string
from datetime import datetime
from typing import Callable, Optional, Tuple

from sqlalchemy import and_, insert, select, update

from . import crypto, db, service
from .agt import batches
from .payload import SCHEMA_VERSION, build_register_request

PATHS = {"registarFactura": "/registarFactura", "obterEstado": "/obterEstado", "solicitarSerie": "/solicitarSerie",
         "listarFacturas": "/listarFacturas", "consultarFactura": "/consultarFactura", "listarSeries": "/listarSeries"}
STATUS_MAP = {"V": "VALID", "P": "PENALTY", "I": "INVALID"}      # documentStatus -> estado local
Transport = Callable[[str, dict], Tuple[int, dict]]


class AgtError(Exception):
    pass


class HttpTransport:
    def __init__(self, base_url: Optional[str] = None, token: Optional[str] = None, timeout: float = 30):
        self.base_url = (base_url or os.environ.get("AGT_BASE_URL", "")).rstrip("/")
        self.token = token or os.environ.get("AGT_AUTH_TOKEN", "")
        self.timeout = timeout
        if not self.base_url:
            raise AgtError("AGT_BASE_URL não está configurado (o endereço vem do ambiente de homologação da AGT).")

    def __call__(self, path: str, body: dict):
        import httpx
        headers = {"Content-Type": "application/json"}
        if self.token:
            headers["Authorization"] = self.token
        try:
            r = httpx.post(self.base_url + path, json=body, headers=headers, timeout=self.timeout)
        except httpx.HTTPError as e:
            raise AgtError(f"Sem comunicação com a AGT: {e}")
        try:
            return r.status_code, r.json()
        except ValueError:
            return r.status_code, {"raw": r.text}


def _submission_id() -> str:
    """Formato indicado no diploma: xxxxx-99999999-9999 (significado dos campos por confirmar)."""
    a = "".join(random.choices(string.ascii_uppercase + string.digits, k=5))
    return f"{a}-{random.randint(0, 10**8 - 1):08d}-{random.randint(0, 9999):04d}"


def _software_info(cfg, keys) -> dict:
    sw = cfg.software
    detail = {"productId": sw.product_id, "productVersion": sw.product_version,
              "softwareValidationNumber": sw.validation_number}
    return {"softwareInfoDetail": detail, "jwsSoftwareSignature": crypto.jws_sign(keys.jws_private, detail)}


def _issuer_key(conn, cfg, company_id) -> bytes:
    return service.issuer_key(conn, cfg, company_id)


def _request_id(body) -> Optional[str]:
    if isinstance(body, str):
        return body
    if isinstance(body, dict):
        return body.get("requestID") or body.get("requestId")
    return None


def submit_pending(conn, cfg, keys, company_id, transport: Transport, now: Optional[datetime] = None) -> dict:
    """Envia os documentos pendentes (lotes de 30). Os documentos em falha ficam pendentes."""
    now = now or service.now_tz()
    c = conn.execute(select(db.companies).where(db.companies.c.id == company_id)).mappings().one()
    rows = conn.execute(select(db.documents.c.id, db.documents.c.payload_json).where(and_(
        db.documents.c.company_id == company_id, db.documents.c.agt_validation_status == "PENDING",
        db.documents.c.agt_submission_id.is_(None))).order_by(db.documents.c.id)).all()
    out = {"sent": 0, "batches": 0, "errors": []}
    for lote in batches(rows):
        req = build_register_request(c["tax_registration_number"], [json.loads(r.payload_json) for r in lote],
                                     cfg.software, keys.jws_private, now)
        try:
            status, body = transport(PATHS["registarFactura"], req)
        except AgtError as e:      # parar aqui, mas guardar o que já foi enviado (senão reenviava-se em duplicado)
            out["errors"].append({"http": None, "body": str(e)})
            break
        service.touch_agt_communication(conn, company_id, now)      # houve resposta da AGT
        rid = _request_id(body) if status == 200 else None
        conn.execute(insert(db.agt_submissions).values(
            company_id=company_id, submission_guid=req["submissionGUID"], request_id=rid, submitted_at=service.iso(now),
            number_of_entries=len(lote), status="SENT" if rid else "ERROR", response_text=json.dumps(body, ensure_ascii=False)[:4000]))
        if rid:
            conn.execute(update(db.documents).where(db.documents.c.id.in_([r.id for r in lote]))
                         .values(agt_submission_id=rid))
            out["sent"] += len(lote)
        else:
            out["errors"].append({"http": status, "body": body})
        out["batches"] += 1
    service.audit(conn, company_id, None, "AGT_SUBMIT", detail={"sent": out["sent"], "errors": len(out["errors"])})
    return out


def refresh_status(conn, cfg, keys, company_id, transport: Transport, now: Optional[datetime] = None) -> dict:
    """Consulta o resultado dos envios em curso (obterEstado) e actualiza o estado de cada documento."""
    now = now or service.now_tz()
    c = conn.execute(select(db.companies).where(db.companies.c.id == company_id)).mappings().one()
    issuer = _issuer_key(conn, cfg, company_id)
    subs = conn.execute(select(db.agt_submissions).where(and_(
        db.agt_submissions.c.company_id == company_id, db.agt_submissions.c.status == "SENT",
        db.agt_submissions.c.request_id.is_not(None))).order_by(db.agt_submissions.c.id)).mappings().all()
    out = {"checked": 0, "done": 0, "in_progress": 0, "updated": 0}
    for s in subs:
        req = {"schemaVersion": SCHEMA_VERSION, "submissionId": _submission_id(),
               "taxRegistrationNumber": c["tax_registration_number"], "submissionTimeStamp": now.isoformat(timespec="seconds"),
               "softwareInfo": _software_info(cfg, keys),
               "jwsSignature": crypto.jws_sign(issuer, {"taxRegistrationNumber": c["tax_registration_number"],
                                                        "requestID": s["request_id"]}),
               "requestID": s["request_id"]}
        try:
            status, body = transport(PATHS["obterEstado"], req)
        except AgtError:
            break
        service.touch_agt_communication(conn, company_id, now)
        out["checked"] += 1
        res = (body or {}).get("statusResult") if isinstance(body, dict) else None
        if status != 200 or not res:
            continue
        code = res.get("resultCode")
        if code in (7, 8):                    # prematuro/repetido ou ainda em processamento: tentar mais tarde
            out["in_progress"] += 1
            continue
        if code == 9:                         # cancelado: os documentos voltam a poder ser enviados
            conn.execute(update(db.documents).where(db.documents.c.agt_submission_id == s["request_id"])
                         .values(agt_submission_id=None))
            conn.execute(update(db.agt_submissions).where(db.agt_submissions.c.id == s["id"]).values(status="CANCELLED"))
            continue
        for ds in res.get("documentStatusList", []):
            new = STATUS_MAP.get(ds.get("documentStatus"))
            if not new:
                continue
            r = conn.execute(update(db.documents).where(and_(
                db.documents.c.company_id == company_id, db.documents.c.document_no == ds["documentNo"]))
                .values(agt_validation_status=new, agt_validated_at=service.iso(now)))
            out["updated"] += r.rowcount
        conn.execute(update(db.agt_submissions).where(db.agt_submissions.c.id == s["id"])
                     .values(status="DONE", response_text=json.dumps(body, ensure_ascii=False)[:4000]))
        out["done"] += 1
    return out


def request_series(conn, cfg, keys, company_id, series_id: int, transport: Transport, now: Optional[datetime] = None) -> dict:
    """Pede à AGT o registo de uma série (solicitarSerie). Devolve a resposta tal como veio."""
    now = now or service.now_tz()
    c = conn.execute(select(db.companies).where(db.companies.c.id == company_id)).mappings().one()
    s = conn.execute(select(db.document_series).where(and_(db.document_series.c.id == series_id,
                                                           db.document_series.c.company_id == company_id))).mappings().first()
    if not s:
        raise AgtError("Série não encontrada.")
    sig = {"taxRegistrationNumber": c["tax_registration_number"], "seriesCode": s["series_code"],
           "seriesYear": s["series_year"], "documentType": s["document_type"],
           "firstDocumentNumber": s["first_document_number"]}
    req = {"schemaVersion": SCHEMA_VERSION, "submissionId": _submission_id(),
           "taxRegistrationNumber": c["tax_registration_number"], "submissionTimeStamp": now.isoformat(timespec="seconds"),
           "softwareInfo": _software_info(cfg, keys), "jwsSignature": crypto.jws_sign(_issuer_key(conn, cfg, company_id), sig),
           "seriesCode": s["series_code"], "seriesYear": s["series_year"], "documentType": s["document_type"],
           "firstDocumentNumber": s["first_document_number"]}
    status, body = transport(PATHS["solicitarSerie"], req)
    service.touch_agt_communication(conn, company_id, now)
    ok = status == 200 and isinstance(body, dict) and body.get("resultCode") == 1
    return {"ok": ok, "http": status, "response": body}


def _query(conn, cfg, keys, company_id, transport, now, path, signed: dict, extra: dict) -> dict:
    """Pedido de consulta genérico: cabeçalho comum + assinatura do emitente sobre os campos indicados."""
    now = now or service.now_tz()
    c = conn.execute(select(db.companies).where(db.companies.c.id == company_id)).mappings().one()
    sig = {"taxRegistrationNumber": c["tax_registration_number"], **signed}
    req = {"schemaVersion": SCHEMA_VERSION, "submissionId": _submission_id(),
           "taxRegistrationNumber": c["tax_registration_number"], "submissionTimeStamp": now.isoformat(timespec="seconds"),
           "softwareInfo": _software_info(cfg, keys), "jwsSignature": crypto.jws_sign(_issuer_key(conn, cfg, company_id), sig),
           **extra}
    status, body = transport(path, req)
    service.touch_agt_communication(conn, company_id, now)
    return {"ok": status == 200, "http": status, "response": body}


def list_invoices(conn, cfg, keys, company_id, transport, start_date: str, end_date: str, now=None) -> dict:
    """listarFacturas: facturas registadas na AGT num período. Assinatura sobre NIF, queryStartDate, queryEndDate."""
    return _query(conn, cfg, keys, company_id, transport, now, PATHS["listarFacturas"],
                  {"queryStartDate": start_date, "queryEndDate": end_date},
                  {"queryStartDate": start_date, "queryEndDate": end_date})


def get_invoice(conn, cfg, keys, company_id, transport, document_no: str, now=None) -> dict:
    """consultarFactura: detalhe de uma factura. Assinatura sobre NIF e documentNo (por confirmar)."""
    return _query(conn, cfg, keys, company_id, transport, now, PATHS["consultarFactura"],
                  {"documentNo": document_no}, {"documentNo": document_no})


def list_series(conn, cfg, keys, company_id, transport, series_code: str = "", now=None) -> dict:
    """listarSeries: séries registadas na AGT. O diploma lido (OCR) é ambíguo sobre os campos assinados: por confirmar."""
    signed = {"seriesCode": series_code} if series_code else {}
    return _query(conn, cfg, keys, company_id, transport, now, PATHS["listarSeries"], signed, signed)
