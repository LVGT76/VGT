"""Importação de clientes e produtos a partir de .xlsx ou .csv.

Cada linha é validada pelas mesmas funções do serviço; as que falham ficam
na lista de erros (com o número da linha) e as restantes são importadas.
"""
import csv
import io
import unicodedata
from decimal import Decimal as D, InvalidOperation

from . import service

CUSTOMER_COLS = {"nome": "name", "nif": "tax_id", "morada": "address", "cidade": "city", "codigo_postal": "postal_code",
                 "telefone": "phone", "email": "email"}
PRODUCT_COLS = {"codigo": "code", "descricao": "description", "preco": "price", "tipo": "kind", "unidade": "unit",
                "iva": "tax_percentage"}
TEMPLATES = {"clientes": list(CUSTOMER_COLS), "produtos": list(PRODUCT_COLS)}
EXAMPLES = {"clientes": ["Cliente Exemplo, Lda", "5000000000", "Rua 1", "Luanda", "", "923000000", "geral@exemplo.ao"],
            "produtos": ["P001", "Arroz 25kg", "35000", "P", "UN", "14"]}
MAX_ROWS = 5000


class ImportError_(Exception):
    pass


def _norm(h):
    h = unicodedata.normalize("NFKD", str(h or "")).encode("ascii", "ignore").decode().strip().lower()
    return h.replace(" ", "_").replace("ç", "c")


def read_rows(filename, data: bytes):
    """Devolve lista de linhas (listas de texto), cabeçalho incluído."""
    name = filename.lower()
    if name.endswith(".xlsx"):
        from openpyxl import load_workbook
        try:
            ws = load_workbook(io.BytesIO(data), read_only=True, data_only=True).active
        except Exception:
            raise ImportError_("Não foi possível abrir o ficheiro Excel.")
        rows = [["" if c is None else (str(c) if not isinstance(c, float) or c != int(c) else str(int(c))) for c in r]
                for r in ws.iter_rows(values_only=True)]
    elif name.endswith(".csv"):
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = data.decode("latin-1")
        dialect = ";" if text.split("\n", 1)[0].count(";") >= text.split("\n", 1)[0].count(",") else ","
        rows = [r for r in csv.reader(io.StringIO(text), delimiter=dialect)]
    else:
        raise ImportError_("Use um ficheiro .xlsx ou .csv.")
    # as linhas em branco ficam como None para os números de linha dos erros serem os do ficheiro
    rows = [r if any(str(c).strip() for c in r) else None for r in rows]
    if len(rows) > MAX_ROWS + 1:
        raise ImportError_(f"Máximo de {MAX_ROWS} linhas por importação.")
    return rows


def template_csv(kind):
    out = io.StringIO()
    w = csv.writer(out, delimiter=";")
    w.writerow(TEMPLATES[kind])
    w.writerow(EXAMPLES[kind])
    return ("\ufeff" + out.getvalue()).encode("utf-8")


def _dicts(rows, cols):
    if not rows or rows[0] is None:
        raise ImportError_("O ficheiro está vazio.")
    head = [_norm(h) for h in rows[0]]
    missing = [c for c in cols if c in ("nome", "codigo", "descricao", "preco") and c not in head]
    if missing:
        raise ImportError_("Faltam colunas obrigatórias: " + ", ".join(missing) + ". Descarregue o modelo.")
    for i, r in enumerate(rows[1:], start=2):
        if r is None:
            continue
        yield i, {cols[h]: (r[j].strip() if j < len(r) else "") for j, h in enumerate(head) if h in cols}


def import_customers(conn, company_id, user_id, rows):
    done, errors = 0, []
    existing = {r[0] for r in conn.execute(service.select(service.db.customers.c.tax_id).where(
        service.db.customers.c.company_id == company_id))}
    for i, d in _dicts(rows, CUSTOMER_COLS):
        nif = d.get("tax_id") or "999999999"
        if nif != "999999999" and nif in existing:
            errors.append({"row": i, "error": f"NIF {nif} já existe (ignorado)."})
            continue
        try:
            service.create_customer(conn, company_id, user_id, d.get("name", ""), nif, d.get("address") or None,
                                    email=d.get("email") or None, city=d.get("city") or None,
                                    postal_code=d.get("postal_code") or None, phone=d.get("phone") or None)
            existing.add(nif)
            done += 1
        except service.ServiceError as e:
            errors.append({"row": i, "error": str(e)})
    service.audit(conn, company_id, user_id, "IMPORT_CUSTOMERS", detail={"imported": done, "errors": len(errors)})
    return {"imported": done, "errors": errors}


def import_products(conn, company_id, user_id, rows):
    done, errors = 0, []
    for i, d in _dicts(rows, PRODUCT_COLS):
        try:
            if not d.get("code") or not d.get("description"):
                raise service.ServiceError("Código e descrição são obrigatórios.")
            try:
                price = D(d.get("price", "").replace(" ", "").replace(",", "."))
                pct = D((d.get("tax_percentage") or "14").replace("%", "").replace(",", "."))
            except InvalidOperation:
                raise service.ServiceError("Preço ou IVA inválido.")
            kind = (d.get("kind") or "P").upper()[:1]
            # cada linha numa sub-transacção: um erro não estraga as outras
            with conn.begin_nested():
                service.create_product(conn, company_id, user_id, d["code"], d["description"], price, kind=kind,
                                       unit=d.get("unit") or "UN", tax_percentage=pct)
            done += 1
        except service.ServiceError as e:
            errors.append({"row": i, "error": str(e)})
    service.audit(conn, company_id, user_id, "IMPORT_PRODUCTS", detail={"imported": done, "errors": len(errors)})
    return {"imported": done, "errors": errors}
