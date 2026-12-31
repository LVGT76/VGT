"""Regras de negócio: empresas, utilizadores, séries e emissão de documentos."""
import hashlib
import json
import os
import secrets
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal as D
from pathlib import Path
from typing import List, Optional
from zoneinfo import ZoneInfo

from sqlalchemy import and_, func, insert, or_, select, update

import base64
import re

from . import crypto, db, rates, stock
from .payload import IssuedDocument, Software, build_document
from .series import WORKING_TYPES, next_document_number, validate_new_series
from .tax import DocumentError, Line, calculate_document

TZ = ZoneInfo("Africa/Luanda")
ISSUABLE = {"FT", "FR", "NC", "ND", "FA", "FG"} | WORKING_TYPES
RECEIVABLE = ("FT", "ND", "FA", "FG")      # documentos a pagar depois, que recebem recibo
CREDITABLE = ("FT", "FR", "FA", "FG")      # documentos que se corrigem por nota de crédito (adiantamentos: art. 8.º n.º 10)
ANNULLABLE = ("FT", "FR", "ND", "FA", "FG")      # documentos com linhas (os recibos têm função própria: issue_receipt)
AGT_BLOCK_DAYS = 60                # DP 71/25, art. 17.º n.º 5
NC_KINDS = ("anulação", "rectificação")
PAYMENT_METHODS = {"NU": "Numerário", "TB": "Transferência bancária", "MB": "Multicaixa", "CD": "Cartão de débito",
                   "CC": "Cartão de crédito", "CH": "Cheque", "OU": "Outro"}


class ServiceError(Exception):
    """Erro de regra de negócio, com mensagem para o utilizador."""


@dataclass
class Config:
    keys_dir: Path = Path(os.environ.get("FACT_KEYS_DIR", "keys"))
    product_id: str = os.environ.get("SOFTWARE_PRODUCT_ID", "VGT")
    product_version: str = os.environ.get("SOFTWARE_VERSION", "1.0.0-rc.3")
    # Número atribuído pela AGT depois da certificação. Enquanto estiver vazio,
    # todos os documentos saem marcados como SEM VALIDADE FISCAL.
    validation_number: str = os.environ.get("SOFTWARE_VALIDATION_NUMBER", "")
    # Bloqueio de emissão após 60 dias sem comunicar à AGT. Fica desligado por omissão
    # enquanto o cliente AGT não estiver ligado a um ambiente real (senão ninguém emitia).
    # Palavra-passe que cifra as chaves privadas em repouso (ficheiros do produtor e chaves das empresas).
    # Tem de ser guardada à parte (variável de ambiente, cofre). Sem ela, as chaves ficam em claro (só desenvolvimento).
    key_passphrase: str = os.environ.get("FACT_KEY_PASSPHRASE", "")
    # Quem PRODUZ o software (vai no cabeçalho do SAF-T): NIF e nome do produtor, não do cliente
    producer_nif: str = os.environ.get("SOFTWARE_PRODUCER_NIF", "")
    producer_name: str = os.environ.get("SOFTWARE_PRODUCER_NAME", "")
    # Envio automático à AGT (segundos entre tentativas; 0 = desligado)
    auto_submit_seconds: float = float(os.environ.get("AGT_AUTO_SECONDS", "0") or 0)
    enforce_agt_block: bool = os.environ.get("ENFORCE_AGT_BLOCK", "0") == "1"

    @property
    def software(self) -> Software:
        return Software(self.product_id, self.product_version, self.validation_number or "PENDENTE")


class ProducerKeys:
    """Chaves do produtor do software (não são do cliente). A privada fica só no servidor."""

    def __init__(self, directory: Path, passphrase: str = ""):
        directory = Path(directory)
        directory.mkdir(parents=True, exist_ok=True)
        self.passphrase = passphrase
        self.classic_private = self._load(directory / "producer_classic.pem", 1024)   # hash em cadeia (SHA-1, 1024 bits)
        self.jws_private = self._load(directory / "producer_jws.pem", 2048)           # jwsSoftwareSignature

    def _load(self, path: Path, bits: int) -> bytes:
        """Devolve a chave em claro (só em memória). Em disco fica cifrada se houver palavra-passe."""
        if not path.exists():
            private, public = crypto.generate_keypair(bits)
            path.write_bytes(crypto.encrypt_pem(private, self.passphrase) if self.passphrase else private)
            os.chmod(path, 0o600)
            path.with_suffix(".pub.pem").write_bytes(public)   # esta é a enviada à AGT no registo do software
        raw = path.read_bytes()
        if crypto.is_encrypted(raw):
            if not self.passphrase:
                raise ServiceError(f"A chave {path.name} está cifrada: defina FACT_KEY_PASSPHRASE.")
            try:
                return crypto.decrypt_pem(raw, self.passphrase)
            except Exception:
                raise ServiceError("FACT_KEY_PASSPHRASE incorrecta: não foi possível abrir as chaves do produtor.")
        if self.passphrase:                        # chave antiga em claro: passa a ficar cifrada
            path.write_bytes(crypto.encrypt_pem(raw, self.passphrase))
        return raw


def now_tz() -> datetime:
    return datetime.now(TZ)


def iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%S")


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2 ** 14, r=8, p=1)
    return f"scrypt${salt.hex()}${digest.hex()}"


def check_password(password: str, stored: str) -> bool:
    try:
        _, salt, digest = stored.split("$")
        candidate = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=2 ** 14, r=8, p=1)
        return secrets.compare_digest(candidate.hex(), digest)
    except ValueError:
        return False


def audit(conn, company_id, user_id, action, entity_type=None, entity_id=None, detail=None):
    conn.execute(insert(db.audit_logs).values(company_id=company_id, user_id=user_id, action=action,
                                              entity_type=entity_type, entity_id=entity_id,
                                              detail=json.dumps(detail, ensure_ascii=False) if detail else None,
                                              created_at=iso(now_tz())))


# ---------------- empresa, utilizadores, sessões ----------------

def setup_company(conn, nif, name, address, city, admin_username, admin_password, admin_name="Administrador",
                  phone=None, email=None, passphrase="", vat_regime="GERAL"):
    if conn.execute(select(func.count()).select_from(db.companies)).scalar() > 0:
        raise ServiceError("A instalação já foi feita.")
    return _create_company(conn, nif, name, address, city, admin_username, admin_password, admin_name, phone, email, passphrase, vat_regime)


def create_company(conn, actor, nif, name, address, city, admin_username, admin_password, admin_name="Administrador",
                   passphrase="", vat_regime="GERAL"):
    """Nova empresa na mesma instalação. Só o administrador da primeira empresa (a «da casa») o pode fazer."""
    first = conn.execute(select(func.min(db.companies.c.id))).scalar()
    if actor["role"] != "admin" or actor["company_id"] != first:
        raise ServiceError("Só o administrador principal pode criar empresas.")
    if conn.execute(select(db.companies.c.id).where(db.companies.c.tax_registration_number == nif)).first():
        raise ServiceError("Já existe uma empresa com esse NIF.")
    cid, uid = _create_company(conn, nif, name, address, city, admin_username, admin_password, admin_name, None, None, passphrase, vat_regime)
    audit(conn, actor["company_id"], actor["id"], "CREATE_COMPANY", "company", cid, {"nif": nif})
    return cid, uid


def issuer_key(conn, cfg, company_id) -> bytes:
    """Chave privada do emitente em claro (decifrada só em memória)."""
    pem = conn.execute(select(db.company_keys.c.issuer_private_pem).where(
        db.company_keys.c.company_id == company_id)).scalar().encode()
    if crypto.is_encrypted(pem):
        if not cfg.key_passphrase:
            raise ServiceError("As chaves das empresas estão cifradas: defina FACT_KEY_PASSPHRASE.")
        return crypto.decrypt_pem(pem, cfg.key_passphrase)
    return pem


