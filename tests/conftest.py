"""Os testes correm em SQLite em memória; com TEST_PG_URI (servidor PostgreSQL) correm em PostgreSQL,
com uma base de dados nova para cada utilização de db_url()."""
import itertools
import os

_counter = itertools.count()


def db_url() -> str:
    base = os.environ.get("TEST_PG_URI")
    if not base:
        return "sqlite://"
    from sqlalchemy import create_engine, text
    from sqlalchemy.engine import make_url
    name = f"t{os.getpid()}_{next(_counter)}"
    admin = create_engine(base, isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        c.execute(text(f'CREATE DATABASE "{name}"'))
    admin.dispose()
    return make_url(base).set(database=name).render_as_string(hide_password=False)


def is_pg() -> bool:
    return bool(os.environ.get("TEST_PG_URI"))


import pytest


@pytest.fixture(autouse=True)
def _fechar_motores(monkeypatch):
    """Fecha as ligações de cada teste no fim; sem isto, em PostgreSQL a bateria esgota as 100 ligações do servidor."""
    from facturacao import db
    criados = []
    original = db.create_engine

    def registar(*a, **kw):
        e = original(*a, **kw)
        criados.append(e)
        return e

    monkeypatch.setattr(db, "create_engine", registar)
    yield
    for e in criados:
        e.dispose()
