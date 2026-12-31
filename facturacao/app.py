"""API web e interface. Arrancar com:  uvicorn facturacao.app:create_app --factory"""
import json
import os
from datetime import date, datetime
from decimal import Decimal as D
from pathlib import Path
from typing import List, Optional

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, Response
from pydantic import BaseModel
from sqlalchemy import func, select

import base64
import re

from . import banks, subscriptions, statement, agt_client, autosend, backup, cash, extract, importer, mailer, purchases, reports, db, pdf, saft, service, stock
from .agt import batches
from .render import render_document
from .service import Config, ProducerKeys, ServiceError

STATIC = Path(__file__).parent / "static"


class SetupIn(BaseModel):
    nif: str
    name: str
    address: str
    city: str
    admin_username: str
    admin_password: str
    admin_name: str = "Administrador"
    vat_regime: str = "GERAL"


class LoginIn(BaseModel):
    username: str
    password: str


class UserIn(BaseModel):
    username: str
    full_name: str
    password: str
    role: str = "operator"


class CustomerIn(BaseModel):
    name: str
    tax_id: str = "999999999"
    address: Optional[str] = None
    email: Optional[str] = None
    city: Optional[str] = None
    postal_code: Optional[str] = None
    phone: Optional[str] = None
    province: Optional[str] = None
    municipality: Optional[str] = None
    neighborhood: Optional[str] = None


class CustomerEditIn(BaseModel):
    name: Optional[str] = None
    tax_id: Optional[str] = None
    address: Optional[str] = None
    email: Optional[str] = None
    city: Optional[str] = None
    postal_code: Optional[str] = None
    phone: Optional[str] = None
    province: Optional[str] = None
    municipality: Optional[str] = None
    neighborhood: Optional[str] = None


class CompanyEditIn(BaseModel):
    vat_regime: Optional[str] = None
    logo: Optional[str] = None
    brand_color: Optional[str] = None
    allow_negative_stock: Optional[bool] = None
    name: Optional[str] = None
    address: Optional[str] = None
    city: Optional[str] = None
    postal_code: Optional[str] = None
    province: Optional[str] = None
    municipality: Optional[str] = None
    neighborhood: Optional[str] = None
    footer_note: Optional[str] = None
    phone: Optional[str] = None
    email: Optional[str] = None


class ProductIn(BaseModel):
    code: str
    description: str
    price: D
    kind: str = "P"
    unit: str = "UN"
    tax_type: str = "IVA"
    tax_percentage: D = D("14")
    tax_region: str = "AO"
    tax_exemption_code: Optional[str] = None
    track_stock: bool = False
    stock_min: D = D("0")
    barcode: Optional[str] = None
    category: Optional[str] = None
    brand: Optional[str] = None


class ProductEditIn(BaseModel):
    description: Optional[str] = None
    price: Optional[D] = None
    unit: Optional[str] = None
    barcode: Optional[str] = None
    track_stock: Optional[bool] = None
    stock_min: Optional[D] = None
    active: Optional[bool] = None
    category: Optional[str] = None
    brand: Optional[str] = None


class SubItemIn(BaseModel):
    product_id: int
    quantity: D
    unit_price: Optional[D] = None
    discount: Optional[D] = None


class SubscriptionIn(BaseModel):
    customer_id: int
    title: str
    items: List[SubItemIn]
    every_months: int = 1
    day_of_month: int = 1
    start_date: Optional[str] = None
    end_date: Optional[str] = None
    payment_days: Optional[int] = None
    withholding_rate: D = D("0")
    notes: Optional[str] = None


class SubscriptionRunIn(BaseModel):
    ids: Optional[List[int]] = None


class BankIn(BaseModel):
    bank: str
    account_no: Optional[str] = None
    iban: Optional[str] = None


class SupplierIn(BaseModel):
    name: str
    tax_id: Optional[str] = None
    address: Optional[str] = None
    phone: Optional[str] = None
    email: Optional[str] = None


class SupplierEditIn(BaseModel):
    name: Optional[str] = None
    tax_id: Optional[str] = None
    address: Optional[str] = None
    phone: Optional[str] = None
    email: Optional[str] = None
    active: Optional[bool] = None


class PurchaseLineIn(BaseModel):
    product_id: int
    quantity: D
    unit_cost: D


class PurchaseIn(BaseModel):
    supplier_id: int
    items: List[PurchaseLineIn]
    supplier_ref: Optional[str] = None
    purchase_date: Optional[str] = None
    note: Optional[str] = None


class StockMoveIn(BaseModel):
    kind: str
    quantity: D
    note: Optional[str] = None


class CashOpenIn(BaseModel):
    opening_float: D = D("0")


class CashCloseIn(BaseModel):
    counted_cash: D
    note: Optional[str] = None


class DraftIn(BaseModel):
    title: str
    payload: dict
    id: Optional[int] = None


class SeriesIn(BaseModel):
    document_type: str
    series_code: str
    series_year: int


class ItemIn(BaseModel):
    product_id: Optional[int] = None
    line_id: Optional[int] = None
    quantity: D
    unit_price: Optional[D] = None
    discount: Optional[D] = None


class DocumentIn(BaseModel):
    document_type: str
    customer_id: Optional[int] = None
    items: List[ItemIn]
    withholding_rate: D = D("0")
    reference_document_id: Optional[int] = None
    reason: Optional[str] = None
    nc_kind: Optional[str] = None
    period_start: Optional[str] = None
    period_end: Optional[str] = None
    support_docs: Optional[str] = None
    payment_method: Optional[str] = None
    transport: Optional[dict] = None
    return_stock: bool = False
    refund_method: Optional[str] = None
    notes: Optional[str] = None
    payment_days: Optional[int] = None


class ImportIn(BaseModel):
    filename: str
    content_b64: str


class EmailIn(BaseModel):
    to: str
    message: Optional[str] = None


class ConvertIn(BaseModel):
    target_type: str = "FT"
    payment_method: Optional[str] = None


class ReceiptIn(BaseModel):
    document_id: int
    amount: D
    method: str = "NU"


class AnnulIn(BaseModel):
    reason: str
    not_sent_to_buyer: bool = False


class PasswordIn(BaseModel):
    new_password: str
    current_password: Optional[str] = None


class ActiveIn(BaseModel):
    active: bool