def encrypt_company_keys(conn, passphrase: str) -> int:
    """Cifra as chaves das empresas que ainda estejam em claro. Devolve quantas."""
    n = 0
    for r in conn.execute(select(db.company_keys.c.company_id, db.company_keys.c.issuer_private_pem)).all():
        if not crypto.is_encrypted(r.issuer_private_pem.encode()):
            conn.execute(update(db.company_keys).where(db.company_keys.c.company_id == r.company_id)
                         .values(issuer_private_pem=crypto.encrypt_pem(r.issuer_private_pem.encode(), passphrase).decode()))
            n += 1
    return n


def _create_company(conn, nif, name, address, city, admin_username, admin_password, admin_name, phone, email, passphrase, vat_regime="GERAL"):
    if vat_regime not in rates.VAT_REGIMES:
        raise ServiceError("Regime de IVA desconhecido. Escolha regime geral, simplificado ou de exclusão.")
    if len(admin_password) < 8:
        raise ServiceError("A palavra-passe deve ter pelo menos 8 caracteres.")
    if conn.execute(select(db.users.c.id).where(db.users.c.username == admin_username)).first():
        raise ServiceError("Esse nome de utilizador já existe.")
    cid = conn.execute(insert(db.companies).values(tax_registration_number=nif, name=name, address=address, city=city,
                                                   phone=phone, email=email, vat_regime=vat_regime,
                                                   created_at=iso(now_tz()))).inserted_primary_key[0]
    # Chave do emitente. Em produção usar a que a AGT disponibiliza no portal do contribuinte.
    private, public = crypto.generate_keypair(2048)
    if passphrase:
        private = crypto.encrypt_pem(private, passphrase)
    conn.execute(insert(db.company_keys).values(company_id=cid, key_version=1, issuer_private_pem=private.decode(),
                                                issuer_public_pem=public.decode()))
    uid = conn.execute(insert(db.users).values(company_id=cid, username=admin_username, full_name=admin_name,
                                               password_hash=hash_password(admin_password), role="admin",
                                               active=True)).inserted_primary_key[0]
    audit(conn, cid, uid, "SETUP", "company", cid)
    return cid, uid


ROLES = ("admin", "operator", "caixa", "contabilista")


def create_user(conn, company_id, actor_id, username, full_name, password, role="operator"):
    if role not in ROLES:
        raise ServiceError("Perfil inválido.")
    if len(password) < 8:
        raise ServiceError("A palavra-passe deve ter pelo menos 8 caracteres.")
    if conn.execute(select(db.users.c.id).where(db.users.c.username == username)).first():
        raise ServiceError("Esse nome de utilizador já existe.")
    uid = conn.execute(insert(db.users).values(company_id=company_id, username=username, full_name=full_name,
                                               password_hash=hash_password(password), role=role, active=True)).inserted_primary_key[0]
    audit(conn, company_id, actor_id, "CREATE_USER", "user", uid, {"username": username, "role": role})
    return uid


LOGIN_MAX_FAILS, LOGIN_WINDOW_MIN = 8, 15


class LoginBlocked(ServiceError):
    """Demasiadas tentativas falhadas seguidas."""


def _failed_detail(username) -> str:
    return json.dumps({"username": username}, ensure_ascii=False)


def record_failed_login(conn, username):
    """Regista a tentativa falhada. Tem de correr numa transacção própria: a do pedido é desfeita quando há erro."""
    u = conn.execute(select(db.users.c.id, db.users.c.company_id).where(db.users.c.username == username)).first()
    audit(conn, u[1] if u else None, u[0] if u else None, "LOGIN_FAILED", detail={"username": username})


def login(conn, username, password) -> str:
    since = iso(now_tz() - timedelta(minutes=LOGIN_WINDOW_MIN))
    uid = conn.execute(select(db.users.c.id).where(db.users.c.username == username)).scalar()
    if uid:                                    # uma palavra-passe nova «zera» as tentativas falhadas anteriores
        last = conn.execute(select(func.max(db.audit_logs.c.created_at)).where(and_(
            db.audit_logs.c.action.in_(("PASSWORD_CHANGED", "PASSWORD_RESET_FILE")),
            db.audit_logs.c.entity_type == "user", db.audit_logs.c.entity_id == uid))).scalar()
        if last and last >= since:
            since = last + "\x00"                 # estritamente depois da palavra-passe nova
    fails = conn.execute(select(func.count()).select_from(db.audit_logs).where(and_(
        db.audit_logs.c.action == "LOGIN_FAILED", db.audit_logs.c.detail == _failed_detail(username),
        db.audit_logs.c.created_at >= since))).scalar()
    if fails >= LOGIN_MAX_FAILS:
        raise LoginBlocked(f"Demasiadas tentativas falhadas. Aguarde {LOGIN_WINDOW_MIN} minutos e tente de novo.")
    u = conn.execute(select(db.users).where(db.users.c.username == username)).mappings().first()
    if not u or not u["active"] or not check_password(password, u["password_hash"]):
        raise ServiceError("Utilizador ou palavra-passe incorrectos.")
    token = secrets.token_urlsafe(32)
    conn.execute(db.sessions.delete().where(db.sessions.c.created_at < iso(now_tz() - timedelta(hours=12))))   # sessões expiradas
    conn.execute(insert(db.sessions).values(token_hash=hashlib.sha256(token.encode()).hexdigest(), user_id=u["id"],
                                            created_at=iso(now_tz())))
    audit(conn, u["company_id"], u["id"], "LOGIN")
    return token


def logout(conn, token: str):
    conn.execute(db.sessions.delete().where(db.sessions.c.token_hash == hashlib.sha256(token.encode()).hexdigest()))


def user_for_token(conn, token: str, max_age_hours: int = 12):
    row = conn.execute(select(db.users, db.sessions.c.created_at.label("session_at")).join(
        db.sessions, db.sessions.c.user_id == db.users.c.id).where(
        db.sessions.c.token_hash == hashlib.sha256(token.encode()).hexdigest())).mappings().first()
    if not row or not row["active"]:
        return None
    age = now_tz() - datetime.fromisoformat(row["session_at"]).replace(tzinfo=TZ)
    return None if age.total_seconds() > max_age_hours * 3600 else dict(row)


# ---------------- clientes, produtos, séries ----------------

_NIF_OK = re.compile(r"\d{10}|\d{9}[A-Za-z]{2}\d{3}|999999999")
_MAIL_OK = re.compile(r"[^@\s,;]+@[^@\s,;]+\.[^@\s,;]+")


def check_tax_id(value: str) -> str:
    """NIF de empresa (10 dígitos), de pessoa singular (9 dígitos, 2 letras, 3 dígitos) ou consumidor final.
    A mensagem diz o que está mal, porquê e o que fazer."""
    v = re.sub(r"[\s.-]", "", value or "")
    if not v or _NIF_OK.fullmatch(v):
        return v
    if v.isdigit():
        what = f"tem {len(v)} dígitos"
    else:
        what = "não tem o formato de um NIF"
    raise ServiceError(f"O NIF «{value.strip()}» não é válido: {what}. Uma empresa tem 10 dígitos e uma pessoa singular tem "
                       "9 dígitos, 2 letras e 3 dígitos (como no BI). Confira o número no cartão do cliente e corrija-o.")


def check_email(value) -> None:
    if value and not _MAIL_OK.fullmatch(value.strip()):
        raise ServiceError(f"O e-mail «{value.strip()}» não é válido. Falta a parte antes ou depois do @, ou o domínio "
                           "(por exemplo, nome@empresa.ao). Corrija o endereço.")


