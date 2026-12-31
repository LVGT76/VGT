import pytest
from sqlalchemy import create_engine, text

from facturacao.series import SeriesError, format_document_no, next_document_number


@pytest.fixture
def engine():
    e = create_engine("sqlite://")
    with e.begin() as c:
        c.execute(text("""CREATE TABLE document_series (
            id INTEGER PRIMARY KEY, company_id INT, document_type TEXT, series_code TEXT,
            current_number INT DEFAULT 0, active INT DEFAULT 1,
            UNIQUE(company_id, document_type, series_code))"""))
        c.execute(text("INSERT INTO document_series (company_id, document_type, series_code) VALUES (1,'FT','AGT2026'),(1,'NC','AGT2026'),(2,'FT','AGT2026')"))
        c.execute(text("INSERT INTO document_series (company_id, document_type, series_code, active) VALUES (1,'FR','OLD',0)"))
    return e


def test_formato():
    assert format_document_no("FT", "AGT2026", 123) == "FT AGT2026/000123"
    assert format_document_no("FT", "AGT2026", 123, padding=0) == "FT AGT2026/123"


def test_sequencia_continua_por_tipo_e_empresa(engine):
    with engine.begin() as c:
        assert next_document_number(c, 1, "FT", "AGT2026") == "FT AGT2026/000001"
        assert next_document_number(c, 1, "FT", "AGT2026") == "FT AGT2026/000002"
        assert next_document_number(c, 1, "NC", "AGT2026") == "NC AGT2026/000001"
        assert next_document_number(c, 2, "FT", "AGT2026") == "FT AGT2026/000001"


def test_serie_inexistente_ou_inactiva(engine):
    with engine.begin() as c:
        with pytest.raises(SeriesError):
            next_document_number(c, 1, "FT", "NAO_EXISTE")
        with pytest.raises(SeriesError):
            next_document_number(c, 1, "FR", "OLD")


def test_rollback_nao_deixa_buracos(engine):
    with pytest.raises(RuntimeError):
        with engine.begin() as c:
            next_document_number(c, 1, "FT", "AGT2026")          # 1
            raise RuntimeError("falhou a gravar o documento")
    with engine.begin() as c:
        assert next_document_number(c, 1, "FT", "AGT2026") == "FT AGT2026/000001"
