"""Cálculo de impostos e totais de documentos de facturação.

Tudo em Decimal. Nunca usar float para dinheiro.

REGRA CONFIRMADA no Decreto Executivo 683/25, campo taxContribution (Anexo,
Diário da República de 22-08-2025, pág. 19173): o imposto de CADA LINHA é
"arredondado por excesso para o cêntimo seguinte" (23,144 -> 23,15;
0,001844 -> 0,01; 5,9999999 -> 6,00). A regra fica num único sítio
(TAX_ROUNDING). O arredondamento do valor líquido da linha não vem nesse
texto: usa-se o comercial habitual (NET_ROUNDING) e deve ser validado nos
testes de homologação da AGT.
"""
from dataclasses import dataclass
from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal
from typing import Optional

from . import rates

CENT = Decimal("0.01")

# Confirmado no DE 683/25: por excesso, linha a linha.
TAX_ROUNDING = ROUND_CEILING
NET_ROUNDING = ROUND_HALF_UP

TAX_TYPES = {"IVA", "IS", "IEC", "NS"}


class DocumentError(ValueError):
    """Dados do documento inválidos."""


def _d(value) -> Decimal:
    # str() evita os erros binários de float (0.1 + 0.2).
    return value if isinstance(value, Decimal) else Decimal(str(value))


def round_tax(value: Decimal, mode=None) -> Decimal:
    return value.quantize(CENT, rounding=mode or TAX_ROUNDING)


def round_net(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=NET_ROUNDING)


@dataclass
class Line:
    description: str
    quantity: Decimal
    unit_price: Decimal                 # sem IVA e sem desconto
    tax_type: str = "IVA"               # IVA, IS, IEC, NS
    tax_percentage: Decimal = Decimal("14")
    tax_exemption_code: Optional[str] = None   # obrigatório se taxa 0 ou NS
    discount: Decimal = Decimal("0")    # valor total de desconto da linha
    is_service: bool = False            # para retenção na fonte
    product_code: str = "0001"
    unit_of_measure: str = "UN"
    tax_code: Optional[str] = None      # NOR, INT, RED, ISE, OUT (por omissão: ver rates.py)
    tax_region: str = "AO"              # "AO-CAB" para Cabinda


@dataclass
class LineResult:
    line: Line
    net: Decimal
    tax: Decimal
    gross: Decimal


@dataclass
class Totals:
    lines: list
    net_total: Decimal
    tax_payable: Decimal
    gross_total: Decimal
    withholding: Decimal = Decimal("0.00")
    amount_due: Decimal = Decimal("0.00")


def calculate_line(line: Line) -> LineResult:
    qty, price = _d(line.quantity), _d(line.unit_price)
    discount, pct = _d(line.discount), _d(line.tax_percentage)
    if qty <= 0 or price < 0 or discount < 0:
        # Valores negativos não existem: correcções fazem-se com nota de crédito.
        raise DocumentError("Quantidade deve ser maior que zero; preço e desconto não podem ser negativos.")
    if line.tax_type not in TAX_TYPES:
        raise DocumentError(f"Tipo de imposto desconhecido: {line.tax_type}")
    if pct < 0:
        raise DocumentError("A taxa de imposto não pode ser negativa.")

    gross_before_discount = qty * price
    if discount > gross_before_discount:
        raise DocumentError("O desconto não pode ser superior ao valor da linha.")
    net = round_net(gross_before_discount - discount)       # desconto antes do imposto

    taxed = line.tax_type != "NS" and pct > 0
    if not taxed and not line.tax_exemption_code:
        raise DocumentError("Taxa 0 ou não sujeição exige o código/motivo de isenção.")
    if line.tax_type == "IVA":
        if taxed and not rates.is_valid_iva_rate(pct, line.tax_region):
            raise DocumentError(
                f"Taxa de IVA {pct}% inválida (14, 7, 5, ou 1 só em Cabinda, região AO-CAB)."
            )
        if not taxed and line.tax_exemption_code not in rates.IVA_EXEMPTION_CODES:
            raise DocumentError(f"Código de isenção de IVA desconhecido: {line.tax_exemption_code}")
    tax = round_tax(net * pct / Decimal("100")) if taxed else Decimal("0.00")
    return LineResult(line, net, tax, net + tax)


def calculate_document(lines, withholding_rate=Decimal("0"), global_discount=Decimal("0")) -> Totals:
    """Totais do documento = soma das linhas (cada linha com o seu imposto).

    withholding_rate: % de retenção na fonte, aplicada só às linhas de serviço.
    global_discount: valor de desconto global, repartido pelas linhas.
    """
    lines = list(lines)
    if not lines:
        raise DocumentError("O documento não tem linhas.")
    lines = _apply_global_discount(lines, _d(global_discount))
    results = [calculate_line(l) for l in lines]

    net_total = sum((r.net for r in results), Decimal("0.00"))
    tax_payable = sum((r.tax for r in results), Decimal("0.00"))
    gross_total = net_total + tax_payable

    withholding = Decimal("0.00")
    rate = _d(withholding_rate)
    if rate > 0:
        service_net = sum((r.net for r in results if r.line.is_service), Decimal("0.00"))
        withholding = round_net(service_net * rate / Decimal("100"))
    return Totals(results, net_total, tax_payable, gross_total, withholding, gross_total - withholding)


def _apply_global_discount(lines, discount: Decimal):
    """Reparte o desconto global proporcionalmente; o resto vai para a última linha,
    para a soma dos descontos ser exactamente o valor pedido."""
    if discount == 0:
        return lines
    if discount < 0:
        raise DocumentError("O desconto global não pode ser negativo.")
    bases = [_d(l.quantity) * _d(l.unit_price) - _d(l.discount) for l in lines]
    total = sum(bases, Decimal("0"))
    if discount > total:
        raise DocumentError("O desconto global não pode ser superior ao total.")
    out, given = [], Decimal("0.00")
    for i, (l, base) in enumerate(zip(lines, bases)):
        part = (discount - given) if i == len(lines) - 1 else (discount * base / total).quantize(CENT, ROUND_HALF_UP)
        given += part
        out.append(Line(**{**l.__dict__, "discount": _d(l.discount) + part}))
    return out