def create_customer(conn, company_id, user_id, name, tax_id="999999999", address=None, country="AO", email=None,
                    city=None, postal_code=None, phone=None, province=None, municipality=None, neighborhood=None):
    if not name.strip():
        raise ServiceError("Indique o nome do cliente. Sem nome não é possível emitir documentos para ele.")
    tax_id = check_tax_id(tax_id or "")
    check_email(email)
    if conn.execute(select(db.customers.c.id).where(and_(db.customers.c.company_id == company_id,
                                                         db.customers.c.tax_id == (tax_id or "999999999"),
                                                         db.customers.c.name == name.strip()))).first():
        raise ServiceError(f"Já existe um cliente «{name.strip()}» com o NIF {tax_id or '999999999'}. Procure-o na lista de clientes "
                           "em vez de o criar outra vez, ou altere o nome ou o NIF se for outro cliente.")
    cid = conn.execute(insert(db.customers).values(company_id=company_id, tax_id=tax_id or "999999999",
                                                   name=name.strip(), address=address, country=country, email=email,
                                                   city=city, postal_code=postal_code, phone=phone,
                                                   province=province, municipality=municipality, neighborhood=neighborhood,
                                                   active=True)).inserted_primary_key[0]
    audit(conn, company_id, user_id, "CREATE_CUSTOMER", "customer", cid)
    return cid


CUSTOMER_FIELDS = ("name", "tax_id", "address", "email", "city", "postal_code", "phone", "province", "municipality", "neighborhood")
COMPANY_FIELDS = ("vat_regime", "name", "address", "city", "postal_code", "province", "municipality", "neighborhood", "footer_note", "phone", "email", "logo", "brand_color", "allow_negative_stock")
MAX_LOGO = 200_000


def _check_logo(data_url):
    """Só PNG ou JPEG (nunca SVG, que pode levar scripts), até ~200 KB, confirmado pelos primeiros bytes."""
    m = re.fullmatch(r"data:image/(png|jpeg);base64,([A-Za-z0-9+/=]+)", data_url or "")
    if not m:
        raise ServiceError("O logótipo tem de ser uma imagem PNG ou JPEG.")
    try:
        raw = base64.b64decode(m.group(2), validate=True)
    except Exception:
        raise ServiceError("Logótipo inválido.")
    if len(raw) > MAX_LOGO:
        raise ServiceError("O logótipo é demasiado grande (máximo 200 KB).")
    magic = b"\x89PNG\r\n\x1a\n" if m.group(1) == "png" else b"\xff\xd8\xff"
    if not raw.startswith(magic):
        raise ServiceError("O ficheiro não é uma imagem %s válida." % m.group(1).upper())


def update_customer(conn, company_id, user_id, customer_id, **fields):
    """Edita a ficha. Os documentos já emitidos guardam a sua própria cópia e não mudam."""
    vals = {k: v for k, v in fields.items() if k in CUSTOMER_FIELDS and v is not None}
    if "name" in vals and not vals["name"].strip():
        raise ServiceError("Indique o nome do cliente. Sem nome não é possível emitir documentos para ele.")
    if "tax_id" in vals:
        vals["tax_id"] = check_tax_id(vals["tax_id"]) or "999999999"
    check_email(vals.get("email"))
    r = conn.execute(update(db.customers).where(and_(db.customers.c.id == customer_id,
                                                    db.customers.c.company_id == company_id)).values(**vals))
    if not r.rowcount:
        raise ServiceError("Cliente não encontrado.")
    audit(conn, company_id, user_id, "UPDATE_CUSTOMER", "customer", customer_id)


def update_company(conn, company_id, user_id, **fields):
    """Dados da empresa para impressão e SAF-T. O NIF não se altera aqui."""
    vals = {k: v for k, v in fields.items() if k in COMPANY_FIELDS and v is not None}
    for k in ("name", "address", "city"):
        if k in vals and not vals[k].strip():
            raise ServiceError("Nome, morada e cidade são obrigatórios.")
    if "logo" in vals:
        if vals["logo"] == "":
            vals["logo"] = None            # remover o logótipo
        else:
            _check_logo(vals["logo"])
    if "brand_color" in vals:
        if vals["brand_color"] == "":
            vals["brand_color"] = None
        elif not re.fullmatch(r"#[0-9a-fA-F]{6}", vals["brand_color"]):
            raise ServiceError("A cor tem de ser do tipo #0f3d3e.")
    if "allow_negative_stock" in vals:
        vals["allow_negative_stock"] = 1 if vals["allow_negative_stock"] else 0
    regime_change = None
    if "vat_regime" in vals:
        if vals["vat_regime"] not in rates.VAT_REGIMES:
            raise ServiceError("Regime de IVA desconhecido. Escolha regime geral, simplificado ou de exclusão.")
        old = conn.execute(select(db.companies.c.vat_regime).where(db.companies.c.id == company_id)).scalar() or "GERAL"
        if old != vals["vat_regime"]:
            regime_change = {"from": old, "to": vals["vat_regime"]}
        else:
            del vals["vat_regime"]
    if vals:
        conn.execute(update(db.companies).where(db.companies.c.id == company_id).values(**vals))
    audit(conn, company_id, user_id, "UPDATE_COMPANY", "company", company_id, regime_change and {"vat_regime": regime_change})


def create_product(conn, company_id, user_id, code, description, price, kind="P", unit="UN", tax_type="IVA",
                   tax_percentage=D("14"), tax_region="AO", tax_code=None, tax_exemption_code=None,
                   track_stock=False, stock_min=0, barcode=None, category=None, brand=None):
    price, pct = D(str(price)), D(str(tax_percentage))
    if track_stock and kind == "S":
        raise ServiceError("Serviços não têm controlo de stock.")
    barcode = (barcode or "").strip() or None
    if barcode and conn.execute(select(db.products.c.id).where(and_(db.products.c.company_id == company_id,
                                                                    db.products.c.barcode == barcode))).first():
        raise ServiceError("Já existe um produto com esse código de barras.")
    if price < 0:
        raise ServiceError("O preço não pode ser negativo.")
    if kind not in ("P", "S"):
        raise ServiceError("Tipo deve ser P (produto) ou S (serviço).")
    try:   # valida taxa e isenção com as mesmas regras da emissão
        from .tax import calculate_line
        calculate_line(Line(description, D("1"), price, tax_type, pct, tax_exemption_code, tax_region=tax_region))
    except DocumentError as e:
        raise ServiceError(str(e))
    try:
        pid = conn.execute(insert(db.products).values(
            company_id=company_id, code=code, kind=kind, description=description, unit=unit, price=price,
            tax_type=tax_type, tax_percentage=pct, tax_region=tax_region, tax_code=tax_code,
            tax_exemption_code=tax_exemption_code, active=True, track_stock=1 if track_stock else 0,
            stock_min=D(str(stock_min)), barcode=barcode,
            category=(category or "").strip()[:60] or None, brand=(brand or "").strip()[:60] or None)).inserted_primary_key[0]
    except Exception as e:
        if "UNIQUE" in str(e).upper() or "duplicate" in str(e).lower():
            raise ServiceError("Já existe um produto com esse código.")
        raise
    audit(conn, company_id, user_id, "CREATE_PRODUCT", "product", pid)
    return pid


PRODUCT_EDITABLE = ("description", "price", "unit", "barcode", "track_stock", "stock_min", "active", "category", "brand")


