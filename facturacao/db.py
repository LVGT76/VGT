"""Base de dados (SQLAlchemy Core). Corre em SQLite (desenvolvimento) e PostgreSQL.

`create_all` cria as tabelas e os triggers de imutabilidade nos dois motores.
`python -m facturacao.db` imprime o equivalente em SQL para PostgreSQL (schema.sql).
"""
from decimal import Decimal

from sqlalchemy import (BigInteger, Boolean, Column, ForeignKey, Integer, MetaData, Numeric, String, Table, Text,
                        UniqueConstraint, create_engine, event, text)
from sqlalchemy.types import TypeDecorator

metadata = MetaData()


class Money(TypeDecorator):
    """Decimal exacto: texto em SQLite (que não tem Decimal), NUMERIC no resto."""
    impl = String
    cache_ok = True

    def load_dialect_impl(self, dialect):
        return dialect.type_descriptor(String(40) if dialect.name == "sqlite" else Numeric(18, 4))

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        return str(Decimal(str(value))) if dialect.name == "sqlite" else Decimal(str(value))

    def process_result_value(self, value, dialect):
        return None if value is None else Decimal(str(value))


PK = dict(primary_key=True, autoincrement=True)

companies = Table("companies", metadata,
    Column("id", Integer, **PK),
    Column("tax_registration_number", String(15), nullable=False, unique=True),
    Column("name", String(200), nullable=False),
    Column("address", String(250), nullable=False),
    Column("city", String(50), nullable=False),
    Column("phone", String(20)), Column("email", String(200)),
    Column("postal_code", String(20)), Column("province", String(80)),
    Column("municipality", String(80)), Column("neighborhood", String(100)),
    Column("footer_note", String(400)),                     # rodapé dos documentos (IBAN, dados bancários)
    Column("logo", Text),                                  # data URL PNG/JPEG (máx. ~200 KB)
    Column("brand_color", String(7)),                      # #rrggbb para a impressão
    Column("allow_negative_stock", Integer, nullable=False, default=1, server_default="1"),
    Column("vat_regime", String(12), nullable=False, default="GERAL", server_default="GERAL"),   # GERAL, SIMPLIFICADO ou EXCLUSAO
    Column("created_at", String(25), nullable=False))

company_keys = Table("company_keys", metadata,
    Column("company_id", Integer, ForeignKey("companies.id"), primary_key=True),
    Column("key_version", Integer, nullable=False, default=1),
    Column("issuer_private_pem", Text, nullable=False),   # EM PRODUÇÃO: cifrar ou usar um cofre (KMS/HSM)
    Column("issuer_public_pem", Text, nullable=False))

users = Table("users", metadata,
    Column("id", Integer, **PK),
    Column("company_id", Integer, ForeignKey("companies.id"), nullable=False),
    Column("username", String(50), nullable=False, unique=True),
    Column("full_name", String(150), nullable=False),
    Column("password_hash", String(300), nullable=False),
    Column("role", String(20), nullable=False),            # admin | operator
    Column("active", Boolean, nullable=False, default=True))

sessions = Table("sessions", metadata,
    Column("token_hash", String(64), primary_key=True),
    Column("user_id", Integer, ForeignKey("users.id"), nullable=False),
    Column("created_at", String(25), nullable=False))

customers = Table("customers", metadata,
    Column("id", Integer, **PK),
    Column("company_id", Integer, ForeignKey("companies.id"), nullable=False),
    Column("tax_id", String(30), nullable=False),
    Column("name", String(200), nullable=False),
    Column("address", String(250)), Column("country", String(2), nullable=False, default="AO"),
    Column("email", String(150)), Column("active", Boolean, nullable=False, default=True),
    Column("city", String(80)), Column("postal_code", String(20)), Column("phone", String(30)),
    Column("province", String(80)), Column("municipality", String(80)), Column("neighborhood", String(100)),
    UniqueConstraint("company_id", "tax_id", "name"))