class CompanyIn(BaseModel):
    nif: str
    name: str
    address: str
    city: str
    admin_username: str
    admin_password: str
    admin_name: str = "Administrador"
    vat_regime: str = "GERAL"


class ContingencyIn(BaseModel):
    active: bool


def create_app(database_url: Optional[str] = None, config: Optional[Config] = None) -> FastAPI:
    cfg = config or Config()
    engine = db.make_engine(database_url or os.environ.get("DATABASE_URL", "sqlite:///facturacao.db"))
    db.create_all(engine)
    keys = ProducerKeys(cfg.keys_dir, cfg.key_passphrase)
    if cfg.key_passphrase:
        with engine.begin() as c:
            service.encrypt_company_keys(c, cfg.key_passphrase)
    app = FastAPI(title="VGT - Facturação", version=cfg.product_version)
    app.state.engine = engine
    app.state.data_dir = None            # o lançador indica a pasta de dados (só aí há gestão de cópias no programa)
    app.state.backup_extra_dir = None
    app.state.mailer = mailer.SmtpMailer()   # os testes põem um simulador
    app.state.agt_transport = None      # None = usar HttpTransport (AGT_BASE_URL); os testes põem um simulador

    sender = autosend.AutoSender(engine, cfg, keys, lambda: app.state.agt_transport or agt_client.HttpTransport(),
                                 cfg.auto_submit_seconds or 60)
    app.state.autosender = sender
    if cfg.auto_submit_seconds > 0:
        sender.start()

    def transport():
        try:
            return app.state.agt_transport or agt_client.HttpTransport()
        except agt_client.AgtError as e:
            raise HTTPException(400, str(e))

    def conn_dep():
        with engine.begin() as conn:      # uma transacção por pedido: ou tudo, ou nada
            yield conn

    CAIXA_GET = ("/api/me", "/api/customers", "/api/products", "/api/series", "/api/documents", "/api/cash",
                 "/api/company", "/api/stock", "/api/email/status")

    def role_allows(role, method, path):
        """Administrador e operador: tudo o que os endpoints permitirem. Contabilista: só consulta.
        Caixa: vender (só factura/recibo), criar clientes e gerir a própria caixa."""
        if method == "POST" and (path == "/api/logout" or re.fullmatch(r"/api/users/\d+/password", path)):
            return True          # todos podem sair e mudar a SUA palavra-passe (o serviço exige a actual; só o admin muda a de outros)
        if role == "contabilista":
            return method in ("GET", "HEAD")
        if role == "caixa":
            if method in ("GET", "HEAD"):
                if path.startswith("/api/customers/"):
                    return False     # fichas, resumos e contas correntes dos clientes não são para a caixa
                return path.startswith(CAIXA_GET)
            return path in ("/api/documents", "/api/customers") or path.startswith("/api/cash/")
        return True

    def own_doc(conn, user, doc_id):
        """Documento da empresa; o perfil Caixa só vê os que ele próprio emitiu."""
        found = service.get_document(conn, user["company_id"], doc_id)
        if found and user["role"] == "caixa" and found[0]["created_by"] != user["id"]:
            return None
        return found

    def doc_extra(conn, d):
        """Dados que o modelo A4 mostra e que não estão no documento: ficha do cliente e operador."""
        extra = {}
        if d.get("customer_id"):
            c = conn.execute(select(db.customers).where(db.customers.c.id == d["customer_id"])).mappings().first()
            if c:
                extra["customer"] = dict(id=c["id"], phone=c["phone"], province=c["province"], neighborhood=c["neighborhood"])
        u = conn.execute(select(db.users.c.full_name).where(db.users.c.id == d["created_by"])).scalar()
        extra["operator"] = (u or "").upper()
        extra["banks"] = banks.list_banks(conn, d["company_id"], only_active=True)
        return extra

    def user_dep(request: Request, authorization: str = Header(default=""), conn=Depends(conn_dep, scope="function")):
        token = authorization.removeprefix("Bearer ").strip()
        user = service.user_for_token(conn, token) if token else None
        if not user:
            raise HTTPException(401, "Sessão inválida ou expirada.")
        if not role_allows(user["role"], request.method, request.url.path):
            raise HTTPException(403, "O seu perfil não permite esta operação.")
        return user

    def admin_dep(user=Depends(user_dep)):
        if user["role"] != "admin":
            raise HTTPException(403, "Só o administrador pode fazer isto.")
        return user

    def guard(fn):
        try:
            return fn()
        except ServiceError as e:
            raise HTTPException(400, str(e))

    @app.get("/")
    def home():
        return FileResponse(STATIC / "index.html")

    from fastapi.staticfiles import StaticFiles
    app.mount("/assets", StaticFiles(directory=STATIC / "assets"), name="assets")

    @app.get("/api/status")
    def status(conn=Depends(conn_dep, scope="function")):
        n = conn.execute(select(func.count()).select_from(db.companies)).scalar()
        return {"installed": n > 0, "validated": bool(cfg.validation_number), "version": cfg.product_version, "build": "17"}

    @app.post("/api/setup")
    def setup(body: SetupIn, conn=Depends(conn_dep, scope="function")):
        guard(lambda: service.setup_company(conn, body.nif, body.name, body.address, body.city,
                                            body.admin_username, body.admin_password, body.admin_name,
                                            passphrase=cfg.key_passphrase, vat_regime=body.vat_regime))
        return {"ok": True}

    @app.post("/api/login")
    def login(body: LoginIn, conn=Depends(conn_dep, scope="function")):
        try:
            return {"token": service.login(conn, body.username, body.password)}
        except service.LoginBlocked as e:
            raise HTTPException(429, str(e))
        except service.ServiceError as e:
            with engine.begin() as c2:          # transacção própria: a do pedido é desfeita, e o registo tem de ficar
                service.record_failed_login(c2, body.username)
            raise HTTPException(400, str(e))

    @app.post("/api/logout")
    def logout(authorization: str = Header(default=""), conn=Depends(conn_dep, scope="function")):
        token = authorization.removeprefix("Bearer ").strip()
        if token:
            service.logout(conn, token)
        return {"ok": True}

    @app.get("/api/me")
    def me(user=Depends(user_dep), conn=Depends(conn_dep, scope="function")):
        c = conn.execute(select(db.companies).where(db.companies.c.id == user["company_id"])).mappings().one()
        return {"id": user["id"], "username": user["username"], "role": user["role"], "company": c["name"], "nif": c["tax_registration_number"],
                "vat_regime": c["vat_regime"] or "GERAL", "compliance": service.compliance(conn, user["company_id"], cfg)}

    @app.post("/api/users")
    def new_user(body: UserIn, user=Depends(admin_dep), conn=Depends(conn_dep, scope="function")):
        return {"id": guard(lambda: service.create_user(conn, user["company_id"], user["id"], body.username,
                                                        body.full_name, body.password, body.role))}

    @app.get("/api/users")
    def users(user=Depends(admin_dep), conn=Depends(conn_dep, scope="function")):
        return service.list_users(conn, user["company_id"])

    @app.post("/api/users/{uid}/active")
    def user_active(uid: int, body: ActiveIn, user=Depends(admin_dep), conn=Depends(conn_dep, scope="function")):
        guard(lambda: service.set_user_active(conn, user["company_id"], user["id"], uid, body.active))
        return {"ok": True}

    @app.post("/api/users/{uid}/password")
    def user_password(uid: int, body: PasswordIn, user=Depends(user_dep), conn=Depends(conn_dep, scope="function")):
        guard(lambda: service.set_password(conn, user["company_id"], user["id"], uid, body.new_password, body.current_password))
        return {"ok": True}

    def is_platform_admin(conn, user):
        return user["role"] == "admin" and user["company_id"] == conn.execute(select(func.min(db.companies.c.id))).scalar()

    @app.get("/api/companies")
    def companies(user=Depends(admin_dep), conn=Depends(conn_dep, scope="function")):
        if not is_platform_admin(conn, user):
            raise HTTPException(403, "Só o administrador principal vê as empresas.")
        return [dict(id=r.id, nif=r.tax_registration_number, name=r.name) for r in conn.execute(
            select(db.companies.c.id, db.companies.c.tax_registration_number, db.companies.c.name).order_by(db.companies.c.id))]

    @app.post("/api/companies")
    def new_company(body: CompanyIn, user=Depends(admin_dep), conn=Depends(conn_dep, scope="function")):
        cid, _ = guard(lambda: service.create_company(conn, user, body.nif, body.name, body.address, body.city,
                                                      body.admin_username, body.admin_password, body.admin_name,
                                                      passphrase=cfg.key_passphrase, vat_regime=body.vat_regime))
        return {"id": cid}

    @app.post("/api/documents/{doc_id}/annul")
    def annul(doc_id: int, body: AnnulIn, user=Depends(admin_dep), conn=Depends(conn_dep, scope="function")):
        guard(lambda: service.annul_document(conn, user["company_id"], user["id"], doc_id, body.reason, body.not_sent_to_buyer))
        return {"ok": True}

    def rows(conn, table, company_id, order):
        return [dict(r) for r in conn.execute(select(table).where(table.c.company_id == company_id).order_by(order)).mappings().all()]

    @app.get("/api/customers")
    def customers(user=Depends(user_dep), conn=Depends(conn_dep, scope="function")):
        return rows(conn, db.customers, user["company_id"], db.customers.c.name)

    @app.post("/api/customers")
    def new_customer(body: CustomerIn, user=Depends(user_dep), conn=Depends(conn_dep, scope="function")):
        return {"id": guard(lambda: service.create_customer(conn, user["company_id"], user["id"], body.name,
                                                            body.tax_id, body.address, "AO", body.email,
                                                            body.city, body.postal_code, body.phone, body.province,
                                                            body.municipality, body.neighborhood))}

    @app.put("/api/customers/{cid}")
    def edit_customer(cid: int, body: CustomerEditIn, user=Depends(user_dep), conn=Depends(conn_dep, scope="function")):
        guard(lambda: service.update_customer(conn, user["company_id"], user["id"], cid, **body.model_dump(exclude_unset=True)))
        return {"ok": True}

    @app.get("/api/company")
    def get_company(user=Depends(user_dep), conn=Depends(conn_dep, scope="function")):
        c = dict(conn.execute(select(db.companies).where(db.companies.c.id == user["company_id"])).mappings().one())
        return c

    @app.put("/api/company")
    def edit_company(body: CompanyEditIn, user=Depends(admin_dep), conn=Depends(conn_dep, scope="function")):
        guard(lambda: service.update_company(conn, user["company_id"], user["id"], **body.model_dump(exclude_unset=True)))
        return {"ok": True}

    @app.get("/api/products")
    def products(user=Depends(user_dep), conn=Depends(conn_dep, scope="function")):
        out = rows(conn, db.products, user["company_id"], db.products.c.description)
        levels = {x["product_id"]: x["on_hand"] for x in stock.levels(conn, user["company_id"])}
        for p in out:
            p["on_hand"] = levels.get(p["id"]) if p.get("track_stock") else None
            if user["role"] == "caixa":
                p.pop("cost_price", None)
        return out

    @app.post("/api/products")
    def new_product(body: ProductIn, user=Depends(user_dep), conn=Depends(conn_dep, scope="function")):
        return {"id": guard(lambda: service.create_product(
            conn, user["company_id"], user["id"], body.code, body.description, body.price, body.kind, body.unit, body.tax_type,
            body.tax_percentage, body.tax_region, None, body.tax_exemption_code,
            body.track_stock, body.stock_min, body.barcode, body.category, body.brand))}

    @app.put("/api/products/{pid}")
    def edit_product(pid: int, body: ProductEditIn, user=Depends(user_dep), conn=Depends(conn_dep, scope="function")):
        guard(lambda: service.update_product(conn, user["company_id"], user["id"], pid, **body.model_dump(exclude_unset=True)))
        return {"ok": True}

    # ---- stock ----
    def stock_guard(fn):
        try:
            return fn()
        except stock.StockError as e:
            raise HTTPException(400, str(e))

    @app.get("/api/stock")
    def stock_levels(user=Depends(user_dep), conn=Depends(conn_dep, scope="function")):
        return stock.levels(conn, user["company_id"])

    @app.post("/api/stock/{pid}/move")
    def stock_move(pid: int, body: StockMoveIn, user=Depends(user_dep), conn=Depends(conn_dep, scope="function")):
        if body.kind not in ("IN", "OUT", "ADJ"):
            raise HTTPException(400, "Movimento inválido (entrada, saída ou ajuste).")
        return {"on_hand": stock_guard(lambda: stock.move(conn, user["company_id"], user["id"], pid, body.quantity, body.kind, body.note))}

    @app.get("/api/stock/{pid}/movements")
    def stock_movements(pid: int, user=Depends(user_dep), conn=Depends(conn_dep, scope="function")):
        return stock.movements(conn, user["company_id"], pid)

    # ---- fornecedores e compras (o perfil Caixa não tem acesso: ver role_allows) ----
    def purchase_guard(fn):
        try:
            return fn()
        except purchases.PurchaseError as e:
            raise HTTPException(400, str(e))

    def bank_guard(fn):
        try:
            return fn()
        except banks.BankError as e:
            raise HTTPException(400, str(e))

    def sub_guard(fn):
        try:
            return fn()
        except subscriptions.SubscriptionError as e:
            raise HTTPException(400, str(e))

    @app.get("/api/subscriptions")
    def subs_list(user=Depends(user_dep), conn=Depends(conn_dep, scope="function")):
        return subscriptions.list_all(conn, user["company_id"])

    @app.post("/api/subscriptions")
    def subs_new(body: SubscriptionIn, user=Depends(user_dep), conn=Depends(conn_dep, scope="function")):
        data = body.model_dump()
        return {"id": sub_guard(lambda: subscriptions.create(conn, user["company_id"], user["id"], **data))}

    @app.post("/api/subscriptions/{sid}/active")
    def subs_active(sid: int, active: bool, user=Depends(user_dep), conn=Depends(conn_dep, scope="function")):
        sub_guard(lambda: subscriptions.set_active(conn, user["company_id"], user["id"], sid, active))
        return {"ok": True}

    @app.post("/api/subscriptions/run")
    def subs_run(body: SubscriptionRunIn, user=Depends(user_dep), conn=Depends(conn_dep, scope="function")):
        return {"results": subscriptions.run(conn, cfg, keys, user["company_id"], user["id"], body.ids)}

    @app.get("/api/banks")
    def banks_list(user=Depends(user_dep), conn=Depends(conn_dep, scope="function")):
        return banks.list_banks(conn, user["company_id"])

    @app.post("/api/banks")
    def bank_new(body: BankIn, user=Depends(admin_dep), conn=Depends(conn_dep, scope="function")):
        return {"id": bank_guard(lambda: banks.create_bank(conn, user["company_id"], user["id"], **body.model_dump()))}

    @app.post("/api/banks/{bid}/active")
    def bank_active(bid: int, active: bool, user=Depends(admin_dep), conn=Depends(conn_dep, scope="function")):
        bank_guard(lambda: banks.set_active(conn, user["company_id"], user["id"], bid, active))
        return {"ok": True}

    @app.get("/api/suppliers")
    def suppliers_list(user=Depends(user_dep), conn=Depends(conn_dep, scope="function")):
        return purchases.list_suppliers(conn, user["company_id"])

    @app.post("/api/suppliers")
    def supplier_new(body: SupplierIn, user=Depends(user_dep), conn=Depends(conn_dep, scope="function")):
        return {"id": purchase_guard(lambda: purchases.create_supplier(conn, user["company_id"], user["id"], **body.model_dump()))}

    @app.put("/api/suppliers/{sid}")
    def supplier_edit(sid: int, body: SupplierEditIn, user=Depends(user_dep), conn=Depends(conn_dep, scope="function")):
        purchase_guard(lambda: purchases.update_supplier(conn, user["company_id"], user["id"], sid, **body.model_dump(exclude_unset=True)))
        return {"ok": True}

    @app.get("/api/purchases")
    def purchases_list(user=Depends(user_dep), conn=Depends(conn_dep, scope="function")):
        return purchases.list_purchases(conn, user["company_id"])

    @app.post("/api/purchases")
    def purchase_new(body: PurchaseIn, user=Depends(user_dep), conn=Depends(conn_dep, scope="function")):
        return {"id": purchase_guard(lambda: purchases.create_purchase(
            conn, user["company_id"], user["id"], body.supplier_id, [i.model_dump() for i in body.items],
            body.supplier_ref, body.purchase_date, body.note))}

    @app.get("/api/purchases/{pid}")
    def purchase_get(pid: int, user=Depends(user_dep), conn=Depends(conn_dep, scope="function")):
        found = purchases.get_purchase(conn, user["company_id"], pid)
        if not found:
            raise HTTPException(404, "Compra não encontrada.")
        return {"purchase": found[0], "lines": found[1]}

    # ---- caixa ----
    @app.get("/api/cash/current")
    def cash_current(user=Depends(user_dep), conn=Depends(conn_dep, scope="function")):
        s = cash.current(conn, user["company_id"], user["id"])
        return {"session": s, "summary": cash.summary(conn, s) if s else None}

    @app.post("/api/cash/open")
    def cash_open(body: CashOpenIn, user=Depends(user_dep), conn=Depends(conn_dep, scope="function")):
        try:
            return {"id": cash.open_session(conn, user["company_id"], user["id"], body.opening_float)}
        except cash.CashError as e:
            raise HTTPException(400, str(e))

    @app.post("/api/cash/close")
    def cash_close(body: CashCloseIn, user=Depends(user_dep), conn=Depends(conn_dep, scope="function")):
        try:
            return cash.close_session(conn, user["company_id"], user["id"], body.counted_cash, body.note)
        except cash.CashError as e:
            raise HTTPException(400, str(e))

    # ---- rascunhos ----
    @app.get("/api/drafts")
    def drafts(user=Depends(user_dep), conn=Depends(conn_dep, scope="function")):
        return service.list_drafts(conn, user["company_id"], user["id"])

    @app.post("/api/drafts")
    def save_draft(body: DraftIn, user=Depends(user_dep), conn=Depends(conn_dep, scope="function")):
        return {"id": guard(lambda: service.save_draft(conn, user["company_id"], user["id"], body.title, body.payload, body.id))}

    @app.get("/api/drafts/{did}")
    def get_draft(did: int, user=Depends(user_dep), conn=Depends(conn_dep, scope="function")):
        return guard(lambda: service.get_draft(conn, user["company_id"], user["id"], did))

    @app.delete("/api/drafts/{did}")
    def delete_draft(did: int, user=Depends(user_dep), conn=Depends(conn_dep, scope="function")):
        service.delete_draft(conn, user["company_id"], user["id"], did)
        return {"ok": True}

    @app.get("/api/home")
    def home_summary(user=Depends(user_dep), conn=Depends(conn_dep, scope="function")):
        return reports.home_summary(conn, user["company_id"])

    def _stmt(cid, start, end, user, conn):
        if user["role"] == "caixa":
            raise HTTPException(403, "Sem permissão.")
        today = service.now_tz().date()
        start = start or today.replace(month=1, day=1).isoformat()
        end = end or today.isoformat()
        try:
            date.fromisoformat(start), date.fromisoformat(end)
        except ValueError:
            raise HTTPException(400, "Datas inválidas (AAAA-MM-DD).")
        try:
            return statement.customer_statement(conn, user["company_id"], cid, start, end)
        except statement.StatementError as e:
            raise HTTPException(404, str(e))

    @app.get("/api/customers/{cid}/statement")
    def customer_statement_json(cid: int, start: str = "", end: str = "", user=Depends(user_dep), conn=Depends(conn_dep, scope="function")):
        return _stmt(cid, start, end, user, conn)

    @app.get("/api/customers/{cid}/statement/pdf")
    def customer_statement_pdf(cid: int, start: str = "", end: str = "", user=Depends(user_dep), conn=Depends(conn_dep, scope="function")):
        st = _stmt(cid, start, end, user, conn)
        company = dict(conn.execute(select(db.companies).where(db.companies.c.id == user["company_id"])).mappings().one())
        data = statement.statement_pdf(company, st, cfg.validation_number, service.now_tz().strftime("%d-%m-%Y %H:%M:%S"))
        return Response(data, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="conta-corrente-{cid}.pdf"'})

    @app.get("/api/customers/{cid}/summary")
    def customer_summary(cid: int, user=Depends(user_dep), conn=Depends(conn_dep, scope="function")):
        return guard(lambda: service.customer_summary(conn, user["company_id"], cid))

    @app.get("/api/series")
    def series(user=Depends(user_dep), conn=Depends(conn_dep, scope="function")):
        return rows(conn, db.document_series, user["company_id"], db.document_series.c.id)

    @app.post("/api/series")
    def new_series(body: SeriesIn, user=Depends(admin_dep), conn=Depends(conn_dep, scope="function")):
        return {"id": guard(lambda: service.create_series(conn, user["company_id"], user["id"], body.document_type,
                                                          body.series_code, body.series_year))}

    @app.get("/api/documents")
    def documents(user=Depends(user_dep), conn=Depends(conn_dep, scope="function")):
        out = []
        for d in service.list_documents(conn, user["company_id"]):
            if user["role"] == "caixa" and d["created_by"] != user["id"]:
                continue           # a caixa só vê os documentos que ela própria emitiu
            d.pop("payload_json"), d.pop("jws_document_signature"), d.pop("hash"), d.pop("previous_hash")
            d["balance"] = service.balance_of(conn, d)
            out.append(d)
        return out

    @app.post("/api/documents")
    def issue(body: DocumentIn, user=Depends(user_dep), conn=Depends(conn_dep, scope="function")):
        items = [i.model_dump(exclude_none=True) for i in body.items]
        if not items or any(("product_id" not in i and "line_id" not in i) for i in items):
            raise HTTPException(400, "Cada linha do documento tem de indicar um produto ou serviço.")
        if user["role"] == "caixa" and body.document_type != "FR":
            raise HTTPException(403, "O perfil Caixa só emite facturas/recibo.")
        stock_warnings = guard(lambda: service.stock_precheck(conn, user["company_id"], body.document_type, items))
        doc_id = guard(lambda: service.issue_document(
            conn, cfg, keys, user["company_id"], user["id"], body.document_type, items, body.customer_id,
            body.withholding_rate, body.reference_document_id, body.reason, nc_kind=body.nc_kind,
            period_start=body.period_start, period_end=body.period_end, support_docs=body.support_docs,
            payment_method=body.payment_method, transport=body.transport, return_stock=body.return_stock,
            refund_method=body.refund_method, notes=body.notes, payment_days=body.payment_days))
        warn = service.global_invoice_warning(body.period_end, service.now_tz().date()) if body.document_type == "FG" else None
        return {"id": doc_id, "warning": warn, "stock_warnings": stock_warnings}

    @app.get("/api/documents/search")
    def documents_search(q: Optional[str] = None, type: Optional[str] = None, status: Optional[str] = None,
                         start: Optional[str] = None, end: Optional[str] = None, customer_id: Optional[int] = None,
                         limit: int = 25, offset: int = 0, user=Depends(user_dep), conn=Depends(conn_dep, scope="function")):
        for v in (start, end):
            if v:
                try:
                    date.fromisoformat(v)
                except ValueError:
                    raise HTTPException(400, "Data inválida (use AAAA-MM-DD).")
        total, items = service.search_documents(conn, user["company_id"], q, type, status, start, end, customer_id, limit, offset,
                                                created_by=user["id"] if user["role"] == "caixa" else None)
        for d in items:
            for k in ("payload_json", "jws_document_signature", "hash", "previous_hash"):
                d.pop(k, None)
            d["balance"] = service.balance_of(conn, d)
        return {"total": total, "items": items}

    @app.get("/api/documents/{doc_id}")
    def document(doc_id: int, user=Depends(user_dep), conn=Depends(conn_dep, scope="function")):
        found = own_doc(conn, user, doc_id)
        if not found:
            raise HTTPException(404, "Documento não encontrado.")
        d, lines = found
        d["payload"] = json.loads(d.pop("payload_json"))
        d["credited_gross"] = service.credited_totals(conn, doc_id)
        d["balance"] = service.balance_of(conn, d)
        d["reference_no"] = service.reference_no(conn, d)
        for l in lines:   # quanto ainda se pode creditar
            l["credited"] = service._credited(conn, l["id"])
        return {"document": d, "lines": lines}

    @app.get("/api/documents/{doc_id}/print", response_class=HTMLResponse)
    def print_view(doc_id: int, format: str = "a4", user=Depends(user_dep), conn=Depends(conn_dep, scope="function")):
        found = own_doc(conn, user, doc_id)
        if not found:
            raise HTTPException(404, "Documento não encontrado.")
        d, lines = found
        company = dict(conn.execute(select(db.companies).where(db.companies.c.id == user["company_id"])).mappings().one())
        before = service.register_print(conn, user["id"], d)
        return render_document(company, d, lines, cfg.validation_number, before, service.reference_no(conn, d),
                               thermal=(format == "thermal"), extra=doc_extra(conn, d))

    @app.get("/api/documents/{doc_id}/pdf")
    def pdf_view(doc_id: int, user=Depends(user_dep), conn=Depends(conn_dep, scope="function")):
        found = own_doc(conn, user, doc_id)
        if not found:
            raise HTTPException(404, "Documento não encontrado.")
        d, lines = found
        company = dict(conn.execute(select(db.companies).where(db.companies.c.id == user["company_id"])).mappings().one())
        before = service.register_print(conn, user["id"], d)
        data = pdf.render_pdf(company, d, lines, cfg.validation_number, before, service.reference_no(conn, d), extra=doc_extra(conn, d))
        name = d["document_no"].replace("/", "-").replace(" ", "_")
        return Response(data, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="{name}.pdf"'})

    class BatchIn(BaseModel):
        ids: list[int]

    @app.post("/api/documents/batch/pdf")
    def batch_pdf(body: BatchIn, user=Depends(user_dep), conn=Depends(conn_dep, scope="function")):
        """Vários documentos num só ficheiro ZIP, um PDF por documento."""
        import io
        import zipfile
        ids = list(dict.fromkeys(body.ids))
        if not ids:
            raise HTTPException(400, "Não seleccionou nenhum documento. Marque as caixas das linhas que quer e tente de novo.")
        if len(ids) > 50:
            raise HTTPException(400, f"Seleccionou {len(ids)} documentos e o máximo de cada vez é 50. Reduza a selecção e repita.")
        company = dict(conn.execute(select(db.companies).where(db.companies.c.id == user["company_id"])).mappings().one())
        buf = io.BytesIO()
        n = 0
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for doc_id in ids:
                found = own_doc(conn, user, doc_id)
                if not found:
                    continue
                d, lines = found
                before = service.register_print(conn, user["id"], d)
                data = pdf.render_pdf(company, d, lines, cfg.validation_number, before, service.reference_no(conn, d), extra=doc_extra(conn, d))
                z.writestr(d["document_no"].replace("/", "-").replace(" ", "_") + ".pdf", data)
                n += 1
        if not n:
            raise HTTPException(404, "Nenhum dos documentos seleccionados foi encontrado.")
        return Response(buf.getvalue(), media_type="application/zip",
                        headers={"Content-Disposition": f'attachment; filename="documentos-{n}.zip"'})

    @app.post("/api/documents/{doc_id}/convert")
    def convert(doc_id: int, body: ConvertIn, user=Depends(user_dep), conn=Depends(conn_dep, scope="function")):
        warnings = []
        new_id = guard(lambda: service.convert_working_document(
            conn, cfg, keys, user["company_id"], user["id"], doc_id, body.target_type, body.payment_method, warnings=warnings))
        return {"id": new_id, "stock_warnings": warnings}

    @app.post("/api/receipts")
    def receipt(body: ReceiptIn, user=Depends(user_dep), conn=Depends(conn_dep, scope="function")):
        return {"id": guard(lambda: service.issue_receipt(conn, cfg, keys, user["company_id"], user["id"],
                                                          body.document_id, body.amount, body.method))}

    @app.get("/api/contingency")
    def contingency(user=Depends(user_dep), conn=Depends(conn_dep, scope="function")):
        return service.compliance(conn, user["company_id"], cfg)

    @app.post("/api/contingency")
    def set_contingency(body: ContingencyIn, user=Depends(admin_dep), conn=Depends(conn_dep, scope="function")):
        service.set_contingency(conn, user["company_id"], user["id"], body.active)
        return service.compliance(conn, user["company_id"], cfg)

    @app.post("/api/contingency/notified")
    def contingency_notified(user=Depends(admin_dep), conn=Depends(conn_dep, scope="function")):
        guard(lambda: service.mark_contingency_notified(conn, user["company_id"], user["id"]))
        return service.compliance(conn, user["company_id"], cfg)

    @app.get("/api/saft")
    def saft_file(year: int, month: int, user=Depends(user_dep), conn=Depends(conn_dep, scope="function")):
        try:
            xml = saft.generate_saft(conn, user["company_id"], year, month, cfg.software,
                                  producer_nif=cfg.producer_nif, producer_name=cfg.producer_name)
        except ValueError as e:
            raise HTTPException(400, str(e))
        return Response(xml, media_type="application/xml",
                        headers={"Content-Disposition": f'attachment; filename="SAFT-AO_{year}-{month:02d}.xml"'})

    @app.get("/api/saft/validar")
    def saft_validate(year: int, month: int, user=Depends(user_dep), conn=Depends(conn_dep, scope="function")):
        from . import saft_xsd
        try:
            xml = saft.generate_saft(conn, user["company_id"], year, month, cfg.software,
                                  producer_nif=cfg.producer_nif, producer_name=cfg.producer_name)
        except ValueError as e:
            raise HTTPException(400, str(e))
        return saft_xsd.validate(xml)

    @app.post("/api/agt/submit")
    def agt_submit(user=Depends(admin_dep), conn=Depends(conn_dep, scope="function")):
        try:
            return agt_client.submit_pending(conn, cfg, keys, user["company_id"], transport())
        except agt_client.AgtError as e:
            raise HTTPException(502, str(e))

    @app.post("/api/agt/refresh")
    def agt_refresh(user=Depends(admin_dep), conn=Depends(conn_dep, scope="function")):
        try:
            return agt_client.refresh_status(conn, cfg, keys, user["company_id"], transport())
        except agt_client.AgtError as e:
            raise HTTPException(502, str(e))

    @app.get("/api/closing")
    def closing(year: int, month: int, user=Depends(user_dep), conn=Depends(conn_dep, scope="function")):
        if not (2000 <= year <= 2100 and 1 <= month <= 12):
            raise HTTPException(400, "Ano ou mês inválido.")
        return reports.monthly_closing(conn, user["company_id"], year, month)

    @app.get("/api/closing/csv")
    def closing_csv(year: int, month: int, user=Depends(user_dep), conn=Depends(conn_dep, scope="function")):
        if not (2000 <= year <= 2100 and 1 <= month <= 12):
            raise HTTPException(400, "Ano ou mês inválido.")
        c = reports.monthly_closing(conn, user["company_id"], year, month)
        return Response(reports.closing_csv(c), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="fecho-{year}-{month:02d}.csv"'})

    @app.get("/api/reports/extracto/pdf")
    def extract_report(start: str = "", end: str = "", user=Depends(user_dep), conn=Depends(conn_dep, scope="function")):
        today = service.now_tz().date()
        start = start or today.replace(day=1).isoformat()
        end = end or today.isoformat()
        try:
            date.fromisoformat(start), date.fromisoformat(end)
        except ValueError:
            raise HTTPException(400, "Datas inválidas (AAAA-MM-DD).")
        company = dict(conn.execute(select(db.companies).where(db.companies.c.id == user["company_id"])).mappings().one())
        rws, tot = extract.sales_extract(conn, user["company_id"], start, end)
        data = extract.extract_pdf(company, rws, tot, start, end, cfg.validation_number, service.now_tz().strftime("%d-%m-%Y %H:%M:%S"))
        return Response(data, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="extracto-{start}_{end}.pdf"'})

    @app.get("/api/reports/{name}")
    def report(name: str, start: str = "", end: str = "", format: str = "json", user=Depends(user_dep), conn=Depends(conn_dep, scope="function")):
        if name == "a-receber":
            rows = reports.receivables_aging(conn, user["company_id"])
        elif name in reports.REPORTS:
            today = service.now_tz().date()
            start = start or today.replace(day=1).isoformat()
            end = end or today.isoformat()
            try:
                date.fromisoformat(start), date.fromisoformat(end)
            except ValueError:
                raise HTTPException(400, "Datas inválidas (AAAA-MM-DD).")
            rows = reports.REPORTS[name](conn, user["company_id"], start, end)
        else:
            raise HTTPException(404, "Relatório desconhecido.")
        if format == "csv":
            return Response(reports.to_csv(rows), media_type="text/csv; charset=utf-8",
                            headers={"Content-Disposition": f'attachment; filename="{name}.csv"'})
        return rows

    @app.get("/api/import/template/{kind}")
    def import_template(kind: str, user=Depends(user_dep)):
        if kind not in importer.TEMPLATES:
            raise HTTPException(404, "Modelo desconhecido.")
        return Response(importer.template_csv(kind), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="modelo-{kind}.csv"'})

    @app.post("/api/import/{kind}")
    def import_file(kind: str, body: ImportIn, user=Depends(admin_dep), conn=Depends(conn_dep, scope="function")):
        if kind not in importer.TEMPLATES:
            raise HTTPException(404, "Tipo de importação desconhecido.")
        try:
            data = base64.b64decode(body.content_b64, validate=True)
        except Exception:
            raise HTTPException(400, "Ficheiro inválido.")
        if len(data) > 5_000_000:
            raise HTTPException(400, "Ficheiro demasiado grande (máx. 5 MB).")
        try:
            rows = importer.read_rows(body.filename, data)
            fn = importer.import_customers if kind == "clientes" else importer.import_products
            return fn(conn, user["company_id"], user["id"], rows)
        except importer.ImportError_ as e:
            raise HTTPException(400, str(e))

    @app.get("/api/email/status")
    def email_status(user=Depends(user_dep)):
        return {"configured": app.state.mailer.configured}

    @app.post("/api/documents/{doc_id}/email")
    def email_document(doc_id: int, body: EmailIn, user=Depends(user_dep), conn=Depends(conn_dep, scope="function")):
        to = body.to.strip()
        if not re.fullmatch(r"[^@\s,;]+@[^@\s,;]+\.[^@\s,;]+", to):
            raise HTTPException(400, "Endereço de e-mail inválido.")
        found = service.get_document(conn, user["company_id"], doc_id)
        if not found:
            raise HTTPException(404, "Documento não encontrado.")
        d, lines = found
        company = dict(conn.execute(select(db.companies).where(db.companies.c.id == user["company_id"])).mappings().one())
        data = pdf.render_pdf(company, d, lines, cfg.validation_number, 0, service.reference_no(conn, d))
        extra = (body.message or "").strip()[:1000]
        text = f"Exmos. Senhores,\n\nSegue em anexo o documento {d['document_no']}.\n" + (f"\n{extra}\n" if extra else "") + f"\n{company['name']}"
        try:
            app.state.mailer.send(to, f"{company['name']} - {d['document_no']}", text, data,
                                  d["document_no"].replace("/", "-").replace(" ", "_") + ".pdf")
        except mailer.MailError as e:
            raise HTTPException(502, str(e))
        service.audit(conn, user["company_id"], user["id"], "EMAIL_DOCUMENT", "document", doc_id, {"to": to})
        return {"sent": True}

    @app.get("/api/panel")
    def panel(user=Depends(admin_dep), conn=Depends(conn_dep, scope="function")):
        """Todas as empresas da instalação num só quadro (só o administrador principal)."""
        if not is_platform_admin(conn, user):
            raise HTTPException(403, "Só o administrador principal vê o painel.")
        out = []
        for c in conn.execute(select(db.companies).order_by(db.companies.c.id)).mappings().all():
            comp = service.compliance(conn, c["id"], cfg)
            last = conn.execute(select(func.max(db.documents.c.document_date)).where(db.documents.c.company_id == c["id"])).scalar()
            n = conn.execute(select(func.count()).select_from(db.documents).where(db.documents.c.company_id == c["id"])).scalar()
            out.append(dict(id=c["id"], nif=c["tax_registration_number"], name=c["name"], documents=n, last_document=last, **comp))
        return out

    @app.get("/api/backup")
    def get_backup(user=Depends(admin_dep), conn=Depends(conn_dep, scope="function")):
        if not is_platform_admin(conn, user):
            raise HTTPException(403, "Só o administrador principal pode fazer a cópia de segurança.")
        try:
            data = backup.make_backup(engine, cfg.keys_dir)
        except backup.BackupError as e:
            raise HTTPException(400, str(e))
        service.audit(conn, user["company_id"], user["id"], "BACKUP")
        name = f"copia-facturacao-{service.now_tz():%Y%m%d-%H%M%S}.zip"
        return Response(data, media_type="application/zip", headers={"Content-Disposition": f'attachment; filename="{name}"'})

    BACKUP_NAME = re.compile(r"^[A-Za-z0-9._-]{1,80}\.zip$")

    def backups_dir(conn, user):
        if not is_platform_admin(conn, user):
            raise HTTPException(403, "Só o administrador principal gere as cópias de segurança.")
        if not app.state.data_dir:
            raise HTTPException(400, "Neste modo (servidor) as cópias são feitas pelo administrador do servidor.")
        d = Path(app.state.data_dir) / "copias"
        d.mkdir(parents=True, exist_ok=True)
        return d

    @app.get("/api/backups")
    def list_backups(user=Depends(admin_dep), conn=Depends(conn_dep, scope="function")):
        if not app.state.data_dir:
            return {"available": False, "folder": None, "items": []}
        d = backups_dir(conn, user)
        items = [dict(name=f.name, size=f.stat().st_size, modified=datetime.fromtimestamp(f.stat().st_mtime).strftime("%Y-%m-%d %H:%M"))
                 for f in sorted(d.glob("*.zip"), key=lambda f: f.stat().st_mtime, reverse=True)]
        return {"available": True, "folder": str(d), "items": items,
                "pending_restore": (Path(app.state.data_dir) / "restaurar.zip").exists()}

    @app.post("/api/backups/now")
    def backup_now(user=Depends(admin_dep), conn=Depends(conn_dep, scope="function")):
        backups_dir(conn, user)
        from . import launcher
        made = launcher.run_backup(engine, Path(app.state.data_dir), app.state.backup_extra_dir, force=True)
        service.audit(conn, user["company_id"], user["id"], "BACKUP_MANUAL")
        return {"name": made.name}

    @app.get("/api/backups/{name}")
    def download_backup(name: str, user=Depends(admin_dep), conn=Depends(conn_dep, scope="function")):
        d = backups_dir(conn, user)
        f = d / name
        if not BACKUP_NAME.match(name) or not f.is_file():
            raise HTTPException(404, "Cópia não encontrada.")
        return Response(f.read_bytes(), media_type="application/zip", headers={"Content-Disposition": f'attachment; filename="{name}"'})

    def check_backup_zip(path):
        import zipfile
        try:
            with zipfile.ZipFile(path) as z:
                if "facturacao.db" not in z.namelist():
                    raise HTTPException(400, "Este ficheiro não é uma cópia de segurança do programa.")
        except zipfile.BadZipFile:
            raise HTTPException(400, "Este ficheiro não é uma cópia de segurança do programa.")

    @app.post("/api/backups/upload")
    async def upload_backup(request: Request, user=Depends(admin_dep), conn=Depends(conn_dep, scope="function")):
        d = backups_dir(conn, user)
        data = await request.body()
        if not data or len(data) > 500 * 1024 * 1024:
            raise HTTPException(400, "Ficheiro vazio ou demasiado grande.")
        name = f"importada-{service.now_tz():%Y%m%d-%H%M%S}.zip"
        (d / name).write_bytes(data)
        try:
            check_backup_zip(d / name)
        except HTTPException:
            (d / name).unlink(missing_ok=True)
            raise
        service.audit(conn, user["company_id"], user["id"], "BACKUP_UPLOAD", detail={"name": name})
        return {"name": name}

    @app.post("/api/backups/{name}/restore")
    def stage_restore(name: str, user=Depends(admin_dep), conn=Depends(conn_dep, scope="function")):
        d = backups_dir(conn, user)
        f = d / name
        if not BACKUP_NAME.match(name) or not f.is_file():
            raise HTTPException(404, "Cópia não encontrada.")
        check_backup_zip(f)
        import shutil
        shutil.copy2(f, Path(app.state.data_dir) / "restaurar.zip")
        service.audit(conn, user["company_id"], user["id"], "BACKUP_RESTORE_REQUESTED", detail={"name": name})
        return {"ok": True, "message": "Restauro preparado. Feche o VGT e volte a abri-lo para o aplicar."}

    @app.get("/api/agt/auto")
    def agt_auto(user=Depends(admin_dep)):
        return {"enabled": cfg.auto_submit_seconds > 0, "interval": cfg.auto_submit_seconds,
                **(sender.state.get(user["company_id"]) or {"failures": 0, "last_error": None, "last_ok": None, "next_try": None})}

    @app.get("/api/agt/invoices")
    def agt_invoices(start: str, end: str, user=Depends(admin_dep), conn=Depends(conn_dep, scope="function")):
        try:
            return agt_client.list_invoices(conn, cfg, keys, user["company_id"], transport(), start, end)
        except agt_client.AgtError as e:
            raise HTTPException(502, str(e))

    @app.get("/api/agt/invoice")
    def agt_invoice(document_no: str, user=Depends(admin_dep), conn=Depends(conn_dep, scope="function")):
        try:
            return agt_client.get_invoice(conn, cfg, keys, user["company_id"], transport(), document_no)
        except agt_client.AgtError as e:
            raise HTTPException(502, str(e))

    @app.get("/api/agt/series")
    def agt_series_list(user=Depends(admin_dep), conn=Depends(conn_dep, scope="function")):
        try:
            return agt_client.list_series(conn, cfg, keys, user["company_id"], transport())
        except agt_client.AgtError as e:
            raise HTTPException(502, str(e))

    @app.post("/api/series/{series_id}/request")
    def agt_series(series_id: int, user=Depends(admin_dep), conn=Depends(conn_dep, scope="function")):
        try:
            return agt_client.request_series(conn, cfg, keys, user["company_id"], series_id, transport())
        except agt_client.AgtError as e:
            raise HTTPException(502, str(e))

    @app.get("/api/agt/pending")
    def agt_pending(user=Depends(admin_dep), conn=Depends(conn_dep, scope="function")):
        """Pedidos registarFactura prontos a enviar (ainda sem ligação à AGT)."""
        from .payload import build_register_request
        c = conn.execute(select(db.companies).where(db.companies.c.id == user["company_id"])).mappings().one()
        pend = conn.execute(select(db.documents.c.payload_json).where(db.documents.c.company_id == user["company_id"])
                            .where(db.documents.c.agt_validation_status == "PENDING").order_by(db.documents.c.id)).scalars().all()
        return [build_register_request(c["tax_registration_number"], [json.loads(p) for p in lote], cfg.software,
                                       keys.jws_private) for lote in batches(pend)]

    return app