def update_product(conn, company_id, user_id, product_id, **fields):
    """Edita a ficha. Os documentos já emitidos guardam os seus próprios valores e não mudam."""
    vals = {k: v for k, v in fields.items() if k in PRODUCT_EDITABLE and v is not None}
    p = conn.execute(select(db.products).where(and_(db.products.c.id == product_id,
                                                    db.products.c.company_id == company_id))).mappings().first()
    if not p:
        raise ServiceError("Produto não encontrado.")
    if "description" in vals and not str(vals["description"]).strip():
        raise ServiceError("Indique a descrição.")
    if "price" in vals:
        vals["price"] = D(str(vals["price"]))
        if vals["price"] < 0:
            raise ServiceError("O preço não pode ser negativo.")
    if "stock_min" in vals:
        vals["stock_min"] = D(str(vals["stock_min"]))
    if "track_stock" in vals:
        vals["track_stock"] = 1 if vals["track_stock"] else 0
        if vals["track_stock"] and p["kind"] == "S":
            raise ServiceError("Serviços não têm controlo de stock.")
    if "active" in vals:
        vals["active"] = bool(vals["active"])
    for k in ("category", "brand"):
        if k in vals:
            vals[k] = (vals[k] or "").strip()[:60] or None
    if "barcode" in vals:
        vals["barcode"] = (vals["barcode"] or "").strip() or None
        if vals["barcode"] and conn.execute(select(db.products.c.id).where(and_(
                db.products.c.company_id == company_id, db.products.c.barcode == vals["barcode"],
                db.products.c.id != product_id))).first():
            raise ServiceError("Já existe um produto com esse código de barras.")
    if vals:
        conn.execute(update(db.products).where(db.products.c.id == product_id).values(**vals))
    audit(conn, company_id, user_id, "UPDATE_PRODUCT", "product", product_id)


def stock_precheck(conn, company_id, doc_type, items):
    """Avisos de stock antes de emitir (levanta ServiceError se a empresa não admite stock negativo)."""
    if doc_type not in stock.DEDUCT_TYPES:
        return []
    ids = [i["product_id"] for i in items if i.get("product_id")]
    if not ids:
        return []
    codes = {r["id"]: r["code"] for r in conn.execute(select(db.products.c.id, db.products.c.code).where(
        and_(db.products.c.company_id == company_id, db.products.c.id.in_(ids)))).mappings()}
    need = {}
    for i in items:
        c = codes.get(i.get("product_id"))
        if c:
            need[c] = need.get(c, D(0)) + D(str(i["quantity"]))
    try:
        return stock.check_available(conn, company_id, need)
    except stock.StockError as e:
        raise ServiceError(str(e))


def create_series(conn, company_id, user_id, document_type, series_code, series_year, today=None):
    today = today or now_tz().date()
    try:
        validate_new_series(document_type, series_code, int(series_year), today)
    except Exception as e:
        raise ServiceError(str(e))
    try:
        sid = conn.execute(insert(db.document_series).values(
            company_id=company_id, document_type=document_type, series_code=series_code, series_year=int(series_year),
            first_document_number=1, current_number=0, active=1)).inserted_primary_key[0]
    except Exception as e:
        if "UNIQUE" in str(e).upper() or "duplicate" in str(e).lower():
            raise ServiceError("Essa série já existe.")
        raise
    audit(conn, company_id, user_id, "CREATE_SERIES", "series", sid, {"type": document_type, "code": series_code})
    return sid



def _add_business_days(d: date, n: int) -> date:
    """Soma n dias úteis (segunda a sexta). NÃO conhece feriados: por confirmar o calendário da AGT."""
    while n > 0:
        d += timedelta(days=1)
        if d.weekday() < 5:
            n -= 1
    return d


def global_invoice_reason(start, end, docs) -> str:
    """Factura global (DP 71/25, art. 8.º n.º 2): periodicidade máxima mensal e documentos de suporte identificados."""
    try:
        a, b = date.fromisoformat(str(start)), date.fromisoformat(str(end))
    except (TypeError, ValueError):
        raise ServiceError("A factura global exige o período (datas de início e fim).")
    if b < a:
        raise ServiceError("O fim do período não pode ser anterior ao início.")
    if b > _add_month(a) - timedelta(days=1):
        raise ServiceError("A factura global tem periodicidade máxima mensal.")
    if not docs or not docs.strip():
        raise ServiceError("Identifique os documentos de suporte (guias de remessa, folhas de serviço...).")
    text_ = f"Período {a.isoformat()} a {b.isoformat()}. Suporte: {docs.strip()}"
    if len(text_) > 200:
        raise ServiceError("A lista de documentos de suporte é demasiado longa (máx. cerca de 150 caracteres).")
    return text_


def _add_month(d: date) -> date:
    y, m = (d.year + 1, 1) if d.month == 12 else (d.year, d.month + 1)
    last = [31, 29 if y % 4 == 0 and (y % 100 or y % 400 == 0) else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31][m - 1]
    return date(y, m, min(d.day, last))


def global_invoice_warning(period_end: str, today: date) -> Optional[str]:
    """A factura global deve ser emitida até ao 5.º dia útil seguinte ao fim do período (art. 8.º n.º 3)."""
    limit = _add_business_days(date.fromisoformat(period_end), 5)
    if today > limit:
        return f"Emitida depois do 5.º dia útil após o período ({limit.isoformat()}, sem contar feriados)."
    return None



def transport_reason(t) -> str:
    """Guia de transporte: origem, destino e viatura (campos de texto). POR CONFIRMAR: requisitos legais completos."""
    t = t or {}
    parts = [("Origem", t.get("origem")), ("Destino", t.get("destino")), ("Matrícula", t.get("matricula"))]
    if not (t.get("origem") or "").strip() or not (t.get("destino") or "").strip():
        raise ServiceError("A guia de transporte exige o local de origem e o de destino.")
    text_ = "; ".join(f"{k}: {v.strip()}" for k, v in parts if v and v.strip())
    if len(text_) > 200:
        raise ServiceError("Os dados de transporte são demasiado longos.")
    return text_


def convert_working_document(conn, cfg, keys, company_id, user_id, doc_id, target_type, payment_method=None, now=None,
                               warnings=None) -> int:
    """Transforma um orçamento, proforma ou guia numa factura (FT) ou factura-recibo (FR) com as mesmas linhas e preços."""
    if target_type not in ("FT", "FR"):
        raise ServiceError("Só se converte em factura (FT) ou factura-recibo (FR).")
    found = get_document(conn, company_id, doc_id)
    if not found or found[0]["document_type"] not in WORKING_TYPES:
        raise ServiceError("Só se convertem orçamentos, proformas e guias.")
    d, lines = found
    done = conn.execute(select(db.documents.c.document_no).where(and_(
        db.documents.c.reference_document_id == doc_id, db.documents.c.document_type.in_(("FT", "FR")),
        db.documents.c.annulled_at.is_(None)))).scalar()
    if done:
        raise ServiceError(f"Este documento já foi convertido em {done}.")
    items = []
    for l in lines:
        p = conn.execute(select(db.products.c.id).where(and_(db.products.c.company_id == company_id,
                                                             db.products.c.code == l["product_code"],
                                                             db.products.c.active == True))).scalar()  # noqa: E712
        if not p:
            raise ServiceError(f"O produto «{l['product_code']}» já não existe ou está inactivo.")
        items.append({"product_id": p, "quantity": l["quantity"], "unit_price": l["unit_price"], "discount": l["discount"]})
    w = stock_precheck(conn, company_id, target_type, items)      # levanta erro se a empresa não admite stock negativo
    if warnings is not None:
        warnings.extend(w)
    return issue_document(conn, cfg, keys, company_id, user_id, target_type, items, d["customer_id"],
                          payment_method=payment_method, now=now, from_document_id=doc_id)


# ---------------- emissão ----------------

def _credited(conn, line_id) -> D:
    q = select(func.coalesce(func.sum(db.document_lines.c.quantity), 0)).where(db.document_lines.c.reference_line_id == line_id)
    return D(str(conn.execute(q).scalar() or 0))


