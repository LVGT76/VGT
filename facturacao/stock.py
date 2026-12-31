"""Stock: movimentos que só se acrescentam. A quantidade em mão é a soma dos movimentos.

Saem do stock: factura (FT) e factura/recibo (FR) de produtos com controlo de stock. Entram: reposição por
nota de crédito (só se o utilizador pedir) e anulação de documento. Guias, orçamentos e proformas não mexem no stock.
"""
from decimal import Decimal as D

from sqlalchemy import and_, func, insert, select

from . import db

DEDUCT_TYPES = ("FT", "FR")


class StockError(Exception):
    pass


def _now():
    from .service import iso, now_tz
    return iso(now_tz())


def on_hand(conn, company_id, product_id) -> D:
    q = select(func.coalesce(func.sum(db.stock_movements.c.quantity), 0)).where(and_(
        db.stock_movements.c.company_id == company_id, db.stock_movements.c.product_id == product_id))
    return D(str(conn.execute(q).scalar() or 0))


def levels(conn, company_id):
    """Produtos com controlo de stock e a quantidade em mão."""
    sums = {r[0]: D(str(r[1] or 0)) for r in conn.execute(
        select(db.stock_movements.c.product_id, func.sum(db.stock_movements.c.quantity))
        .where(db.stock_movements.c.company_id == company_id).group_by(db.stock_movements.c.product_id))}
    out = []
    for p in conn.execute(select(db.products).where(and_(db.products.c.company_id == company_id,
                                                         db.products.c.track_stock == 1)).order_by(db.products.c.description)).mappings():
        oh = sums.get(p["id"], D(0))
        out.append(dict(product_id=p["id"], code=p["code"], description=p["description"], unit=p["unit"], on_hand=oh,
                        stock_min=D(str(p["stock_min"])), low=oh <= D(str(p["stock_min"]))))
    return out


def move(conn, company_id, user_id, product_id, quantity, kind, note=None, document_id=None):
    p = conn.execute(select(db.products).where(and_(db.products.c.id == product_id,
                                                    db.products.c.company_id == company_id))).mappings().first()
    if not p:
        raise StockError("Produto não encontrado.")
    if not p["track_stock"]:
        raise StockError("Este produto não tem controlo de stock.")
    q = D(str(quantity))
    if q == 0:
        raise StockError("A quantidade não pode ser zero.")
    if kind == "IN" and q < 0:
        raise StockError("Uma entrada tem quantidade positiva.")
    if kind == "OUT":
        q = -abs(q)
    conn.execute(insert(db.stock_movements).values(company_id=company_id, product_id=product_id, quantity=q, kind=kind,
                                                   document_id=document_id, note=(note or "")[:200] or None,
                                                   user_id=user_id, created_at=_now()))
    return on_hand(conn, company_id, product_id)


def movements(conn, company_id, product_id, limit=100):
    return [dict(r) for r in conn.execute(select(db.stock_movements).where(and_(
        db.stock_movements.c.company_id == company_id, db.stock_movements.c.product_id == product_id))
        .order_by(db.stock_movements.c.id.desc()).limit(limit)).mappings()]


def _tracked(conn, company_id, code):
    return conn.execute(select(db.products).where(and_(db.products.c.company_id == company_id, db.products.c.code == code,
                                                       db.products.c.track_stock == 1))).mappings().first()


def check_available(conn, company_id, items_by_code):
    """items_by_code: {código: quantidade}. Devolve avisos; levanta StockError se a empresa não permite stock negativo."""
    allow = conn.execute(select(db.companies.c.allow_negative_stock).where(db.companies.c.id == company_id)).scalar()
    warnings = []
    for code, qty in items_by_code.items():
        p = _tracked(conn, company_id, code)
        if not p:
            continue
        have = on_hand(conn, company_id, p["id"])
        if have < qty:
            msg = f"«{p['description']}»: stock {have:f}, necessário {qty:f}."
            if not allow:
                raise StockError("Stock insuficiente: " + msg)
            warnings.append("Stock insuficiente (fica negativo): " + msg)
    return warnings


def apply_document(conn, company_id, user_id, doc_id, doc_type, lines, return_stock=False):
    """Chamado depois da emissão. lines: [(código do produto, quantidade)]."""
    sign = None
    if doc_type in DEDUCT_TYPES:
        sign, kind = -1, "SALE"
    elif doc_type == "NC" and return_stock:
        sign, kind = 1, "RETURN"
    if sign is None:
        return
    for code, qty in lines:
        p = _tracked(conn, company_id, code)
        if p:
            conn.execute(insert(db.stock_movements).values(
                company_id=company_id, product_id=p["id"], quantity=sign * D(str(qty)), kind=kind, document_id=doc_id,
                user_id=user_id, created_at=_now()))


def reverse_document(conn, company_id, user_id, doc_id):
    """Anulação: repõe o que a venda tirou."""
    for m in conn.execute(select(db.stock_movements).where(and_(
            db.stock_movements.c.document_id == doc_id, db.stock_movements.c.kind == "SALE"))).mappings().all():
        conn.execute(insert(db.stock_movements).values(
            company_id=company_id, product_id=m["product_id"], quantity=-D(str(m["quantity"])), kind="VOID",
            document_id=doc_id, note="Anulação do documento", user_id=user_id, created_at=_now()))
