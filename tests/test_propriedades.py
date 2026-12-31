"""Testes de propriedades: milhares de documentos aleatórios têm de respeitar as regras dos totais."""
from decimal import Decimal as D, ROUND_CEILING

from hypothesis import given, settings, strategies as st

from facturacao.tax import DocumentError, Line, calculate_document, calculate_line

money = st.decimals(min_value=D("0"), max_value=D("100000"), places=2)
qty = st.decimals(min_value=D("0.001"), max_value=D("1000"), places=3)
rate = st.sampled_from([D("14"), D("7"), D("5")])


@st.composite
def lines(draw):
    n = draw(st.integers(1, 6))
    out = []
    for _ in range(n):
        q, p = draw(qty), draw(money)
        disc = draw(st.decimals(min_value=D("0"), max_value=q * p, places=2)) if q * p >= D("0.01") else D("0")
        out.append(Line("x", q, p, "IVA", draw(rate), None, disc, draw(st.booleans())))
    return out


@settings(max_examples=400, deadline=None)
@given(lines())
def test_linha_imposto_por_excesso_e_total_coerente(ls):
    for l in ls:
        r = calculate_line(l)
        exacto = r.net * l.tax_percentage / 100
        assert r.tax >= exacto and r.tax - exacto < D("0.01")            # arredondado por excesso, no máximo 1 cêntimo
        assert r.gross == r.net + r.tax
        assert r.net == r.net.quantize(D("0.01")) and r.tax == r.tax.quantize(D("0.01"))
    t = calculate_document(ls)
    assert t.net_total == sum(r.net for r in t.lines) and t.tax_payable == sum(r.tax for r in t.lines)
    assert t.gross_total == t.net_total + t.tax_payable and t.amount_due == t.gross_total


@settings(max_examples=400, deadline=None)
@given(lines(), st.decimals(min_value=D("0"), max_value=D("500"), places=2), st.decimals(min_value=D("0"), max_value=D("25"), places=2))
def test_desconto_global_e_retencao_nunca_geram_valores_invalidos(ls, desc, ret):
    try:
        t = calculate_document(ls, ret, desc)
    except DocumentError:
        return                                                      # recusar é aceitável; produzir lixo não
    assert all(r.net >= 0 and r.tax >= 0 for r in t.lines)
    assert t.withholding >= 0 and t.amount_due == t.gross_total - t.withholding
    base = sum((l.quantity * l.unit_price - l.discount for l in ls), D("0"))
    # o desconto global foi todo repartido (a menos do arredondamento por linha, no máximo 1 cêntimo por linha)
    esperado = (base - desc)
    assert abs(sum((r.net for r in t.lines), D("0")) - esperado) <= D("0.01") * (len(ls) + 1)