def issue_document(conn, cfg: Config, keys: ProducerKeys, company_id: int, user_id: int, doc_type: str,
                   items: List[dict], customer_id: Optional[int] = None, withholding_rate=D("0"),
                   reference_document_id: Optional[int] = None, reason: Optional[str] = None,
                   now: Optional[datetime] = None, nc_kind: Optional[str] = None, period_start: Optional[str] = None,
                   period_end: Optional[str] = None, support_docs: Optional[str] = None,
                   payment_method: Optional[str] = None, from_document_id: Optional[int] = None,
                   transport: Optional[dict] = None, return_stock: bool = False,
                   refund_method: Optional[str] = None, notes: Optional[str] = None,
                   payment_days: Optional[int] = None) -> int:
    if doc_type not in ISSUABLE:
        raise ServiceError(f"Tipo de documento ainda não suportado: {doc_type}")
    if not items:
        raise ServiceError("O documento não tem linhas.")
    now = now or now_tz()
    _check_can_issue(conn, cfg, company_id, now)
    company = conn.execute(select(db.companies).where(db.companies.c.id == company_id)).mappings().one()
    regime_code = rates.REGIME_CODE.get(company["vat_regime"] or "GERAL")   # simplificado e exclusão não liquidam IVA aos clientes
    ckeys = conn.execute(select(db.company_keys).where(db.company_keys.c.company_id == company_id)).mappings().one()
    series = _series_for(conn, company_id, doc_type, now)

    # cliente (cópia dos dados à data da emissão)
    if customer_id:
        cust = conn.execute(select(db.customers).where(and_(db.customers.c.id == customer_id,
                                                           db.customers.c.company_id == company_id))).mappings().first()
        if not cust:
            raise ServiceError("Cliente não encontrado.")
        snap = dict(tax_id=cust["tax_id"], name=cust["name"], address=cust["address"], country=cust["country"])
    else:
        snap = dict(tax_id="999999999", name="Consumidor final", address=None, country="AO")

    lines, refs, rate, original = [], [], D(str(withholding_rate)), None
    if doc_type == "FR":
        payment_method = payment_method or "NU"
        if payment_method not in PAYMENT_METHODS:
            raise ServiceError("Meio de pagamento inválido.")
    else:
        payment_method = None
    if doc_type == "GT":
        reason = transport_reason(transport)
    if doc_type == "FG":
        reason = global_invoice_reason(period_start, period_end, support_docs)
    if doc_type == "ND":
        if not reference_document_id or not reason or not reason.strip():
            raise ServiceError("A nota de débito exige o documento de origem e o motivo.")
        if len(reason) > 60:
            raise ServiceError("O motivo pode ter no máximo 60 caracteres.")
        original = conn.execute(select(db.documents).where(and_(
            db.documents.c.id == reference_document_id, db.documents.c.company_id == company_id))).mappings().first()
        if not original or original["document_type"] not in ("FT", "FR") or original["annulled_at"]:
            raise ServiceError("Documento de origem inválido (factura ou factura-recibo não anulada).")
        snap = dict(tax_id=original["customer_tax_id"], name=original["customer_name"],
                    address=original["customer_address"], country=original["customer_country"])
        customer_id = original["customer_id"]
    if doc_type == "NC":
        if not reference_document_id or not reason or not reason.strip():
            raise ServiceError("A nota de crédito exige o documento de origem e o motivo.")
        if nc_kind not in NC_KINDS:      # DP 71/25, art. 8.º n.º 5: tem de conter «anulação» ou «rectificação»
            raise ServiceError("A nota de crédito tem de indicar se é «anulação» ou «rectificação».")
        if refund_method and refund_method not in PAYMENT_METHODS:
            raise ServiceError("Meio de devolução inválido.")
        reason = f"{nc_kind}: {reason.strip()}"
        if len(reason) > 60:
            raise ServiceError("O motivo (com a expressão «anulação»/«rectificação») pode ter no máximo 60 caracteres.")
        original = conn.execute(select(db.documents).where(and_(
            db.documents.c.id == reference_document_id, db.documents.c.company_id == company_id))).mappings().first()
        if not original or original["document_type"] not in CREDITABLE:
            raise ServiceError("Documento de origem inválido (tem de ser uma factura, factura-recibo, de adiantamento ou global).")
        if original["annulled_at"]:
            raise ServiceError("Esse documento já foi anulado.")
        snap = dict(tax_id=original["customer_tax_id"], name=original["customer_name"],
                    address=original["customer_address"], country=original["customer_country"])
        customer_id, rate = original["customer_id"], D(str(original["withholding_rate"]))
        for it in items:
            if it.get("line_id") is None:
                raise ServiceError("Cada linha da nota tem de indicar a linha do documento original.")
            ol = conn.execute(select(db.document_lines).where(and_(
                db.document_lines.c.id == it["line_id"], db.document_lines.c.document_id == original["id"]))).mappings().first()
            if not ol:
                raise ServiceError("Linha de origem não encontrada.")
            qty = D(str(it["quantity"]))
            if qty <= 0 or qty > ol["quantity"] - _credited(conn, ol["id"]):
                raise ServiceError(f"Quantidade a creditar inválida para «{ol['description']}».")
            disc = (ol["discount"] * qty / ol["quantity"]).quantize(D("0.01"))
            lines.append(Line(ol["description"], qty, ol["unit_price"], ol["tax_type"], ol["tax_percentage"],
                              ol["tax_exemption_code"], disc, bool(ol["is_service"]), ol["product_code"], ol["unit"],
                              ol["tax_code"], ol["tax_region"]))
            refs.append(ol["id"])
    else:
        for it in items:
            if it.get("product_id") is None:
                raise ServiceError("Cada linha do documento tem de indicar um produto ou serviço.")
            p = conn.execute(select(db.products).where(and_(db.products.c.id == it["product_id"],
                                                           db.products.c.company_id == company_id,
                                                           db.products.c.active == True))).mappings().first()  # noqa: E712
            if not p:
                raise ServiceError("Produto não encontrado.")
            if regime_code:
                lines.append(Line(p["description"], D(str(it["quantity"])), D(str(it.get("unit_price", p["price"]))),
                                  "IVA", D("0"), regime_code,
                                  D(str(it.get("discount", 0))), p["kind"] == "S", p["code"], p["unit"], rates.default_tax_code(0),
                                  "AO"))
            else:
                lines.append(Line(p["description"], D(str(it["quantity"])), D(str(it.get("unit_price", p["price"]))),
                                  p["tax_type"], p["tax_percentage"], p["tax_exemption_code"],
                                  D(str(it.get("discount", 0))), p["kind"] == "S", p["code"], p["unit"], p["tax_code"],
                                  p["tax_region"]))
            refs.append(None)

    try:
        totals = calculate_document(lines, withholding_rate=rate)
    except DocumentError as e:
        raise ServiceError(str(e))

    # A partir daqui tudo na mesma transacção: se falhar, o número volta atrás.
    doc_no, doc_date, entry, previous, h = _number_and_hash(conn, keys, company_id, series, doc_type, now,
                                                            totals.gross_total)

    issued = IssuedDocument(
        document_no=doc_no, document_type=doc_type, document_date=doc_date, system_entry_date=entry,
        tax_registration_number=company["tax_registration_number"], company_name=company["name"],
        customer_tax_id=snap["tax_id"], customer_country=snap["country"], totals=totals,
        reference_no=original["document_no"] if original else None, reference_reason=reason,
        withholding_description=f"Imposto Industrial {rate}%" if rate > 0 else None)
    terms = due = None
    if payment_days is not None and doc_type in ("FT", "ND", "FA", "FG"):
        if not 0 <= int(payment_days) <= 365:
            raise ServiceError("Prazo de pagamento inválido (0 a 365 dias).")
        terms = "Pronto pagamento" if int(payment_days) == 0 else f"{int(payment_days)} dias"
        due = (date.fromisoformat(doc_date) + timedelta(days=int(payment_days))).isoformat()
    working = doc_type in WORKING_TYPES
    payload = {"jwsDocumentSignature": ""} if working else build_document(issued, issuer_key(conn, cfg, company_id))

    doc_id = conn.execute(insert(db.documents).values(
        company_id=company_id, series_id=series["id"], document_no=doc_no, document_type=doc_type, status="N",
        agt_validation_status="NOT_APPLICABLE" if working else "PENDING",
        in_contingency=1 if get_state(conn, company_id)["contingency_since"] else 0, payment_method=payment_method,
        document_date=doc_date, system_entry_date=entry,
        reference_document_id=original["id"] if original else from_document_id, reason=reason,
        notes=(notes or "").strip()[:300] or None, payment_terms=terms, due_date=due, customer_id=customer_id,
        customer_tax_id=snap["tax_id"], customer_name=snap["name"], customer_address=snap["address"],
        customer_country=snap["country"], net_total=totals.net_total, tax_payable=totals.tax_payable,
        gross_total=totals.gross_total, withholding_rate=rate, withholding_total=totals.withholding,
        previous_hash=previous, hash=h, hash_control=crypto.hash_control(h), key_version=ckeys["key_version"],
        jws_document_signature=payload["jwsDocumentSignature"], payload_json=json.dumps(payload, ensure_ascii=False),
        created_by=user_id, created_at=entry)).inserted_primary_key[0]

    for n, (res, ref) in enumerate(zip(totals.lines, refs), start=1):
        l = res.line
        conn.execute(insert(db.document_lines).values(
            document_id=doc_id, line_number=n, product_code=l.product_code, description=l.description,
            quantity=l.quantity, unit=l.unit_of_measure, unit_price=l.unit_price, discount=l.discount,
            net_amount=res.net, tax_type=l.tax_type,
            tax_code=l.tax_code or (rates.default_tax_code(l.tax_percentage) if l.tax_type != "NS" else "NS"),
            tax_percentage=l.tax_percentage, tax_region=l.tax_region, tax_contribution=res.tax,
            tax_exemption_code=l.tax_exemption_code, is_service=l.is_service, reference_line_id=ref))
    if doc_type == "NC" and refund_method:
        conn.execute(insert(db.cash_refunds).values(company_id=company_id, document_id=doc_id, user_id=user_id,
                                                    method=refund_method, amount=totals.gross_total, created_at=entry))
    stock.apply_document(conn, company_id, user_id, doc_id, doc_type,
                         [(res.line.product_code, res.line.quantity) for res in totals.lines], return_stock)
    audit(conn, company_id, user_id, "ISSUE", "document", doc_id, {"document_no": doc_no, "gross_total": str(totals.gross_total)})
    return doc_id


