-- Gerado por:  python -m facturacao.db > schema.sql   (não editar à mão)

CREATE TABLE audit_logs (
	id SERIAL NOT NULL, 
	company_id INTEGER, 
	user_id INTEGER, 
	action VARCHAR(50) NOT NULL, 
	entity_type VARCHAR(30), 
	entity_id INTEGER, 
	detail TEXT, 
	created_at VARCHAR(25) NOT NULL, 
	PRIMARY KEY (id)
);

CREATE TABLE companies (
	id SERIAL NOT NULL, 
	tax_registration_number VARCHAR(15) NOT NULL, 
	name VARCHAR(200) NOT NULL, 
	address VARCHAR(250) NOT NULL, 
	city VARCHAR(50) NOT NULL, 
	phone VARCHAR(20), 
	email VARCHAR(200), 
	postal_code VARCHAR(20), 
	province VARCHAR(80), 
	municipality VARCHAR(80), 
	neighborhood VARCHAR(100), 
	footer_note VARCHAR(400), 
	logo TEXT, 
	brand_color VARCHAR(7), 
	allow_negative_stock INTEGER DEFAULT '1' NOT NULL, 
	created_at VARCHAR(25) NOT NULL, 
	PRIMARY KEY (id), 
	UNIQUE (tax_registration_number)
);

CREATE TABLE agt_submissions (
	id SERIAL NOT NULL, 
	company_id INTEGER NOT NULL, 
	submission_guid VARCHAR(40) NOT NULL, 
	request_id VARCHAR(30), 
	submitted_at VARCHAR(25) NOT NULL, 
	number_of_entries INTEGER NOT NULL, 
	status VARCHAR(20) NOT NULL, 
	response_text TEXT, 
	PRIMARY KEY (id), 
	FOREIGN KEY(company_id) REFERENCES companies (id)
);

CREATE TABLE bank_accounts (
	id SERIAL NOT NULL, 
	company_id INTEGER NOT NULL, 
	bank VARCHAR(80) NOT NULL, 
	account_no VARCHAR(40), 
	iban VARCHAR(40), 
	active BOOLEAN NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(company_id) REFERENCES companies (id)
);

CREATE TABLE company_keys (
	company_id INTEGER NOT NULL, 
	key_version INTEGER NOT NULL, 
	issuer_private_pem TEXT NOT NULL, 
	issuer_public_pem TEXT NOT NULL, 
	PRIMARY KEY (company_id), 
	FOREIGN KEY(company_id) REFERENCES companies (id)
);

CREATE TABLE company_state (
	company_id INTEGER NOT NULL, 
	contingency_since VARCHAR(25), 
	contingency_notified_at VARCHAR(25), 
	last_agt_communication VARCHAR(25), 
	PRIMARY KEY (company_id), 
	FOREIGN KEY(company_id) REFERENCES companies (id)
);

CREATE TABLE customers (
	id SERIAL NOT NULL, 
	company_id INTEGER NOT NULL, 
	tax_id VARCHAR(30) NOT NULL, 
	name VARCHAR(200) NOT NULL, 
	address VARCHAR(250), 
	country VARCHAR(2) NOT NULL, 
	email VARCHAR(150), 
	active BOOLEAN NOT NULL, 
	city VARCHAR(80), 
	postal_code VARCHAR(20), 
	phone VARCHAR(30), 
	province VARCHAR(80), 
	municipality VARCHAR(80), 
	neighborhood VARCHAR(100), 
	PRIMARY KEY (id), 
	UNIQUE (company_id, tax_id, name), 
	FOREIGN KEY(company_id) REFERENCES companies (id)
);

CREATE TABLE document_series (
	id SERIAL NOT NULL, 
	company_id INTEGER NOT NULL, 
	document_type VARCHAR(5) NOT NULL, 
	series_code VARCHAR(60) NOT NULL, 
	series_year INTEGER NOT NULL, 
	first_document_number BIGINT NOT NULL, 
	current_number BIGINT NOT NULL, 
	active INTEGER NOT NULL, 
	agt_confirmed_at VARCHAR(25), 
	PRIMARY KEY (id), 
	UNIQUE (company_id, document_type, series_code), 
	FOREIGN KEY(company_id) REFERENCES companies (id)
);

