"""Dados bancários da empresa: aparecem impressos nos documentos A4 (coordenadas bancárias)."""
import re

from sqlalchemy import and_, insert, select, update

from . import db


class BankError(Exception):
    pass


def list_banks(conn, company_id, only_active=False):
    c = db.bank_accounts.c
    cond = [c.company_id == company_id] + ([c.active == True] if only_active else [])  # noqa: E712
    return [dict(r) for r in conn.execute(select(db.bank_accounts).where(and_(*cond)).order_by(c.bank, c.id)).mappings()]


def _clean(bank, account_no, iban):
    bank = (bank or "").strip()
    if not bank:
        raise BankError("Indique o nome do banco.")
    iban = re.sub(r"\s+", "", iban or "").upper()
    account_no = (account_no or "").strip()
    if not iban and not account_no:
        raise BankError("Indique o n.º de conta ou o IBAN.")
    if iban and not re.fullmatch(r"[A-Z]{2}\d{2}[A-Z0-9]{10,30}", iban):
        raise BankError("IBAN inválido (ex.: AO06 0040 0000 1234 5678 1011 2).")
    return bank[:80], account_no[:40] or None, iban or None


def create_bank(conn, company_id, user_id, bank, account_no=None, iban=None):
    bank, account_no, iban = _clean(bank, account_no, iban)
    bid = conn.execute(insert(db.bank_accounts).values(company_id=company_id, bank=bank, account_no=account_no, iban=iban,
                                                       active=True)).inserted_primary_key[0]
    from .service import audit
    audit(conn, company_id, user_id, "BANK_CREATE", "bank_account", bid, None)
    return bid


def set_active(conn, company_id, user_id, bank_id, active):
    c = db.bank_accounts.c
    r = conn.execute(update(db.bank_accounts).where(and_(c.id == bank_id, c.company_id == company_id)).values(active=bool(active)))
    if r.rowcount == 0:
        raise BankError("Conta bancária não encontrada.")
    from .service import audit
    audit(conn, company_id, user_id, "BANK_ACTIVATE" if active else "BANK_DEACTIVATE", "bank_account", bank_id, None)