products = Table("products", metadata,
    Column("id", Integer, **PK),
    Column("company_id", Integer, ForeignKey("companies.id"), nullable=False),
    Column("code", String(60), nullable=False),
    Column("kind", String(1), nullable=False),              # P produto, S serviço
    Column("description", String(200), nullable=False),
    Column("unit", String(20), nullable=False, default="UN"),
    Column("price", Money, nullable=False),
    Column("tax_type", String(3), nullable=False, default="IVA"),
    Column("tax_percentage", Money, nullable=False),
    Column("tax_region", String(6), nullable=False, default="AO"),
    Column("tax_code", String(10)),
    Column("tax_exemption_code", String(5)),
    Column("active", Boolean, nullable=False, default=True),
    Column("track_stock", Integer, nullable=False, default=0, server_default="0"),
    Column("stock_min", Money, nullable=False, default=0, server_default="0"),
    Column("barcode", String(60)),
    Column("category", String(60)),
    Column("brand", String(60)),
    Column("cost_price", Money, nullable=False, default=0, server_default="0"),   # último custo de compra
    UniqueConstraint("company_id", "code"))

document_series = Table("document_series", metadata,
    Column("id", Integer, **PK),
    Column("company_id", Integer, ForeignKey("companies.id"), nullable=False),
    Column("document_type", String(5), nullable=False),
    Column("series_code", String(60), nullable=False),
    Column("series_year", Integer, nullable=False),
    Column("first_document_number", BigInteger, nullable=False, default=1),
    Column("current_number", BigInteger, nullable=False, default=0),
    Column("active", Integer, nullable=False, default=1),
    Column("agt_confirmed_at", String(25)),
    UniqueConstraint("company_id", "document_type", "series_code"))

documents = Table("documents", metadata,
    Column("id", Integer, **PK),
    Column("company_id", Integer, ForeignKey("companies.id"), nullable=False),
    Column("series_id", Integer, ForeignKey("document_series.id"), nullable=False),
    Column("document_no", String(60), nullable=False),
    Column("document_type", String(5), nullable=False),
    Column("status", String(1), nullable=False, default="N"),
    Column("in_contingency", Integer, nullable=False, default=0, server_default="0"),
    Column("payment_method", String(2)),                 # NU, TB, MB, CD, CC, CH, OU (factura-recibo e recibos)
    # Anulação no software (DP 71/25, art. 8.º n.º 8-9): só pode acontecer uma vez e não altera o documento
    Column("annulled_at", String(25)),
    Column("annulled_reason", String(200)),
    Column("annulled_by", Integer),
    Column("document_date", String(10), nullable=False),
    Column("system_entry_date", String(25), nullable=False),
    Column("reference_document_id", Integer, ForeignKey("documents.id")),
    Column("reason", String(200)),
    Column("payment_terms", String(40)),                   # ex.: «30 dias» (só facturas e notas de débito; não entra no hash)
    Column("due_date", String(10)),                        # data de vencimento (AAAA-MM-DD)
    Column("notes", String(300)),                          # observações impressas (não entram no hash nem no SAF-T)
    Column("customer_id", Integer),
    Column("customer_tax_id", String(30), nullable=False),
    Column("customer_name", String(200), nullable=False),
    Column("customer_address", String(250)),
    Column("customer_country", String(2), nullable=False),
    Column("net_total", Money, nullable=False),
    Column("tax_payable", Money, nullable=False),
    Column("gross_total", Money, nullable=False),
    Column("withholding_rate", Money, nullable=False, default=0),
    Column("withholding_total", Money, nullable=False, default=0),
    Column("previous_hash", Text),
    Column("hash", Text, nullable=False),
    Column("hash_control", String(4), nullable=False),
    Column("key_version", Integer, nullable=False),
    Column("jws_document_signature", Text, nullable=False),
    Column("payload_json", Text, nullable=False),           # documento tal como vai para a AGT
    Column("created_by", Integer, ForeignKey("users.id"), nullable=False),
    Column("created_at", String(25), nullable=False),
    # únicos campos que mudam depois de emitido:
    Column("agt_validation_status", String(20), nullable=False, default="PENDING"),
    Column("agt_submission_id", String(50)),
    Column("agt_validated_at", String(25)),
    UniqueConstraint("company_id", "document_no"))