CREATE TABLE products (
	id SERIAL NOT NULL, 
	company_id INTEGER NOT NULL, 
	code VARCHAR(60) NOT NULL, 
	kind VARCHAR(1) NOT NULL, 
	description VARCHAR(200) NOT NULL, 
	unit VARCHAR(20) NOT NULL, 
	price NUMERIC(18, 4) NOT NULL, 
	tax_type VARCHAR(3) NOT NULL, 
	tax_percentage NUMERIC(18, 4) NOT NULL, 
	tax_region VARCHAR(6) NOT NULL, 
	tax_code VARCHAR(10), 
	tax_exemption_code VARCHAR(5), 
	active BOOLEAN NOT NULL, 
	track_stock INTEGER DEFAULT '0' NOT NULL, 
	stock_min NUMERIC(18, 4) DEFAULT '0' NOT NULL, 
	barcode VARCHAR(60), 
	category VARCHAR(60), 
	brand VARCHAR(60), 
	cost_price NUMERIC(18, 4) DEFAULT '0' NOT NULL, 
	PRIMARY KEY (id), 
	UNIQUE (company_id, code), 
	FOREIGN KEY(company_id) REFERENCES companies (id)
);

CREATE TABLE suppliers (
	id SERIAL NOT NULL, 
	company_id INTEGER NOT NULL, 
	name VARCHAR(150) NOT NULL, 
	tax_id VARCHAR(30), 
	address VARCHAR(200), 
	phone VARCHAR(30), 
	email VARCHAR(120), 
	active BOOLEAN NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(company_id) REFERENCES companies (id)
);

CREATE TABLE users (
	id SERIAL NOT NULL, 
	company_id INTEGER NOT NULL, 
	username VARCHAR(50) NOT NULL, 
	full_name VARCHAR(150) NOT NULL, 
	password_hash VARCHAR(300) NOT NULL, 
	role VARCHAR(20) NOT NULL, 
	active BOOLEAN NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(company_id) REFERENCES companies (id), 
	UNIQUE (username)
);

CREATE TABLE cash_sessions (
	id SERIAL NOT NULL, 
	company_id INTEGER NOT NULL, 
	user_id INTEGER NOT NULL, 
	opened_at VARCHAR(25) NOT NULL, 
	opening_float NUMERIC(18, 4) NOT NULL, 
	closed_at VARCHAR(25), 
	counted_cash NUMERIC(18, 4), 
	expected_cash NUMERIC(18, 4), 
	note VARCHAR(200), 
	start_doc_id INTEGER DEFAULT '0' NOT NULL, 
	end_doc_id INTEGER, 
	PRIMARY KEY (id), 
	FOREIGN KEY(company_id) REFERENCES companies (id), 
	FOREIGN KEY(user_id) REFERENCES users (id)
);

CREATE TABLE documents (
	id SERIAL NOT NULL, 
	company_id INTEGER NOT NULL, 
	series_id INTEGER NOT NULL, 
	document_no VARCHAR(60) NOT NULL, 
	document_type VARCHAR(5) NOT NULL, 
	status VARCHAR(1) NOT NULL, 
	in_contingency INTEGER DEFAULT '0' NOT NULL, 
	payment_method VARCHAR(2), 
	annulled_at VARCHAR(25), 
	annulled_reason VARCHAR(200), 
	annulled_by INTEGER, 
	document_date VARCHAR(10) NOT NULL, 
	system_entry_date VARCHAR(25) NOT NULL, 
	reference_document_id INTEGER, 
	reason VARCHAR(200), 
	payment_terms VARCHAR(40), 
	due_date VARCHAR(10), 
	notes VARCHAR(300), 
	customer_id INTEGER, 
	customer_tax_id VARCHAR(30) NOT NULL, 
	customer_name VARCHAR(200) NOT NULL, 
	customer_address VARCHAR(250), 
	customer_country VARCHAR(2) NOT NULL, 
	net_total NUMERIC(18, 4) NOT NULL, 
	tax_payable NUMERIC(18, 4) NOT NULL, 
	gross_total NUMERIC(18, 4) NOT NULL, 
	withholding_rate NUMERIC(18, 4) NOT NULL, 
	withholding_total NUMERIC(18, 4) NOT NULL, 
	previous_hash TEXT, 
	hash TEXT NOT NULL, 
	hash_control VARCHAR(4) NOT NULL, 
	key_version INTEGER NOT NULL, 
	jws_document_signature TEXT NOT NULL, 
	payload_json TEXT NOT NULL, 
	created_by INTEGER NOT NULL, 
	created_at VARCHAR(25) NOT NULL, 
	agt_validation_status VARCHAR(20) NOT NULL, 
	agt_submission_id VARCHAR(50), 
	agt_validated_at VARCHAR(25), 
	PRIMARY KEY (id), 
	UNIQUE (company_id, document_no), 
	FOREIGN KEY(company_id) REFERENCES companies (id), 
	FOREIGN KEY(series_id) REFERENCES document_series (id), 
	FOREIGN KEY(reference_document_id) REFERENCES documents (id), 
	FOREIGN KEY(created_by) REFERENCES users (id)
);