# ---------------- estado da empresa: contingência e bloqueio ----------------

def get_state(conn, company_id) -> dict:
    row = conn.execute(select(db.company_state).where(db.company_state.c.company_id == company_id)).mappings().first()
    if not row:
        conn.execute(insert(db.company_state).values(company_id=company_id))
        row = conn.execute(select(db.company_state).where(db.company_state.c.company_id == company_id)).mappings().one()
    return dict(row)


def set_contingency(conn, company_id, user_id, active: bool, now=None) -> dict:
    now = now or now_tz()
    st = get_state(conn, company_id)
    if active and not st["contingency_since"]:
        conn.execute(update(db.company_state).where(db.company_state.c.company_id == company_id)
                     .values(contingency_since=iso(now), contingency_notified_at=None))
    elif not active:
        conn.execute(update(db.company_state).where(db.company_state.c.company_id == company_id)
                     .values(contingency_since=None))
    audit(conn, company_id, user_id, "CONTINGENCY_ON" if active else "CONTINGENCY_OFF")
    return get_state(conn, company_id)


def mark_contingency_notified(conn, company_id, user_id, now=None) -> dict:
    """Regista que o utilizador avisou a AGT (art. 18.º n.º 4). O aviso em si é feito fora do software."""
    st = get_state(conn, company_id)
    if not st["contingency_since"]:
        raise ServiceError("A empresa não está em contingência.")
    conn.execute(update(db.company_state).where(db.company_state.c.company_id == company_id)
                 .values(contingency_notified_at=iso(now or now_tz())))
    audit(conn, company_id, user_id, "CONTINGENCY_NOTIFIED")
    return get_state(conn, company_id)


def touch_agt_communication(conn, company_id, now=None):
    get_state(conn, company_id)
    conn.execute(update(db.company_state).where(db.company_state.c.company_id == company_id)
                 .values(last_agt_communication=iso(now or now_tz())))


def _parse(ts: str) -> datetime:
    dt = datetime.fromisoformat(ts)
    return dt if dt.tzinfo else dt.replace(tzinfo=TZ)       # createdAt antigos podem não ter fuso


def days_without_agt(conn, company_id, now=None) -> int:
    now = now or now_tz()
    st = get_state(conn, company_id)
    base = st["last_agt_communication"] or conn.execute(
        select(db.companies.c.created_at).where(db.companies.c.id == company_id)).scalar()
    return max(0, (now - _parse(base)).days) if base else 0


def compliance(conn, company_id, cfg, now=None) -> dict:
    """Avisos que a interface mostra: contingência, dias sem comunicar e documentos por enviar há mais de 24 h."""
    now = now or now_tz()
    st = get_state(conn, company_id)
    days = days_without_agt(conn, company_id, now)
    pend = conn.execute(select(db.documents.c.system_entry_date).where(and_(
        db.documents.c.company_id == company_id, db.documents.c.agt_validation_status == "PENDING"))).scalars().all()
    late = sum(1 for e in pend if (now - _parse(e)).total_seconds() > 24 * 3600)
    near = sum(1 for e in pend if 20 * 3600 < (now - _parse(e)).total_seconds() <= 24 * 3600)
    return {"in_contingency": bool(st["contingency_since"]), "contingency_since": st["contingency_since"],
            "contingency_notified_at": st["contingency_notified_at"],
            "days_without_agt": days, "block_days": AGT_BLOCK_DAYS, "block_enforced": cfg.enforce_agt_block,
            "blocked": cfg.enforce_agt_block and days > AGT_BLOCK_DAYS,
            "pending_documents": len(pend), "pending_over_24h": late, "pending_near_24h": near}


def _check_can_issue(conn, cfg, company_id, now):
    if cfg.enforce_agt_block and days_without_agt(conn, company_id, now) > AGT_BLOCK_DAYS:
        raise ServiceError("Emissão bloqueada: passaram mais de 60 dias sem comunicação com a AGT (DP 71/25, art. 17.º n.º 5).")


def _series_for(conn, company_id, doc_type, now):
    series = conn.execute(select(db.document_series).where(and_(
        db.document_series.c.company_id == company_id, db.document_series.c.document_type == doc_type,
        db.document_series.c.series_year == now.year, db.document_series.c.active == 1))).mappings().first()
    if not series:
        raise ServiceError(f"Não há série activa de {doc_type} para {now.year}. Crie-a em Séries.")
    return series


def _number_and_hash(conn, keys, company_id, series, doc_type, now, gross):
    """Atribui o número e calcula o hash em cadeia (tudo na transacção do chamador)."""
    doc_no = next_document_number(conn, company_id, doc_type, series["series_code"])
    doc_date, entry = now.strftime("%Y-%m-%d"), iso(now)
    previous = conn.execute(select(db.documents.c.hash).where(db.documents.c.series_id == series["id"])
                            .order_by(db.documents.c.id.desc()).limit(1)).scalar() or ""
    h = crypto.sign_hash(keys.classic_private, doc_date, entry, doc_no, gross, previous)
    return doc_no, doc_date, entry, previous, h


def balance_of(conn, doc: dict) -> D:
    """Saldo por receber de uma factura (FT): bruto − notas de crédito − recibos. FR e restantes: 0."""
    if doc["document_type"] not in RECEIVABLE or doc.get("annulled_at"):
        return D("0.00")
    receipted = conn.execute(select(func.coalesce(func.sum(db.documents.c.gross_total), 0)).where(and_(
        db.documents.c.reference_document_id == doc["id"], db.documents.c.document_type == "RC"))).scalar()
    bal = D(str(doc["gross_total"])) - credited_totals(conn, doc["id"]) - D(str(receipted or 0))
    return max(D("0.00"), bal).quantize(D("0.01"))


