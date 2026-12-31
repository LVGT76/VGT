from datetime import date

import pytest

from facturacao.agt import MAX_DOCUMENTS_PER_CALL, batches, qr_url
from facturacao.series import SeriesError, allowed_series_years, validate_new_series, validate_series_code


def test_qr_substitui_espacos_por_20():
    assert qr_url("FT AGT2026/1") == "https://portaldocontribuinte.minfin.gov.ao/consultar-fe?documentNo=FT%20AGT2026/1"


def test_maximo_30_por_chamada():
    lotes = list(batches(range(65)))
    assert [len(l) for l in lotes] == [30, 30, 5]
    assert MAX_DOCUMENTS_PER_CALL == 30


@pytest.mark.parametrize("codigo,ano,ok", [
    ("AGT2026", 2026, True), ("A26", 2026, True), ("FT-2026", 2026, False),
    ("AB", 2026, False), ("SERIE", 2026, False), ("X" * 61 + "2026", 2026, False),
])
def test_codigo_de_serie(codigo, ano, ok):
    if ok:
        validate_series_code(codigo, ano)
    else:
        with pytest.raises(SeriesError):
            validate_series_code(codigo, ano)


def test_ano_da_serie_depende_da_data():
    assert allowed_series_years(date(2026, 12, 15)) == {2026}
    assert allowed_series_years(date(2026, 12, 16)) == {2026, 2027}
    with pytest.raises(SeriesError):
        validate_new_series("FT", "AGT2027", 2027, date(2026, 12, 15))
    validate_new_series("FT", "AGT2027", 2027, date(2026, 12, 16))


def test_tipo_desconhecido():
    with pytest.raises(SeriesError):
        validate_new_series("XX", "AGT2026", 2026, date(2026, 6, 1))