CREATE TABLE drafts (
	id SERIAL NOT NULL, 
	company_id INTEGER NOT NULL, 
	user_id INTEGER NOT NULL, 
	title VARCHAR(100) NOT NULL, 
	payload TEXT NOT NULL, 
	updated_at VARCHAR(25) NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(company_id) REFERENCES companies (id), 
	FOREIGN KEY(user_id) REFERENCES users (id)
);

CREATE TABLE purchases (
	id SERIAL NOT NULL, 
	company_id INTEGER NOT NULL, 
	supplier_id INTEGER NOT NULL, 
	supplier_ref VARCHAR(60), 
	purchase_date VARCHAR(10) NOT NULL, 
	note VARCHAR(200), 
	total NUMERIC(18, 4) NOT NULL, 
	created_by INTEGER NOT NULL, 
	created_at VARCHAR(25) NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(company_id) REFERENCES companies (id), 
	FOREIGN KEY(supplier_id) REFERENCES suppliers (id)
);

CREATE TABLE sessions (
	token_hash VARCHAR(64) NOT NULL, 
	user_id INTEGER NOT NULL, 
	created_at VARCHAR(25) NOT NULL, 
	PRIMARY KEY (token_hash), 
	FOREIGN KEY(user_id) REFERENCES users (id)
);

CREATE TABLE stock_movements (
	id SERIAL NOT NULL, 
	company_id INTEGER NOT NULL, 
	product_id INTEGER NOT NULL, 
	quantity NUMERIC(18, 4) NOT NULL, 
	kind VARCHAR(10) NOT NULL, 
	document_id INTEGER, 
	note VARCHAR(200), 
	user_id INTEGER NOT NULL, 
	created_at VARCHAR(25) NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(company_id) REFERENCES companies (id), 
	FOREIGN KEY(product_id) REFERENCES products (id)
);

CREATE TABLE subscriptions (
	id SERIAL NOT NULL, 
	company_id INTEGER NOT NULL, 
	customer_id INTEGER NOT NULL, 
	title VARCHAR(120) NOT NULL, 
	every_months INTEGER NOT NULL, 
	day_of_month INTEGER NOT NULL, 
	next_date VARCHAR(10) NOT NULL, 
	end_date VARCHAR(10), 
	payment_days INTEGER, 
	withholding_rate NUMERIC(5, 2) NOT NULL, 
	notes VARCHAR(200), 
	active BOOLEAN NOT NULL, 
	last_document_id INTEGER, 
	created_by INTEGER, 
	created_at VARCHAR(40), 
	PRIMARY KEY (id), 
	FOREIGN KEY(company_id) REFERENCES companies (id), 
	FOREIGN KEY(customer_id) REFERENCES customers (id)
);

CREATE TABLE cash_refunds (
	id SERIAL NOT NULL, 
	company_id INTEGER NOT NULL, 
	document_id INTEGER NOT NULL, 
	user_id INTEGER NOT NULL, 
	method VARCHAR(2) NOT NULL, 
	amount NUMERIC(18, 4) NOT NULL, 
	created_at VARCHAR(25) NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(company_id) REFERENCES companies (id), 
	FOREIGN KEY(document_id) REFERENCES documents (id)
);

