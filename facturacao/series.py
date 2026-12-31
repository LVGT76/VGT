"""Numeração sequencial de documentos por série.

O número é atribuído com um UPDATE atómico (current_number + 1 ... RETURNING).
Funciona em PostgreSQL e em SQLite >= 3.35, sem ler e escrever em dois passos,
por isso dois utilizadores nunca recebem o mesmo número.

REGRA ESSENCIAL: atribuir o número e gravar o documento têm de estar na MESMA
transacção. Se a gravação falhar, o número volta atrás com ela e não ficam
"buracos" na sequência.

Regras de séries confirmadas no DE 683/25 (serviço solicitarSerie):
- É o software que pede a criação da série à AGT (a AGT não escolhe o código).
- seriesCode: 3 a 60 caracteres alfanuméricos e tem de conter o ano (2 ou 4 dígitos).
- Entre 1 de Janeiro e 15 de Dezembro só se criam séries do ano do sistema;
  depois de 15 de Dezembro também do ano seguinte.
- firstDocumentNumber: normalmente 1.
"""
import re
from datetime import date

from sqlalchemy import text

# O DE 683/25 define o documentNo como: tipo, espaço, série, "/", número
# sequencial (minlength 8, maxlength 60), conforme o SAF-T (AO). Os zeros à
# esquerda não são exigidos nem proibidos; 0 desliga-os.
NUMBER_PADDING = 6

# Tipos de documento aceites em solicitarSerie (DE 683/25).
DOCUMENT_TYPES = {
    "FA", "FT", "FR", "FG", "AC", "AR", "TV", "RC", "RG", "RE", "ND", "NC",
    "AF", "RP", "RA", "CS", "LD",
}

# Documentos de trabalho (não fiscais, não vão para a AGT): orçamento, factura proforma, guia de transporte.
# POR CONFIRMAR: os códigos usados pela AGT para estes documentos no SAF-T (AO).
WORKING_TYPES = {"OR", "PP", "GT"}


class SeriesError(Exception):
    pass


def validate_series_code(series_code: str, year: int) -> None:
    if not 3 <= len(series_code) <= 60 or not re.fullmatch(r"[A-Za-z0-9]+", series_code):
        raise SeriesError("O código da série deve ter 3 a 60 caracteres alfanuméricos.")
    if str(year) not in series_code and str(year)[-2:] not in series_code:
        raise SeriesError("O código da série deve conter o ano (2 ou 4 dígitos).")


def allowed_series_years(today: date) -> set:
    """Anos para os quais a AGT aceita criar séries nesta data."""
    years = {today.year}
    if today > date(today.year, 12, 15):
        years.add(today.year + 1)
    return years


def validate_new_series(doc_type: str, series_code: str, year: int, today: date) -> None:
    if doc_type not in DOCUMENT_TYPES | WORKING_TYPES:
        raise SeriesError(f"Tipo de documento desconhecido: {doc_type}")
    validate_series_code(series_code, year)
    if year not in allowed_series_years(today):
        raise SeriesError(f"Ainda não é possível criar séries para {year} (só a partir de 16 de Dezembro).")


def format_document_no(doc_type: str, series_code: str, number: int, padding: int = NUMBER_PADDING) -> str:
    return f"{doc_type} {series_code}/{number:0{padding}d}" if padding else f"{doc_type} {series_code}/{number}"


def next_document_number(conn, company_id: int, doc_type: str, series_code: str) -> str:
    """Atribui o próximo número. Chamar dentro da transacção que grava o documento."""
    row = conn.execute(
        text(
            """
            UPDATE document_series
               SET current_number = current_number + 1
             WHERE company_id = :c AND document_type = :t AND series_code = :s AND active = 1
         RETURNING current_number
            """
        ),
        {"c": company_id, "t": doc_type, "s": series_code},
    ).fetchone()
    if row is None:
        raise SeriesError(f"Série não encontrada ou inactiva: {doc_type} {series_code}")
    return format_document_no(doc_type, series_code, row[0])
