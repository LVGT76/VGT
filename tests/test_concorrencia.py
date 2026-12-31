"""Emissão em simultâneo: sem números repetidos, sem buracos e com a cadeia de hash íntegra."""
import threading
import time
from decimal import Decimal as D

import pytest
from conftest import db_url, is_pg
from sqlalchemy import select

from facturacao import crypto, db, service
from facturacao.service import Config, ProducerKeys, now_tz

THREADS, EACH = 6, 8


def _setup(tmp_path, url):
    engine = db.make_engine(url)
    db.create_all(engine)
    cfg, keys = Config(keys_dir=tmp_path / "keys"), ProducerKeys(tmp_path / "keys")
    with engine.begin() as c:
        cid, uid = service.setup_company(c, "5000000000", "Empresa", "R", "L", "admin", "segredo123")
        service.create_series(c, cid, uid, "FT", f"A{now_tz().year}", now_tz().year)
        pid = service.create_product(c, cid, uid, "X", "Produto", "100", "P", "UN", "IVA", "14", "AO", None, None)
    return engine, cfg, keys, cid, uid, pid


def _run(engine, cfg, keys, cid, uid, pid, errors):
    def worker():
        for _ in range(EACH):
            for attempt in range(20):           # SQLite pode devolver «database is locked»: repetir
                try:
                    with engine.begin() as c:
                        service.issue_document(c, cfg, keys, cid, uid, "FT", [dict(product_id=pid, quantity="1")])
                    break
                except Exception as e:           # noqa: BLE001
                    if "locked" in str(e).lower() and attempt < 19:
                        time.sleep(0.05)
                        continue
                    errors.append(repr(e))
                    return
    ts = [threading.Thread(target=worker) for _ in range(THREADS)]
    [t.start() for t in ts]
    [t.join() for t in ts]


def _check(engine, keys):
    with engine.begin() as c:
        rows = c.execute(select(db.documents).order_by(db.documents.c.id)).mappings().all()
    nums = sorted(int(r["document_no"].rsplit("/", 1)[1]) for r in rows)
    assert nums == list(range(1, THREADS * EACH + 1)), "números repetidos ou com buracos"
    by_no = sorted(rows, key=lambda r: int(r["document_no"].rsplit("/", 1)[1]))
    prev = ""
    pub = crypto.private_to_public(keys.classic_private) if hasattr(crypto, "private_to_public") else None
    for r in by_no:
        assert r["previous_hash"] == prev, f"cadeia de hash partida em {r['document_no']}"
        prev = r["hash"]


@pytest.mark.skipif(not is_pg(), reason="teste de concorrência real só em PostgreSQL (TEST_PG_URI)")
def test_emissao_simultanea_postgresql(tmp_path):
    engine, cfg, keys, cid, uid, pid = _setup(tmp_path, db_url())
    errors = []
    _run(engine, cfg, keys, cid, uid, pid, errors)
    assert not errors, errors[:3]
    _check(engine, keys)


def test_emissao_simultanea_sqlite_em_ficheiro(tmp_path):
    engine, cfg, keys, cid, uid, pid = _setup(tmp_path, f"sqlite:///{tmp_path}/c.db")
    errors = []
    _run(engine, cfg, keys, cid, uid, pid, errors)
    assert not errors, errors[:3]
    _check(engine, keys)