document_lines = Table("document_lines", metadata,
    Column("id", Integer, **PK),
    Column("document_id", Integer, ForeignKey("documents.id"), nullable=False),
    Column("line_number", Integer, nullable=False),
    Column("product_code", String(60), nullable=False),
    Column("description", String(200), nullable=False),
    Column("quantity", Money, nullable=False),
    Column("unit", String(20), nullable=False),
    Column("unit_price", Money, nullable=False),
    Column("discount", Money, nullable=False),
    Column("net_amount", Money, nullable=False),
    Column("tax_type", String(3), nullable=False),
    Column("tax_code", String(10)),
    Column("tax_percentage", Money, nullable=False),
    Column("tax_region", String(6), nullable=False),
    Column("tax_contribution", Money, nullable=False),
    Column("tax_exemption_code", String(5)),
    Column("is_service", Boolean, nullable=False),
    Column("reference_line_id", Integer),
    UniqueConstraint("document_id", "line_number"))

document_prints = Table("document_prints", metadata,
    Column("id", Integer, **PK),
    Column("document_id", Integer, ForeignKey("documents.id"), nullable=False),
    Column("user_id", Integer, nullable=False),
    Column("printed_at", String(25), nullable=False))

# Movimentos de stock: só se acrescentam (a quantidade em mão é a soma). Os documentos fiscais não são tocados.
stock_movements = Table("stock_movements", metadata,
    Column("id", Integer, **PK),
    Column("company_id", Integer, ForeignKey("companies.id"), nullable=False),
    Column("product_id", Integer, ForeignKey("products.id"), nullable=False),
    Column("quantity", Money, nullable=False),             # + entra, − sai
    Column("kind", String(10), nullable=False),            # IN, OUT, ADJ, SALE, RETURN, VOID, BUY
    Column("document_id", Integer), Column("note", String(200)),
    Column("user_id", Integer, nullable=False), Column("created_at", String(25), nullable=False))

cash_sessions = Table("cash_sessions", metadata,
    Column("id", Integer, **PK),
    Column("company_id", Integer, ForeignKey("companies.id"), nullable=False),
    Column("user_id", Integer, ForeignKey("users.id"), nullable=False),
    Column("opened_at", String(25), nullable=False), Column("opening_float", Money, nullable=False),
    Column("closed_at", String(25)), Column("counted_cash", Money), Column("expected_cash", Money),
    Column("note", String(200)),
    # a sessão cobre os documentos com id > start_doc_id (e <= end_doc_id depois de fechada): não depende do relógio
    Column("start_doc_id", Integer, nullable=False, default=0, server_default="0"), Column("end_doc_id", Integer))

# devoluções ao cliente por nota de crédito (para o fecho de caixa); o documento fiscal é a própria NC
cash_refunds = Table("cash_refunds", metadata,
    Column("id", Integer, **PK),
    Column("company_id", Integer, ForeignKey("companies.id"), nullable=False),
    Column("document_id", Integer, ForeignKey("documents.id"), nullable=False),
    Column("user_id", Integer, nullable=False), Column("method", String(2), nullable=False),
    Column("amount", Money, nullable=False), Column("created_at", String(25), nullable=False))

# dados bancários da empresa (impressos nos documentos A4)
bank_accounts = Table("bank_accounts", metadata,
    Column("id", Integer, **PK),
    Column("company_id", Integer, ForeignKey("companies.id"), nullable=False),
    Column("bank", String(80), nullable=False), Column("account_no", String(40)), Column("iban", String(40)),
    Column("active", Boolean, nullable=False, default=True))

# avenças: modelos de facturas que se repetem (a emissão é sempre confirmada por uma pessoa)
subscriptions = Table("subscriptions", metadata,
    Column("id", Integer, **PK),
    Column("company_id", Integer, ForeignKey("companies.id"), nullable=False),
    Column("customer_id", Integer, ForeignKey("customers.id"), nullable=False),
    Column("title", String(120), nullable=False),
    Column("every_months", Integer, nullable=False, default=1),
    Column("day_of_month", Integer, nullable=False, default=1),
    Column("next_date", String(10), nullable=False),
    Column("end_date", String(10)),
    Column("payment_days", Integer),
    Column("withholding_rate", Numeric(5, 2), nullable=False, default=0),
    Column("notes", String(200)),
    Column("active", Boolean, nullable=False, default=True),
    Column("last_document_id", Integer),
    Column("created_by", Integer),
    Column("created_at", String(40)))

