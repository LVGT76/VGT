"""Taxas de IVA, retenção na fonte e códigos de isenção.

Taxas de IVA (indicadas pelo utilizador a partir do Código do IVA):
- 14% taxa geral (importações, transmissões de bens e prestações de serviços)
- 7%  regime simplificado e serviços de hotelaria e restauração
- 5%  bens alimentares de amplo consumo e insumos agrícolas (anexos I e II)
- 1%  regime especial da Província de Cabinda (bens do anexo III pagam a taxa geral)

Os códigos de isenção vêm da Tabela 4 do Anexo do DE 683/25. A tabela foi
lida por OCR de um PDF digitalizado: conferir com o original antes de produção.
"""
from decimal import Decimal as D

GENERAL, REDUCED_7, REDUCED_5, CABINDA = D("14"), D("7"), D("5"), D("1")
IVA_RATES = {GENERAL, REDUCED_7, REDUCED_5, CABINDA}
CABINDA_REGION = "AO-CAB"          # taxCountryRegion para Cabinda (DE 683/25)

# A CONFIRMAR em homologação: o DE 683/25 lista os códigos NOR, INT, RED, ISE e
# OUT mas não diz a que taxa corresponde cada um. Este é o mapeamento mais natural.
RATE_TAX_CODE = {GENERAL: "NOR", REDUCED_7: "INT", REDUCED_5: "RED", CABINDA: "OUT"}

# Retenção na fonte de Imposto Industrial sobre prestações de serviços.
WITHHOLDING_II_GENERAL = D("6.5")
WITHHOLDING_II_NON_RESIDENT = D("15")   # certos serviços de entidades sem sede nem estabelecimento estável em Angola

# Tabela 4: menções de isenção ou não liquidação de IVA.
IVA_EXEMPTION_CODES = (
    {f"M{n}" for n in range(10, 25)}          # art. 12.º n.º 1 do CIVA
    | {f"M{n}" for n in range(30, 39)}        # art. 15.º
    | {f"M{n}" for n in range(80, 87)}        # art. 14.º (importações)
    | {f"M{n}" for n in range(90, 94)}        # art. 16.º (regimes aduaneiros)
    | {"M00", "M02", "M04"}                   # simplificado, não sujeição, exclusão
)

IVA_EXEMPTION_TEXT = {
    "M00": "IVA - Regime Simplificado",
    "M02": "Transmissão de bens e serviço não sujeita",
    "M04": "IVA - Regime de Exclusão",
}


# Regimes de IVA da empresa (Código do IVA, Lei 14/23). Fora do regime geral os documentos saem sem IVA
# liquidado, com o código de isenção do regime e a menção obrigatória (arts. 64.º n.º 4 e 69.º-B n.º 2).
VAT_REGIMES = {"GERAL": "Regime geral", "SIMPLIFICADO": "Regime simplificado", "EXCLUSAO": "Regime de exclusão"}
REGIME_CODE = {"SIMPLIFICADO": "M00", "EXCLUSAO": "M04"}
REGIME_MENTION = {"M00": "IVA — Regime Simplificado", "M04": "IVA — Regime de Exclusão"}


def regime_mention(lines) -> str:
    """Menção de regime a imprimir, deduzida das linhas do próprio documento (por isso não muda se a empresa mudar de regime depois)."""
    for l in lines or []:
        code = l["tax_exemption_code"] if not hasattr(l, "tax_exemption_code") else l.tax_exemption_code
        if code in REGIME_MENTION:
            return REGIME_MENTION[code]
    return ""


def is_valid_iva_rate(pct, region: str = "AO") -> bool:
    pct = D(str(pct))
    if pct == CABINDA:
        return region == CABINDA_REGION
    return pct in IVA_RATES


def default_tax_code(pct) -> str:
    pct = D(str(pct))
    return RATE_TAX_CODE.get(pct, "OUT") if pct > 0 else "ISE"