def issue_receipt(conn, cfg, keys, company_id, user_id, source_document_id, amount, method="NU", now=None) -> int:
    """Recibo (RC) de um pagamento, total ou parcial, de uma factura (FT)."""
    now = now or now_tz()
    _check_can_issue(conn, cfg, company_id, now)
    if method not in PAYMENT_METHODS:
        raise ServiceError("Meio de pagamento inválido.")
    src = conn.execute(select(db.documents).where(and_(db.documents.c.id == source_document_id,
                                                       db.documents.c.company_id == company_id))).mappings().first()
    if not src or src["document_type"] not in RECEIVABLE:
        raise ServiceError("O recibo só se emite sobre uma factura (FT), de adiantamento (FA), global (FG) ou nota de débito (ND). A factura-recibo já está paga.")
    if src["annulled_at"]:
        raise ServiceError("Esse documento foi anulado.")
    amount = D(str(amount)).quantize(D("0.01"))
    balance = balance_of(conn, dict(src))
    if amount <= 0:
        raise ServiceError("O valor do recibo tem de ser positivo.")
    if amount > balance:
        raise ServiceError(f"O valor excede o saldo em aberto ({balance}).")

    # Repartição entre valor líquido e imposto. Se paga o saldo todo usa-se o que resta (sem
    # diferenças de arredondamento); se for parcial reparte-se proporcionalmente. REGRA POR CONFIRMAR.
    paid_net = D(str(conn.execute(select(func.coalesce(func.sum(db.documents.c.net_total), 0)).where(and_(
        db.documents.c.reference_document_id == src["id"], db.documents.c.document_type == "RC"))).scalar() or 0))
    nc_net = D(str(conn.execute(select(func.coalesce(func.sum(db.documents.c.net_total), 0)).where(and_(
        db.documents.c.reference_document_id == src["id"], db.documents.c.document_type == "NC"))).scalar() or 0))
    remaining_net = D(str(src["net_total"])) - nc_net - paid_net
    if amount == balance:
        net = remaining_net
    else:
        net = (remaining_net * amount / balance).quantize(D("0.01"))
    tax = amount - net
    wh = (D(str(src["withholding_total"])) * amount / D(str(src["gross_total"]))).quantize(D("0.01"))

    series = _series_for(conn, company_id, "RC", now)
    doc_no, doc_date, entry, previous, h = _number_and_hash(conn, keys, company_id, series, "RC", now, amount)
    company = conn.execute(select(db.companies).where(db.companies.c.id == company_id)).mappings().one()
    ckeys = conn.execute(select(db.company_keys).where(db.company_keys.c.company_id == company_id)).mappings().one()
    from .tax import Totals
    totals = Totals([], net, tax, amount, wh, amount - wh)
    issued = IssuedDocument(
        document_no=doc_no, document_type="RC", document_date=doc_date, system_entry_date=entry,
        tax_registration_number=company["tax_registration_number"], company_name=company["name"],
        customer_tax_id=src["customer_tax_id"], customer_country=src["customer_country"], totals=totals,
        reference_no=src["document_no"], withholding_description=f"Imposto Industrial {src['withholding_rate']}%" if wh > 0 else None,
        sources=[{"originating_no": src["document_no"], "document_date": src["document_date"], "net": net}])
    payload = build_document(issued, issuer_key(conn, cfg, company_id))
    in_cont = 1 if get_state(conn, company_id)["contingency_since"] else 0
    doc_id = conn.execute(insert(db.documents).values(
        company_id=company_id, series_id=series["id"], document_no=doc_no, document_type="RC", status="N",
        in_contingency=in_cont, payment_method=method, document_date=doc_date, system_entry_date=entry, reference_document_id=src["id"],
        reason=PAYMENT_METHODS[method], customer_id=src["customer_id"], customer_tax_id=src["customer_tax_id"],
        customer_name=src["customer_name"], customer_address=src["customer_address"],
        customer_country=src["customer_country"], net_total=net, tax_payable=tax, gross_total=amount,
        withholding_rate=src["withholding_rate"], withholding_total=wh, previous_hash=previous, hash=h,
        hash_control=crypto.hash_control(h), key_version=ckeys["key_version"],
        jws_document_signature=payload["jwsDocumentSignature"], payload_json=json.dumps(payload, ensure_ascii=False),
        created_by=user_id, created_at=entry)).inserted_primary_key[0]
    audit(conn, company_id, user_id, "ISSUE", "document", doc_id, {"document_no": doc_no, "gross_total": str(amount)})
    return doc_id



def annul_document(conn, company_id, user_id, doc_id, reason: str, not_sent_to_buyer: bool):
    """Anulação no software, sem nota de crédito (DP 71/25, art. 8.º n.º 8 e 9).

    Só se admite quando a factura NÃO foi enviada ao adquirente (n.º 9) e ainda não tem notas de crédito
    nem recibos. O n.º 8 (rectificação de requisitos do art. 10.º n.º 1 a) não está modelado: a
    alínea não foi confirmada no texto lido. O documento original não é alterado; fica só marcado.
    POR CONFIRMAR: como comunicar a anulação à AGT.
    """
    if not reason or not reason.strip() or len(reason) > 200:
        raise ServiceError("Indique o motivo da anulação (até 200 caracteres).")
    if not not_sent_to_buyer:
        raise ServiceError("Se a factura já foi entregue ao adquirente, a anulação faz-se por nota de crédito.")
    d = conn.execute(select(db.documents).where(and_(db.documents.c.id == doc_id,
                                                     db.documents.c.company_id == company_id))).mappings().first()
    if not d or d["document_type"] not in ANNULLABLE:
        raise ServiceError("Só se anulam facturas, facturas-recibo, de adiantamento, globais e notas de débito.")
    if d["annulled_at"]:
        raise ServiceError("Esse documento já foi anulado.")
    has_children = conn.execute(select(func.count()).select_from(db.documents).where(
        db.documents.c.reference_document_id == doc_id)).scalar()
    if has_children:
        raise ServiceError("O documento já tem notas de crédito/débito ou recibos; anule-o por nota de crédito.")
    conn.execute(update(db.documents).where(db.documents.c.id == doc_id).values(
        annulled_at=iso(now_tz()), annulled_reason=reason.strip(), annulled_by=user_id))
    stock.reverse_document(conn, company_id, user_id, doc_id)
    audit(conn, company_id, user_id, "ANNUL", "document", doc_id, {"reason": reason.strip(), "document_no": d["document_no"]})


def list_users(conn, company_id):
    rows = conn.execute(select(db.users.c.id, db.users.c.username, db.users.c.full_name, db.users.c.role,
                               db.users.c.active).where(db.users.c.company_id == company_id)
                        .order_by(db.users.c.username)).mappings().all()
    return [dict(r) for r in rows]


def _user_of(conn, company_id, user_id):
    u = conn.execute(select(db.users).where(and_(db.users.c.id == user_id, db.users.c.company_id == company_id))).mappings().first()
    if not u:
        raise ServiceError("Utilizador não encontrado.")
    return u


def set_user_active(conn, company_id, actor_id, user_id, active: bool):
    u = _user_of(conn, company_id, user_id)
    if not active:
        if u["id"] == actor_id:
            raise ServiceError("Não pode desactivar a sua própria conta.")
        admins = conn.execute(select(func.count()).select_from(db.users).where(and_(
            db.users.c.company_id == company_id, db.users.c.role == "admin", db.users.c.active == True))).scalar()  # noqa: E712
        if u["role"] == "admin" and u["active"] and admins <= 1:
            raise ServiceError("Tem de ficar pelo menos um administrador activo.")
    conn.execute(update(db.users).where(db.users.c.id == user_id).values(active=active))
    if not active:      # termina as sessões abertas
        conn.execute(db.sessions.delete().where(db.sessions.c.user_id == user_id))
    audit(conn, company_id, actor_id, "USER_ACTIVE" if active else "USER_INACTIVE", "user", user_id)