CREATE TABLE document_lines (
	id SERIAL NOT NULL, 
	document_id INTEGER NOT NULL, 
	line_number INTEGER NOT NULL, 
	product_code VARCHAR(60) NOT NULL, 
	description VARCHAR(200) NOT NULL, 
	quantity NUMERIC(18, 4) NOT NULL, 
	unit VARCHAR(20) NOT NULL, 
	unit_price NUMERIC(18, 4) NOT NULL, 
	discount NUMERIC(18, 4) NOT NULL, 
	net_amount NUMERIC(18, 4) NOT NULL, 
	tax_type VARCHAR(3) NOT NULL, 
	tax_code VARCHAR(10), 
	tax_percentage NUMERIC(18, 4) NOT NULL, 
	tax_region VARCHAR(6) NOT NULL, 
	tax_contribution NUMERIC(18, 4) NOT NULL, 
	tax_exemption_code VARCHAR(5), 
	is_service BOOLEAN NOT NULL, 
	reference_line_id INTEGER, 
	PRIMARY KEY (id), 
	UNIQUE (document_id, line_number), 
	FOREIGN KEY(document_id) REFERENCES documents (id)
);

CREATE TABLE document_prints (
	id SERIAL NOT NULL, 
	document_id INTEGER NOT NULL, 
	user_id INTEGER NOT NULL, 
	printed_at VARCHAR(25) NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(document_id) REFERENCES documents (id)
);

CREATE TABLE purchase_lines (
	id SERIAL NOT NULL, 
	purchase_id INTEGER NOT NULL, 
	product_id INTEGER NOT NULL, 
	quantity NUMERIC(18, 4) NOT NULL, 
	unit_cost NUMERIC(18, 4) NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(purchase_id) REFERENCES purchases (id), 
	FOREIGN KEY(product_id) REFERENCES products (id)
);

CREATE TABLE subscription_items (
	id SERIAL NOT NULL, 
	subscription_id INTEGER NOT NULL, 
	product_id INTEGER NOT NULL, 
	quantity NUMERIC(14, 3) NOT NULL, 
	unit_price NUMERIC(14, 2), 
	discount NUMERIC(5, 2), 
	PRIMARY KEY (id), 
	FOREIGN KEY(subscription_id) REFERENCES subscriptions (id), 
	FOREIGN KEY(product_id) REFERENCES products (id)
);

CREATE OR REPLACE FUNCTION forbid_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'Registo fiscal imutável: use nota de crédito para corrigir (%).', TG_TABLE_NAME;
END $$;

CREATE OR REPLACE FUNCTION documents_guard() RETURNS trigger LANGUAGE plpgsql AS $$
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
END $$;

DROP TRIGGER IF EXISTS documents_immutable ON documents;

CREATE TRIGGER documents_immutable BEFORE UPDATE OR DELETE ON documents FOR EACH ROW EXECUTE FUNCTION documents_guard();

DROP TRIGGER IF EXISTS lines_immutable ON document_lines;

CREATE TRIGGER lines_immutable BEFORE UPDATE OR DELETE ON document_lines FOR EACH ROW EXECUTE FUNCTION forbid_change();

DROP TRIGGER IF EXISTS audit_immutable ON audit_logs;

CREATE TRIGGER audit_immutable BEFORE UPDATE OR DELETE ON audit_logs FOR EACH ROW EXECUTE FUNCTION forbid_change();

DROP TRIGGER IF EXISTS stock_mov_immutable ON stock_movements;

CREATE TRIGGER stock_mov_immutable BEFORE UPDATE OR DELETE ON stock_movements FOR EACH ROW EXECUTE FUNCTION forbid_change();

DROP TRIGGER IF EXISTS cash_refunds_immutable ON cash_refunds;

CREATE TRIGGER cash_refunds_immutable BEFORE UPDATE OR DELETE ON cash_refunds FOR EACH ROW EXECUTE FUNCTION forbid_change();

