"""Valor por extenso em Kwanzas («Cento e Seis Mil e Novecentos e Noventa Kwanzas»). Vai até 999 999 999 999,99."""
from decimal import Decimal as D, ROUND_HALF_UP

_U = ["", "Um", "Dois", "Três", "Quatro", "Cinco", "Seis", "Sete", "Oito", "Nove", "Dez", "Onze", "Doze", "Treze",
      "Catorze", "Quinze", "Dezasseis", "Dezassete", "Dezoito", "Dezanove"]
_D = ["", "", "Vinte", "Trinta", "Quarenta", "Cinquenta", "Sessenta", "Setenta", "Oitenta", "Noventa"]
_C = ["", "Cento", "Duzentos", "Trezentos", "Quatrocentos", "Quinhentos", "Seiscentos", "Setecentos", "Oitocentos", "Novecentos"]


def _ate_999(n: int) -> str:
    if n == 100:
        return "Cem"
    parts = []
    if n >= 100:
        parts.append(_C[n // 100])
        n %= 100
    if n:
        parts.append(_U[n] if n < 20 else _D[n // 10] + (" e " + _U[n % 10] if n % 10 else ""))
    return " e ".join(parts)


def _numero(n: int) -> str:
    """0 < n < 10**9 por extenso, com «e» entre grupos."""
    milhoes, resto = divmod(n, 10**6)
    mil, unidades = divmod(resto, 1000)
    grupos = []
    if milhoes:
        grupos.append(_ate_999(milhoes) + (" Milhão" if milhoes == 1 else " Milhões"))
    if mil:
        grupos.append("Mil" if mil == 1 else _ate_999(mil) + " Mil")
    if unidades:
        grupos.append(_ate_999(unidades))
    return " e ".join(grupos)


def kwanzas_por_extenso(valor) -> str:
    v = D(str(valor)).quantize(D("0.01"), rounding=ROUND_HALF_UP)
    if v < 0 or v >= D(10**9):
        raise ValueError("Valor fora do intervalo suportado.")
    kz, cent = divmod(int(v * 100), 100)
    if kz == 0 and cent == 0:
        return "Zero Kwanzas"
    out = ""
    if kz:
        out = _numero(kz) + (" de" if kz % 10**6 == 0 else "") + (" Kwanza" if kz == 1 else " Kwanzas")
    if cent:
        c = _numero(cent) + (" Cêntimo" if cent == 1 else " Cêntimos")
        out = (out + " e " + c) if out else c
    return out