subscription_items = Table("subscription_items", metadata,
    Column("id", Integer, **PK),
    Column("subscription_id", Integer, ForeignKey("subscriptions.id"), nullable=False),
    Column("product_id", Integer, ForeignKey("products.id"), nullable=False),
    Column("quantity", Numeric(14, 3), nullable=False),
    Column("unit_price", Numeric(14, 2)),
    Column("discount", Numeric(5, 2)))

# compras: registo interno (não entra no SAF-T de facturação)
suppliers = Table("suppliers", metadata,
    Column("id", Integer, **PK),
    Column("company_id", Integer, ForeignKey("companies.id"), nullable=False),
    Column("name", String(150), nullable=False), Column("tax_id", String(30)), Column("address", String(200)),
    Column("phone", String(30)), Column("email", String(120)),
    Column("active", Boolean, nullable=False, default=True))

purchases = Table("purchases", metadata,
    Column("id", Integer, **PK),
    Column("company_id", Integer, ForeignKey("companies.id"), nullable=False),
    Column("supplier_id", Integer, ForeignKey("suppliers.id"), nullable=False),
    Column("supplier_ref", String(60)), Column("purchase_date", String(10), nullable=False), Column("note", String(200)),
    Column("total", Money, nullable=False), Column("created_by", Integer, nullable=False), Column("created_at", String(25), nullable=False))

purchase_lines = Table("purchase_lines", metadata,
    Column("id", Integer, **PK),
    Column("purchase_id", Integer, ForeignKey("purchases.id"), nullable=False),
    Column("product_id", Integer, ForeignKey("products.id"), nullable=False),
    Column("quantity", Money, nullable=False), Column("unit_cost", Money, nullable=False))

drafts = Table("drafts", metadata,
    Column("id", Integer, **PK),
    Column("company_id", Integer, ForeignKey("companies.id"), nullable=False),
    Column("user_id", Integer, ForeignKey("users.id"), nullable=False),
    Column("title", String(100), nullable=False), Column("payload", Text, nullable=False),
    Column("updated_at", String(25), nullable=False))

audit_logs = Table("audit_logs", metadata,
    Column("id", Integer, **PK),
    Column("company_id", Integer), Column("user_id", Integer),
    Column("action", String(50), nullable=False),
    Column("entity_type", String(30)), Column("entity_id", Integer),
    Column("detail", Text), Column("created_at", String(25), nullable=False))

company_state = Table("company_state", metadata,
    Column("company_id", Integer, ForeignKey("companies.id"), primary_key=True),
    Column("contingency_since", String(25)),            # preenchido enquanto estiver em contingência
    Column("contingency_notified_at", String(25)),      # aviso à AGT (DP 71/25, art. 18.º n.º 4)
    Column("last_agt_communication", String(25)))       # para o bloqueio aos 60 dias (art. 17.º n.º 5)

agt_submissions = Table("agt_submissions", metadata,
    Column("id", Integer, **PK),
    Column("company_id", Integer, ForeignKey("companies.id"), nullable=False),
    Column("submission_guid", String(40), nullable=False),
    Column("request_id", String(30)),
    Column("submitted_at", String(25), nullable=False),
    Column("number_of_entries", Integer, nullable=False),
    Column("status", String(20), nullable=False),        # SENT | ERROR | DONE
    Column("response_text", Text))

_FISCAL_COLUMNS = ("company_id, series_id, document_no, document_type, status, in_contingency, payment_method, document_date, system_entry_date, "
                   "reference_document_id, reason, customer_id, customer_tax_id, customer_name, customer_address, "
                   "customer_country, net_total, tax_payable, gross_total, withholding_rate, withholding_total, "
                   "previous_hash, hash, hash_control, key_version, jws_document_signature, payload_json, created_by, created_at")

