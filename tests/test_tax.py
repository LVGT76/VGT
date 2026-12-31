from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal as D

import pytest

from facturacao import tax
from facturacao.tax import DocumentError, Line, calculate_document, calculate_line, round_tax


def test_exemplo_do_plano():
    t = calculate_document([
        Line("Arroz 25kg", D("10"), D("8500")),
        Line("Transporte", D("1"), D("15000"), is_service=True),
    ])
    assert (t.net_total, t.tax_payable, t.gross_total) == (D("100000.00"), D("14000.00"), D("114000.00"))


def test_caso_do_prototipo_com_retencao():
    t = calculate_document([Line("Serviço", D("2"), D("100000"), is_service=True)], withholding_rate=D("6.5"))
    assert t.gross_total == D("228000.00")
    assert t.withholding == D("13000.00")
    assert t.amount_due == D("215000.00")


@pytest.mark.parametrize("raw,ceiling,half_up", [
    ("23.144", "23.15", "23.14"),
    ("0.001844", "0.01", "0.00"),
    ("5.9999999", "6.00", "6.00"),
    ("23.145", "23.15", "23.15"),
])
def test_modos_de_arredondamento(raw, ceiling, half_up):
    assert round_tax(D(raw), ROUND_CEILING) == D(ceiling)
    assert round_tax(D(raw), ROUND_HALF_UP) == D(half_up)


def test_arredondamento_configuravel(monkeypatch):
    # 1,05 * 14% = 0,147 -> excesso 0,15 ; comercial 0,15 ; 1,01*14% = 0,1414
    l = Line("x", D("1"), D("1.01"))
    monkeypatch.setattr(tax, "TAX_ROUNDING", ROUND_CEILING)
    assert calculate_line(l).tax == D("0.15")
    monkeypatch.setattr(tax, "TAX_ROUNDING", ROUND_HALF_UP)
    assert calculate_line(l).tax == D("0.14")


def test_desconto_aplicado_antes_do_imposto():
    r = calculate_line(Line("x", D("2"), D("1000"), discount=D("500")))
    assert (r.net, r.tax, r.gross) == (D("1500.00"), D("210.00"), D("1710.00"))


def test_isencao_exige_codigo():
    with pytest.raises(DocumentError):
        calculate_line(Line("x", D("1"), D("100"), tax_percentage=D("0")))
    r = calculate_line(Line("x", D("1"), D("100"), tax_percentage=D("0"), tax_exemption_code="M00"))
    assert r.tax == D("0.00")


def test_nao_sujeicao_nao_tem_imposto():
    r = calculate_line(Line("x", D("1"), D("100"), tax_type="NS", tax_exemption_code="M99"))
    assert r.tax == D("0.00") and r.gross == D("100.00")


@pytest.mark.parametrize("kw", [dict(quantity=D("0")), dict(quantity=D("-1")), dict(unit_price=D("-5")), dict(discount=D("-1")), dict(discount=D("999"))])
def test_valores_invalidos(kw):
    base = dict(description="x", quantity=D("1"), unit_price=D("100"))
    base.update(kw)
    with pytest.raises(DocumentError):
        calculate_line(Line(**base))


def test_documento_vazio():
    with pytest.raises(DocumentError):
        calculate_document([])


def test_desconto_global_soma_exacta():
    lines = [Line("a", D("1"), D("100")), Line("b", D("1"), D("100")), Line("c", D("1"), D("100"))]
    t = calculate_document(lines, global_discount=D("10"))
    assert sum((r.line.discount for r in t.lines), D("0")) == D("10.00")
    assert t.net_total == D("290.00")


def test_aceita_float_sem_erro_binario():
    r = calculate_line(Line("x", 3, 0.1))     # 3 * 0.1 = 0.30000000000000004 em float
    assert r.net == D("0.30")