def set_password(conn, company_id, actor_id, user_id, new_password, current_password=None):
    """O administrador redefine a de qualquer utilizador da empresa; cada um altera a sua indicando a actual."""
    u = _user_of(conn, company_id, user_id)
    actor = _user_of(conn, company_id, actor_id)
    if actor["id"] == u["id"]:
        if not current_password or not check_password(current_password, u["password_hash"]):
            raise ServiceError("A palavra-passe actual está incorrecta.")
    elif actor["role"] != "admin":
        raise ServiceError("Sem permissão.")
    if len(new_password) < 8:
        raise ServiceError("A palavra-passe deve ter pelo menos 8 caracteres.")
    conn.execute(update(db.users).where(db.users.c.id == user_id).values(password_hash=hash_password(new_password)))
    conn.execute(db.sessions.delete().where(and_(db.sessions.c.user_id == user_id)))   # obriga a novo login
    audit(conn, company_id, actor_id, "PASSWORD_CHANGED", "user", user_id)


# ---------------- consulta ----------------

def get_document(conn, company_id, doc_id):
    d = conn.execute(select(db.documents).where(and_(db.documents.c.id == doc_id,
                                                     db.documents.c.company_id == company_id))).mappings().first()
    if not d:
        return None
    lines = conn.execute(select(db.document_lines).where(db.document_lines.c.document_id == doc_id)
                         .order_by(db.document_lines.c.line_number)).mappings().all()
    return dict(d), [dict(l) for l in lines]


def reference_no(conn, doc: dict) -> str:
    if not doc.get("reference_document_id"):
        return ""
    return conn.execute(select(db.documents.c.document_no).where(db.documents.c.id == doc["reference_document_id"])).scalar() or ""


def list_documents(conn, company_id, limit=200):
    rows = conn.execute(select(db.documents).where(db.documents.c.company_id == company_id)
                        .order_by(db.documents.c.id.desc()).limit(limit)).mappings().all()
    return [dict(r) for r in rows]


def search_documents(conn, company_id, q=None, doc_type=None, status=None, start=None, end=None,
                     customer_id=None, limit=25, offset=0, created_by=None):
    """Pesquisa com filtros e paginação. status: PENDING, VALID, INVALID, PENALTY, NOT_APPLICABLE ou ANNULLED."""
    c = db.documents.c
    conds = [c.company_id == company_id]
    if q:
        like = f"%{q.strip()}%"
        conds.append(or_(c.document_no.ilike(like), c.customer_name.ilike(like), c.customer_tax_id.ilike(like)))
    if doc_type:
        conds.append(c.document_type == doc_type)
    if status == "ANNULLED":
        conds.append(c.annulled_at.is_not(None))
    elif status:
        conds.append(and_(c.agt_validation_status == status, c.annulled_at.is_(None)))
    if start:
        conds.append(c.document_date >= start)
    if end:
        conds.append(c.document_date <= end)
    if customer_id:
        conds.append(c.customer_id == customer_id)
    if created_by:
        conds.append(c.created_by == created_by)
    total = conn.execute(select(func.count()).select_from(db.documents).where(and_(*conds))).scalar()
    rows = conn.execute(select(db.documents).where(and_(*conds)).order_by(c.id.desc())
                        .limit(max(1, min(limit, 200))).offset(max(0, offset))).mappings().all()
    return total, [dict(r) for r in rows]


def customer_summary(conn, company_id, customer_id):
    cust = conn.execute(select(db.customers).where(and_(db.customers.c.id == customer_id,
                                                        db.customers.c.company_id == company_id))).mappings().first()
    if not cust:
        raise ServiceError("Cliente não encontrado.")
    c = db.documents.c
    docs = conn.execute(select(db.documents).where(and_(c.company_id == company_id, c.customer_id == customer_id))
                        .order_by(c.id.desc())).mappings().all()
    sales = credits = balance = D(0)
    n = 0
    for d in docs:
        if d["annulled_at"]:
            continue
        g = D(str(d["gross_total"]))
        if d["document_type"] in ("FT", "FR", "FA", "FG", "ND"):
            sales += g; n += 1
        elif d["document_type"] == "NC":
            credits += g
        if d["document_type"] in RECEIVABLE:
            balance += balance_of(conn, dict(d))
    return dict(customer=dict(cust), documents=n, sales=sales, credit_notes=credits, net_sales=sales - credits, balance=balance,
                last_documents=[dict(id=d["id"], document_no=d["document_no"], document_date=d["document_date"],
                                     document_type=d["document_type"], gross_total=D(str(d["gross_total"])),
                                     annulled=bool(d["annulled_at"])) for d in docs[:10]])


# ---------------- rascunhos ----------------

def save_draft(conn, company_id, user_id, title, payload, draft_id=None):
    if not title or not title.strip():
        raise ServiceError("Dê um nome ao rascunho.")
    data = json.dumps(payload, ensure_ascii=False)
    if len(data) > 100_000:
        raise ServiceError("Rascunho demasiado grande.")
    vals = dict(title=title.strip()[:100], payload=data, updated_at=iso(now_tz()))
    if draft_id:
        r = conn.execute(update(db.drafts).where(and_(db.drafts.c.id == draft_id, db.drafts.c.company_id == company_id,
                                                      db.drafts.c.user_id == user_id)).values(**vals))
        if not r.rowcount:
            raise ServiceError("Rascunho não encontrado.")
        return draft_id
    return conn.execute(insert(db.drafts).values(company_id=company_id, user_id=user_id, **vals)).inserted_primary_key[0]


def list_drafts(conn, company_id, user_id):
    return [dict(id=r["id"], title=r["title"], updated_at=r["updated_at"]) for r in conn.execute(
        select(db.drafts).where(and_(db.drafts.c.company_id == company_id, db.drafts.c.user_id == user_id))
        .order_by(db.drafts.c.id.desc())).mappings()]


def get_draft(conn, company_id, user_id, draft_id):
    r = conn.execute(select(db.drafts).where(and_(db.drafts.c.id == draft_id, db.drafts.c.company_id == company_id,
                                                  db.drafts.c.user_id == user_id))).mappings().first()
    if not r:
        raise ServiceError("Rascunho não encontrado.")
    return dict(id=r["id"], title=r["title"], payload=json.loads(r["payload"]))


def delete_draft(conn, company_id, user_id, draft_id):
    conn.execute(db.drafts.delete().where(and_(db.drafts.c.id == draft_id, db.drafts.c.company_id == company_id,
                                               db.drafts.c.user_id == user_id)))


def credited_totals(conn, doc_id) -> D:
    """Soma das notas de crédito já emitidas sobre um documento (valor bruto)."""
    q = select(func.coalesce(func.sum(db.documents.c.gross_total), 0)).where(and_(
        db.documents.c.reference_document_id == doc_id, db.documents.c.document_type == "NC"))
    return D(str(conn.execute(q).scalar() or 0))


def register_print(conn, user_id, doc) -> int:
    """Regista uma impressão e devolve quantas já existiam (0 = esta é o original)."""
    before = conn.execute(select(func.count()).select_from(db.document_prints).where(
        db.document_prints.c.document_id == doc["id"])).scalar()
    conn.execute(insert(db.document_prints).values(document_id=doc["id"], user_id=user_id, printed_at=iso(now_tz())))
    audit(conn, doc["company_id"], user_id, "PRINT", "document", doc["id"])
    return before
