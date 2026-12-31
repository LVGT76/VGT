"""Fornecedores e compras (registo interno).

Uma compra regista as linhas, dá entrada em stock dos produtos com controlo de stock (movimento «BUY») e
guarda o último custo de cada produto. Não é um documento fiscal de venda: não entra no SAF-T de facturação.
O custo usado na margem é o ÚLTIMO preço de compra (aproximação; não é custo médio ponderado nem FIFO).
"""
from datetime import date
from decimal import Decimal as D

from sqlalchemy import and_, insert, select, update

from . import db, stock


class PurchaseError(Exception):
    pass


def _now():
    from .service import iso, now_tz
    return iso(now_tz())


def _audit(conn, company_id, user_id, action, entity, entity_id, detail=None):
    from .service import audit
    audit(conn, company_id, user_id, action, entity, entity_id, detail)


def list_suppliers(conn, company_id):
    return [dict(r) for r in conn.execute(select(db.suppliers).where(db.suppliers.c.company_id == company_id)
                                          .order_by(db.suppliers.c.name)).mappings()]


def create_supplier(conn, company_id, user_id, name, tax_id=None, address=None, phone=None, email=None):
    if not (name or "").strip():
        raise PurchaseError("Indique o nome do fornecedor. Sem nome não o conseguirá escolher nas compras.")
    from .service import check_email, ServiceError
    try:
        check_email(email)
    except ServiceError as e:
        raise PurchaseError(str(e))
    sid = conn.execute(insert(db.suppliers).values(company_id=company_id, name=name.strip()[:150], tax_id=(tax_id or "").strip() or None,
                                                   address=address, phone=phone, email=email, active=True)).inserted_primary_key[0]
    _audit(conn, company_id, user_id, "SUPPLIER_CREATE", "supplier", sid)
    return sid


def update_supplier(conn, company_id, user_id, supplier_id, **fields):
    vals = {k: v for k, v in fields.items() if k in ("name", "tax_id", "address", "phone", "email", "active") and v is not None}
    if "name" in vals and not str(vals["name"]).strip():
        raise PurchaseError("Indique o nome do fornecedor.")
    r = conn.execute(update(db.suppliers).where(and_(db.suppliers.c.id == supplier_id, db.suppliers.c.company_id == company_id)).values(**vals)) if vals else None
    if r is not None and r.rowcount == 0:
        raise PurchaseError("Fornecedor não encontrado.")
    _audit(conn, company_id, user_id, "SUPPLIER_UPDATE", "supplier", supplier_id)


def create_purchase(conn, company_id, user_id, supplier_id, items, supplier_ref=None, purchase_date=None, note=None):
    sup = conn.execute(select(db.suppliers).where(and_(db.suppliers.c.id == supplier_id, db.suppliers.c.company_id == company_id,
                                                       db.suppliers.c.active == True))).mappings().first()  # noqa: E712
    if not sup:
        raise PurchaseError("Fornecedor não encontrado.")
    if not items:
        raise PurchaseError("A compra não tem linhas.")
    pdate = purchase_date or date.today().isoformat()
    try:
        date.fromisoformat(pdate)
    except ValueError:
        raise PurchaseError("Data inválida (use AAAA-MM-DD).")
    prepared, total = [], D(0)
    for it in items:
        p = conn.execute(select(db.products).where(and_(db.products.c.id == it["product_id"],
                                                        db.products.c.company_id == company_id))).mappings().first()
        if not p:
            raise PurchaseError("Produto não encontrado.")
        if p["kind"] == "S":
            raise PurchaseError(f"«{p['description']}» é um serviço: não se compra para stock.")
        q, c = D(str(it["quantity"])), D(str(it["unit_cost"]))
        if q <= 0 or c < 0:
            raise PurchaseError(f"Quantidade ou custo inválido em «{p['description']}».")
        prepared.append((p, q, c))
        total += (q * c).quantize(D("0.01"))
    pid = conn.execute(insert(db.purchases).values(company_id=company_id, supplier_id=supplier_id, supplier_ref=(supplier_ref or "")[:60] or None,
                                                   purchase_date=pdate, note=(note or "")[:200] or None, total=total,
                                                   created_by=user_id, created_at=_now())).inserted_primary_key[0]
    for p, q, c in prepared:
        conn.execute(insert(db.purchase_lines).values(purchase_id=pid, product_id=p["id"], quantity=q, unit_cost=c))
        conn.execute(update(db.products).where(db.products.c.id == p["id"]).values(cost_price=c))
        if p["track_stock"]:
            try:
                stock.move(conn, company_id, user_id, p["id"], q, "BUY", f"Compra #{pid} - {sup['name']}"[:200])
            except stock.StockError as e:
                raise PurchaseError(str(e))
    _audit(conn, company_id, user_id, "PURCHASE_CREATE", "purchase", pid, {"total": str(total)})
    return pid


def list_purchases(conn, company_id, limit=100):
    rows = conn.execute(select(db.purchases, db.suppliers.c.name.label("supplier_name")).select_from(
        db.purchases.join(db.suppliers, db.suppliers.c.id == db.purchases.c.supplier_id)).where(
        db.purchases.c.company_id == company_id).order_by(db.purchases.c.id.desc()).limit(limit)).mappings().all()
    return [dict(r) for r in rows]


def get_purchase(conn, company_id, purchase_id):
    p = conn.execute(select(db.purchases, db.suppliers.c.name.label("supplier_name")).select_from(
        db.purchases.join(db.suppliers, db.suppliers.c.id == db.purchases.c.supplier_id)).where(and_(
        db.purchases.c.id == purchase_id, db.purchases.c.company_id == company_id))).mappings().first()
    if not p:
        return None
    lines = conn.execute(select(db.purchase_lines, db.products.c.code, db.products.c.description).select_from(
        db.purchase_lines.join(db.products, db.products.c.id == db.purchase_lines.c.product_id)).where(
        db.purchase_lines.c.purchase_id == purchase_id).order_by(db.purchase_lines.c.id)).mappings().all()
    return dict(p), [dict(l) for l in lines]
