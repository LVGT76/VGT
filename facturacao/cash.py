"""Caixa: abertura com fundo de maneio, fecho com contagem e diferença.

Conta o que o utilizador emitiu durante a sessão: factura/recibo (FR) e recibos (RC) por forma de pagamento,
sem os anulados. Dinheiro esperado = fundo + numerário recebido − devoluções em numerário (notas de crédito
emitidas pelo utilizador com «meio de devolução» indicado, registadas em cash_refunds).
"""
from decimal import Decimal as D

from sqlalchemy import and_, func, insert, select, update

from . import db


class CashError(Exception):
    pass


def _now():
    from .service import iso, now_tz
    return iso(now_tz())


def current(conn, company_id, user_id):
    r = conn.execute(select(db.cash_sessions).where(and_(
        db.cash_sessions.c.company_id == company_id, db.cash_sessions.c.user_id == user_id,
        db.cash_sessions.c.closed_at.is_(None)))).mappings().first()
    return dict(r) if r else None


def open_session(conn, company_id, user_id, opening_float):
    f = D(str(opening_float or 0))
    if f < 0:
        raise CashError("O fundo de maneio não pode ser negativo.")
    if current(conn, company_id, user_id):
        raise CashError("Já tem uma caixa aberta.")
    return conn.execute(insert(db.cash_sessions).values(company_id=company_id, user_id=user_id, opened_at=_now(),
                                                        opening_float=f, start_doc_id=_last_doc_id(conn, company_id))).inserted_primary_key[0]


def _last_doc_id(conn, company_id):
    return conn.execute(select(func.coalesce(func.max(db.documents.c.id), 0)).where(
        db.documents.c.company_id == company_id)).scalar()


def summary(conn, session):
    docs = conn.execute(select(db.documents).where(and_(
        db.documents.c.company_id == session["company_id"], db.documents.c.created_by == session["user_id"],
        db.documents.c.document_type.in_(("FR", "RC")), db.documents.c.annulled_at.is_(None),
        db.documents.c.id > session["start_doc_id"],
        db.documents.c.id <= (session["end_doc_id"] if session.get("end_doc_id") is not None else 10**12)))).mappings().all()
    by_method, n = {}, 0
    for d in docs:
        m = d["payment_method"] or "NU"
        by_method[m] = by_method.get(m, D(0)) + D(str(d["gross_total"]))
        n += 1
    hi = session["end_doc_id"] if session.get("end_doc_id") is not None else 10**12
    refunds = conn.execute(select(db.cash_refunds.c.method, db.cash_refunds.c.amount).select_from(
        db.cash_refunds.join(db.documents, db.documents.c.id == db.cash_refunds.c.document_id)).where(and_(
        db.cash_refunds.c.company_id == session["company_id"], db.cash_refunds.c.user_id == session["user_id"],
        db.documents.c.annulled_at.is_(None), db.cash_refunds.c.document_id > session["start_doc_id"],
        db.cash_refunds.c.document_id <= hi))).all()
    refunds_cash = sum((D(str(a)) for m, a in refunds if m == "NU"), D(0))
    refunds_total = sum((D(str(a)) for m, a in refunds), D(0))
    cash_in = by_method.get("NU", D(0))
    total = sum(by_method.values(), D(0))
    return dict(session_id=session["id"], opened_at=session["opened_at"], closed_at=session["closed_at"],
                opening_float=D(str(session["opening_float"])), documents=n, total=total,
                by_method=[dict(method=k, amount=v) for k, v in sorted(by_method.items())],
                cash_received=cash_in, refunds_cash=refunds_cash, refunds_total=refunds_total, refunds_count=len(refunds),
                expected_cash=D(str(session["opening_float"])) + cash_in - refunds_cash)


def close_session(conn, company_id, user_id, counted_cash, note=None):
    s = current(conn, company_id, user_id)
    if not s:
        raise CashError("Não tem nenhuma caixa aberta.")
    counted = D(str(counted_cash))
    if counted < 0:
        raise CashError("O valor contado não pode ser negativo.")
    s["closed_at"], s["end_doc_id"] = _now(), _last_doc_id(conn, company_id)
    sm = summary(conn, s)
    conn.execute(update(db.cash_sessions).where(db.cash_sessions.c.id == s["id"]).values(
        closed_at=s["closed_at"], end_doc_id=s["end_doc_id"], counted_cash=counted, expected_cash=sm["expected_cash"], note=(note or "")[:200] or None))
    return dict(sm, counted_cash=counted, difference=counted - sm["expected_cash"])
