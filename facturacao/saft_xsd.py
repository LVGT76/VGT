"""Validação do SAF-T contra o XSD de Angola (versão 1.01_01).

O XSD vem do repositório público da ASSOFT (licença MIT), que o descreve como o XSD oficial do Governo de Angola.
NÃO foi obtido directamente da AGT: confirmar na AGT que é a versão em vigor antes de submeter.
"""
from pathlib import Path

XSD_PATH = Path(__file__).parent / "schemas" / "SAFTAO1.01_01.xsd"
_schema = None


def validate(xml_bytes: bytes) -> dict:
    global _schema
    try:
        from lxml import etree
    except ImportError:
        return {"ok": None, "errors": ["Biblioteca lxml não instalada: não foi possível validar."], "schema": "1.01_01"}
    if _schema is None:
        _schema = etree.XMLSchema(etree.parse(str(XSD_PATH)))
    try:
        doc = etree.fromstring(xml_bytes)
    except etree.XMLSyntaxError as e:
        return {"ok": False, "errors": [f"XML mal formado: {e}"], "schema": "1.01_01"}
    ok = _schema.validate(doc)
    errs = [f"linha {e.line}: {e.message}" for e in _schema.error_log][:50]
    return {"ok": bool(ok), "errors": errs, "schema": "1.01_01"}
