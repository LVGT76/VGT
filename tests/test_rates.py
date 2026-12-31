from decimal import Decimal as D

import pytest

from facturacao import rates
from facturacao.payload import build_line
from facturacao.tax import DocumentError, Line, calculate_document, calculate_line


@pytest.mark.parametrize("pct,imposto", [("14", "14000.00"), ("7", "7000.00"), ("5", "5000.00")])
def test_taxas_validas(pct, imposto):
    assert calculate_line(Line("x", D("1"), D("100000"), tax_percentage=D(pct))).tax == D(imposto)


@pytest.mark.parametrize("pct", ["10", "15", "20", "0.5", "7.5"])
def test_taxas_invalidas(pct):
    with pytest.raises(DocumentError):
        calculate_line(Line("x", D("1"), D("100"), tax_percentage=D(pct)))


def test_cabinda_so_com_regiao():
    with pytest.raises(DocumentError):
        calculate_line(Line("x", D("1"), D("100"), tax_percentage=D("1")))
    r = calculate_line(Line("x", D("1"), D("100000"), tax_percentage=D("1"), tax_region="AO-CAB"))
    assert r.tax == D("1000.00")
    assert build_line(1, r, "FT")["taxes"][0]["taxCountryRegion"] == "AO-CAB"


def test_codigo_de_imposto_por_taxa():
    codes = {p: build_line(1, calculate_line(Line("x", D("1"), D("100"), tax_percentage=D(p), tax_region="AO-CAB" if p == "1" else "AO")), "FT")["taxes"][0]["taxCode"]
             for p in ("14", "7", "5", "1")}
    assert codes == {"14": "NOR", "7": "INT", "5": "RED", "1": "OUT"}


def test_isencao_iva_so_com_codigos_da_tabela():
    for ok in ("M10", "M24", "M38", "M00", "M02", "M04", "M93"):
        calculate_line(Line("x", D("1"), D("100"), tax_percentage=D("0"), tax_exemption_code=ok))
    for bad in ("M99", "X01", "M25"):
        with pytest.raises(DocumentError):
            calculate_line(Line("x", D("1"), D("100"), tax_percentage=D("0"), tax_exemption_code=bad))


def test_retencao_geral_e_nao_residentes():
    servico = [Line("Consultoria", D("1"), D("1000000"), is_service=True)]
    assert calculate_document(servico, withholding_rate=rates.WITHHOLDING_II_GENERAL).withholding == D("65000.00")
    assert calculate_document(servico, withholding_rate=rates.WITHHOLDING_II_NON_RESIDENT).withholding == D("150000.00")


def test_retencao_so_sobre_servicos():
    misto = [Line("Bens", D("1"), D("500000")), Line("Serviço", D("1"), D("500000"), is_service=True)]
    assert calculate_document(misto, withholding_rate=rates.WITHHOLDING_II_GENERAL).withholding == D("32500.00")