_SQLITE_TRIGGERS = [
    f"CREATE TRIGGER IF NOT EXISTS documents_no_update BEFORE UPDATE OF {_FISCAL_COLUMNS} ON documents "
    "BEGIN SELECT RAISE(ABORT, 'Documento emitido não pode ser alterado'); END",
    "CREATE TRIGGER IF NOT EXISTS documents_annul_once BEFORE UPDATE OF annulled_at, annulled_reason, annulled_by ON documents "
    "WHEN OLD.annulled_at IS NOT NULL BEGIN SELECT RAISE(ABORT, 'Documento já anulado'); END",
    "CREATE TRIGGER IF NOT EXISTS documents_no_delete BEFORE DELETE ON documents "
    "BEGIN SELECT RAISE(ABORT, 'Documentos não podem ser apagados'); END",
    "CREATE TRIGGER IF NOT EXISTS lines_no_update BEFORE UPDATE ON document_lines "
    "BEGIN SELECT RAISE(ABORT, 'Linhas de documento são imutáveis'); END",
    "CREATE TRIGGER IF NOT EXISTS lines_no_delete BEFORE DELETE ON document_lines "
    "BEGIN SELECT RAISE(ABORT, 'Linhas de documento não podem ser apagadas'); END",
    "CREATE TRIGGER IF NOT EXISTS audit_no_update BEFORE UPDATE ON audit_logs "
    "BEGIN SELECT RAISE(ABORT, 'Registo de auditoria é imutável'); END",
    "CREATE TRIGGER IF NOT EXISTS audit_no_delete BEFORE DELETE ON audit_logs "
    "BEGIN SELECT RAISE(ABORT, 'Registo de auditoria não pode ser apagado'); END",
    "CREATE TRIGGER IF NOT EXISTS stock_mov_no_update BEFORE UPDATE ON stock_movements "
    "BEGIN SELECT RAISE(ABORT, 'Movimentos de stock são imutáveis: corrija com um novo ajuste'); END",
    "CREATE TRIGGER IF NOT EXISTS stock_mov_no_delete BEFORE DELETE ON stock_movements "
    "BEGIN SELECT RAISE(ABORT, 'Movimentos de stock não podem ser apagados'); END",
    "CREATE TRIGGER IF NOT EXISTS cash_refunds_no_update BEFORE UPDATE ON cash_refunds "
    "BEGIN SELECT RAISE(ABORT, 'Devoluções registadas são imutáveis'); END",
    "CREATE TRIGGER IF NOT EXISTS cash_refunds_no_delete BEFORE DELETE ON cash_refunds "
    "BEGIN SELECT RAISE(ABORT, 'Devoluções registadas não podem ser apagadas'); END",
]


# Em PostgreSQL: documentos só mudam nos campos de estado da AGT e na anulação (uma vez); o resto é imutável.
_PG_TRIGGERS = [
    """CREATE OR REPLACE FUNCTION forbid_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'Registo fiscal imutável: use nota de crédito para corrigir (%).', TG_TABLE_NAME;
END $$""",
    """CREATE OR REPLACE FUNCTION documents_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'Documentos não podem ser apagados.';
    END IF;
    IF OLD.annulled_at IS NOT NULL AND (NEW.annulled_at, NEW.annulled_reason, NEW.annulled_by)
       IS DISTINCT FROM (OLD.annulled_at, OLD.annulled_reason, OLD.annulled_by) THEN
        RAISE EXCEPTION 'Documento já anulado.';
    END IF;
    IF (to_jsonb(NEW) - 'agt_submission_id' - 'agt_validation_status' - 'agt_validated_at'
                      - 'annulled_at' - 'annulled_reason' - 'annulled_by')
       IS DISTINCT FROM
       (to_jsonb(OLD) - 'agt_submission_id' - 'agt_validation_status' - 'agt_validated_at'
                      - 'annulled_at' - 'annulled_reason' - 'annulled_by') THEN
        RAISE EXCEPTION 'Documento emitido não pode ser alterado.';
    END IF;
    RETURN NEW;
END $$""",
    "DROP TRIGGER IF EXISTS documents_immutable ON documents",
    "CREATE TRIGGER documents_immutable BEFORE UPDATE OR DELETE ON documents FOR EACH ROW EXECUTE FUNCTION documents_guard()",
    "DROP TRIGGER IF EXISTS lines_immutable ON document_lines",
    "CREATE TRIGGER lines_immutable BEFORE UPDATE OR DELETE ON document_lines FOR EACH ROW EXECUTE FUNCTION forbid_change()",
    "DROP TRIGGER IF EXISTS audit_immutable ON audit_logs",
    "CREATE TRIGGER audit_immutable BEFORE UPDATE OR DELETE ON audit_logs FOR EACH ROW EXECUTE FUNCTION forbid_change()",
    "DROP TRIGGER IF EXISTS stock_mov_immutable ON stock_movements",
    "CREATE TRIGGER stock_mov_immutable BEFORE UPDATE OR DELETE ON stock_movements FOR EACH ROW EXECUTE FUNCTION forbid_change()",
    "DROP TRIGGER IF EXISTS cash_refunds_immutable ON cash_refunds",
    "CREATE TRIGGER cash_refunds_immutable BEFORE UPDATE OR DELETE ON cash_refunds FOR EACH ROW EXECUTE FUNCTION forbid_change()",
]


