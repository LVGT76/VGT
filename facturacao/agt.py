"""Pequenas regras da comunicação com a AGT (DE 683/25, Anexo III)."""
from urllib.parse import quote

MAX_DOCUMENTS_PER_CALL = 30   # registarFactura: "Prevê-se um máximo de 30 facturas"

# Especificação do QR Code (Anexo III): QR Code Model 2, versão 4 (33x33),
# correcção de erros M (15%), modo Byte, UTF-8, PNG 350x350 px.
QR_BASE_URL = "https://portaldocontribuinte.minfin.gov.ao/consultar-fe?documentNo="
QR_SPEC = {"model": 2, "version": 4, "error_correction": "M", "mode": "byte",
           "encoding": "utf-8", "png_size_px": 350}


def qr_url(document_no: str) -> str:
    """URL a codificar no QR Code. Cada espaço do documentNo passa a %20.

    O sufixo documentNo= aparece na especificação como "?documentNo": confirmar
    o nome exacto do parâmetro no ambiente de homologação.
    """
    return QR_BASE_URL + quote(document_no, safe="/")


def batches(documents, size: int = MAX_DOCUMENTS_PER_CALL):
    """Divide a lista de documentos em chamadas de, no máximo, 30."""
    docs = list(documents)
    for i in range(0, len(docs), size):
        yield docs[i:i + size]