def make_engine(url: str):
    kwargs = {}
    if url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False}
        if ":memory:" in url or url == "sqlite://":
            from sqlalchemy.pool import StaticPool
            kwargs["poolclass"] = StaticPool
    engine = create_engine(url, **kwargs)
    if url.startswith("sqlite"):
        @event.listens_for(engine, "connect")
        def _fk(dbapi_conn, _):
            dbapi_conn.execute("PRAGMA foreign_keys=ON")
    return engine


def _ensure_columns(engine):
    """Acrescenta colunas novas a bases já existentes (não há ferramenta de migrações: só colunas anuláveis ou com valor por omissão)."""
    from sqlalchemy import inspect
    insp = inspect(engine)
    with engine.begin() as c:
        for table in metadata.sorted_tables:
            have = {col["name"] for col in insp.get_columns(table.name)}
            for col in table.columns:
                if col.name in have:
                    continue
                ddl = f'ALTER TABLE {table.name} ADD COLUMN {col.name} {col.type.compile(dialect=engine.dialect)}'
                if col.server_default is not None:
                    arg = str(col.server_default.arg)
                    ddl += f" DEFAULT {arg if arg.lstrip('-').replace('.', '', 1).isdigit() else repr(arg)}"
                if not col.nullable and col.server_default is None:
                    raise RuntimeError(f"Coluna nova obrigatória sem valor por omissão: {table.name}.{col.name}")
                c.execute(text(ddl))


def create_all(engine):
    metadata.create_all(engine)
    _ensure_columns(engine)
    if engine.dialect.name == "postgresql":
        with engine.begin() as c:
            c.execute(text("SELECT pg_advisory_xact_lock(727274)"))     # vários processos a arrancar ao mesmo tempo
            for sql in _PG_TRIGGERS:
                c.execute(text(sql))
    if engine.dialect.name == "sqlite":
        with engine.begin() as c:
            c.execute(text("DROP TRIGGER IF EXISTS documents_no_update"))
            for sql in _SQLITE_TRIGGERS:
                c.execute(text(sql))


def postgres_sql() -> str:
    """DDL completo para PostgreSQL (tabelas, índices e triggers). Usado para gerar o schema.sql."""
    from sqlalchemy.dialects import postgresql
    from sqlalchemy.schema import CreateIndex, CreateTable
    d = postgresql.dialect()
    out = ["-- Gerado por:  python -m facturacao.db > schema.sql   (não editar à mão)\n"]
    for t in metadata.sorted_tables:
        out.append(str(CreateTable(t).compile(dialect=d)).strip() + ";\n")
        for ix in t.indexes:
            out.append(str(CreateIndex(ix).compile(dialect=d)).strip() + ";\n")
    out += [sql.strip() + ";\n" for sql in _PG_TRIGGERS]
    return "\n".join(out)


if __name__ == "__main__":
    print(postgres_sql())
