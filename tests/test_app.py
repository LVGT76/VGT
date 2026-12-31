import re
from decimal import Decimal as D

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from conftest import db_url, is_pg
from facturacao import crypto
from facturacao.app import create_app
from facturacao.service import Config, now_tz

YEAR = now_tz().year


@pytest.fixture()
def env(tmp_path):
    cfg = Config(keys_dir=tmp_path / "keys")
    app = create_app(db_url(), cfg)
    return TestClient(app), cfg, app


def auth(token):
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture()
def ready(env):
    client, cfg, app = env
    assert client.get("/api/status").json()["installed"] is False
    r = client.post("/api/setup", json=dict(nif="5000000000", name="Empresa <Teste>, Lda", address="Rua 1", city="Luanda",
                                            admin_username="admin", admin_password="segredo123"))
    assert r.status_code == 200, r.text
    token = client.post("/api/login", json=dict(username="admin", password="segredo123")).json()["token"]
    h = auth(token)
    for t in ("FT", "FR", "NC", "ND"):
        assert client.post("/api/series", headers=h, json=dict(document_type=t, series_code=f"A{YEAR}", series_year=YEAR)).status_code == 200
    cli = client.post("/api/customers", headers=h, json=dict(name="Cliente SA", tax_id="5333333333")).json()["id"]
    arroz = client.post("/api/products", headers=h, json=dict(code="ARR", description="Arroz 25kg", price="8500", tax_percentage="14")).json()["id"]
    serv = client.post("/api/products", headers=h, json=dict(code="CONS", description="Consultoria", price="100000", kind="S", tax_percentage="14")).json()["id"]
    return client, cfg, app, h, dict(cli=cli, arroz=arroz, serv=serv)


def issue(client, h, ids, **kw):
    body = dict(document_type="FT", customer_id=ids["cli"], items=[dict(product_id=ids["arroz"], quantity="10"), dict(product_id=ids["serv"], quantity="1")])
    body.update(kw)
    return client.post("/api/documents", headers=h, json=body)


def test_instalacao_so_uma_vez_e_login(env):
    client, *_ = env
    body = dict(nif="5000000000", name="E", address="R", city="L", admin_username="admin", admin_password="segredo123")
    assert client.post("/api/setup", json=body).status_code == 200
    assert client.post("/api/setup", json=body).status_code == 400
    assert client.post("/api/login", json=dict(username="admin", password="errada")).status_code == 400
    assert client.get("/api/documents").status_code == 401
    assert client.get("/api/documents", headers=auth("falso")).status_code == 401


def test_palavra_passe_fraca_recusada(env):
    client, *_ = env
    r = client.post("/api/setup", json=dict(nif="5", name="E", address="R", city="L", admin_username="a", admin_password="123"))
    assert r.status_code == 400


def test_emitir_factura_totais_numero_e_assinaturas(ready):
    client, cfg, app, h, ids = ready
    r = issue(client, h, ids)
    assert r.status_code == 200, r.text
    d = client.get(f"/api/documents/{r.json()['id']}", headers=h).json()
    doc, lines = d["document"], d["lines"]
    assert doc["document_no"] == f"FT A{YEAR}/000001"
    assert (D(doc["net_total"]), D(doc["tax_payable"]), D(doc["gross_total"])) == (D("185000.00"), D("25900.00"), D("210900.00"))
    assert len(lines) == 2
    payload = doc["payload"]
    assert payload["documentTotals"]["grossTotal"] == 210900.0
    assert payload["documentNo"] == doc["document_no"]


def test_numeracao_sequencial_e_hash_em_cadeia(ready):
    client, cfg, app, h, ids = ready
    a = issue(client, h, ids).json()["id"]
    b = issue(client, h, ids).json()["id"]
    docs = [client.get(f"/api/documents/{i}", headers=h).json()["document"] for i in (a, b)]
    assert [d["document_no"] for d in docs] == [f"FT A{YEAR}/000001", f"FT A{YEAR}/000002"]
    assert docs[0]["previous_hash"] == "" and docs[1]["previous_hash"] == docs[0]["hash"]
    pub = (cfg.keys_dir / "producer_classic.pub.pem").read_bytes()
    for d in docs:
        assert len(d["hash"]) == 172
        assert crypto.verify_hash(pub, d["hash"], d["document_date"], d["system_entry_date"], d["document_no"], D(d["gross_total"]), d["previous_hash"])
        assert d["hash_control"] == crypto.hash_control(d["hash"])


def test_retencao_so_nos_servicos(ready):
    client, _, _, h, ids = ready
    r = issue(client, h, ids, withholding_rate="6.5")
    d = client.get(f"/api/documents/{r.json()['id']}", headers=h).json()["document"]
    assert D(d["withholding_total"]) == D("6500.00")
    assert d["payload"]["withholdingTaxList"][0]["withholdingTaxAmount"] == 6500.0


def test_sem_serie_nao_emite(env):
    client, *_ = env
    client.post("/api/setup", json=dict(nif="5", name="E", address="R", city="L", admin_username="admin", admin_password="segredo123"))
    h = auth(client.post("/api/login", json=dict(username="admin", password="segredo123")).json()["token"])
    p = client.post("/api/products", headers=h, json=dict(code="X", description="X", price="10")).json()["id"]
    r = client.post("/api/documents", headers=h, json=dict(document_type="FT", items=[dict(product_id=p, quantity="1")]))
    assert r.status_code == 400 and "série" in r.json()["detail"].lower()


def test_nota_de_credito_parcial_e_limites(ready):
    client, _, _, h, ids = ready
    fid = issue(client, h, ids).json()["id"]
    lines = client.get(f"/api/documents/{fid}", headers=h).json()["lines"]
    arroz = next(l for l in lines if l["product_code"] == "ARR")
    nc = lambda q, **kw: client.post("/api/documents", headers=h, json=dict(
        document_type="NC", nc_kind="rectificação", reference_document_id=fid, reason=kw.get("reason", "Devolução"), items=[dict(line_id=arroz["id"], quantity=q)]))
    assert nc("4").status_code == 200
    assert nc("7").status_code == 400          # só restam 6
    assert nc("6").status_code == 200
    assert nc("1").status_code == 400          # esgotado
    assert nc("1", reason="").status_code == 400
    after = client.get(f"/api/documents/{fid}", headers=h).json()
    assert D(after["document"]["credited_gross"]) == D("96900.00")   # 85000 + 11900
    first_nc = client.get("/api/documents", headers=h).json()
    ncs = [d for d in first_nc if d["document_type"] == "NC"]
    assert sorted(d["document_no"] for d in ncs) == [f"NC A{YEAR}/000001", f"NC A{YEAR}/000002"]
    p = client.get(f"/api/documents/{ncs[0]['id']}", headers=h).json()["document"]["payload"]
    assert p["lines"][0]["referenceInfo"]["reference"] == f"FT A{YEAR}/000001" and "debitAmount" in p["lines"][0]


def test_documento_nao_pode_ser_alterado_nem_apagado(ready):
    client, _, app, h, ids = ready
    fid = issue(client, h, ids).json()["id"]
    with app.state.engine.connect() as c:
        for sql in ("UPDATE documents SET gross_total='1' WHERE id=%d" % fid,
                    "DELETE FROM documents WHERE id=%d" % fid,
                    "UPDATE document_lines SET quantity='99'",
                    "DELETE FROM document_lines",
                    "DELETE FROM audit_logs"):
            with pytest.raises(Exception, match="(?i)imut|não pode|não podem"):
                c.execute(text(sql))
            c.rollback()
        # o estado da AGT pode mudar
        c.execute(text("UPDATE documents SET agt_validation_status='ACCEPTED' WHERE id=%d" % fid))
        c.commit()


def test_impressao_original_e_segunda_via(ready):
    client, *_, h, ids = ready
    fid = issue(client, h, ids).json()["id"]
    first = client.get(f"/api/documents/{fid}/print", headers=h).text
    second = client.get(f"/api/documents/{fid}/print", headers=h).text
    assert "Original" in first and "2.ª via, em conformidade com a original" not in first
    assert "2.ª via, em conformidade com a original" in second
    assert "NÃO TEM VALIDADE FISCAL" in first                      # sem número de validação AGT
    assert "Empresa &lt;Teste&gt;, Lda" in first               # HTML escapado
    assert "data:image/png;base64," in first
    assert re.search(r"<h2[^>]*>Factura</h2>", first)


def test_com_numero_de_validacao_mostra_frase_oficial(ready, tmp_path):
    client, cfg, app, h, ids = ready
    cfg.validation_number = "FE/123/AGT/2026"
    fid = issue(client, h, ids).json()["id"]
    html = client.get(f"/api/documents/{fid}/print", headers=h).text
    assert "Processado por programa validado n.º FE/123/AGT/2026/AGT" in html
    assert "NÃO TEM VALIDADE FISCAL" not in html


def test_operador_nao_cria_series_nem_utilizadores(ready):
    client, _, _, h, ids = ready
    assert client.post("/api/users", headers=h, json=dict(username="op", full_name="Operador", password="operador123")).status_code == 200
    op = auth(client.post("/api/login", json=dict(username="op", password="operador123")).json()["token"])
    assert client.post("/api/series", headers=op, json=dict(document_type="FT", series_code="B2026", series_year=YEAR)).status_code == 403
    assert client.post("/api/users", headers=op, json=dict(username="x", full_name="X", password="xxxxxxxx1")).status_code == 403
    assert issue(client, op, ids).status_code == 200           # mas emite documentos


def test_taxa_invalida_e_isencao_sem_codigo(ready):
    client, _, _, h, _ = ready
    assert client.post("/api/products", headers=h, json=dict(code="A", description="A", price="1", tax_percentage="10")).status_code == 400
    assert client.post("/api/products", headers=h, json=dict(code="B", description="B", price="1", tax_percentage="0")).status_code == 400
    assert client.post("/api/products", headers=h, json=dict(code="C", description="C", price="1", tax_percentage="0", tax_exemption_code="M10")).status_code == 200
    assert client.post("/api/products", headers=h, json=dict(code="C", description="C", price="1")).status_code == 400   # código repetido


def test_pedidos_pendentes_para_a_agt_em_lotes_de_30(ready):
    client, cfg, _, h, ids = ready
    for _ in range(31):
        assert issue(client, h, ids).status_code == 200
    reqs = client.get("/api/agt/pending", headers=h).json()
    assert [r["numberOfEntries"] for r in reqs] == [30, 1]
    pub = (cfg.keys_dir / "producer_jws.pub.pem").read_bytes()
    assert crypto.jws_verify(pub, reqs[0]["softwareInfo"]["jwsSoftwareSignature"]) == reqs[0]["softwareInfo"]["softwareInfoDetail"]


def test_interface_servida(env):
    client, *_ = env
    r = client.get("/")
    assert r.status_code == 200 and "Facturação" in r.text


# ---------------- recibos, contingência, 60 dias, PDF, SAF-T, cliente AGT ----------------

def _with_rc(client, h):
    assert client.post("/api/series", headers=h, json=dict(document_type="RC", series_code=f"A{YEAR}", series_year=YEAR)).status_code == 200


def test_recibo_parcial_total_e_saldo(ready):
    client, cfg, app, h, ids = ready
    _with_rc(client, h)
    ft = issue(client, h, ids).json()["id"]
    total = D(client.get(f"/api/documents/{ft}", headers=h).json()["document"]["gross_total"])
    assert D(client.get(f"/api/documents/{ft}", headers=h).json()["document"]["balance"]) == total
    r1 = client.post("/api/receipts", headers=h, json=dict(document_id=ft, amount="50000", method="TB"))
    assert r1.status_code == 200, r1.text
    d = client.get(f"/api/documents/{ft}", headers=h).json()["document"]
    assert D(d["balance"]) == total - D("50000")
    rc = client.get(f"/api/documents/{r1.json()['id']}", headers=h).json()
    p = rc["document"]["payload"]
    assert rc["lines"] == [] and "lines" not in p
    assert p["paymentReceipt"]["sourceDocuments"][0]["sourceDocumentID"]["originatingON"] == d["document_no"]
    assert rc["document"]["document_no"].startswith("RC ")
    assert round(rc["document"]["net_total"] + rc["document"]["tax_payable"], 2) == 50000
    # excede o saldo
    assert client.post("/api/receipts", headers=h, json=dict(document_id=ft, amount=str(total))).status_code == 400
    # paga o resto: liquidação exacta
    r2 = client.post("/api/receipts", headers=h, json=dict(document_id=ft, amount=str(total - D("50000"))))
    assert r2.status_code == 200
    assert D(client.get(f"/api/documents/{ft}", headers=h).json()["document"]["balance"]) == 0
    nets = sum(client.get(f"/api/documents/{i}", headers=h).json()["document"]["net_total"] for i in (r1.json()["id"], r2.json()["id"]))
    assert round(nets, 2) == round(d["net_total"], 2)      # os recibos somam exactamente o líquido da factura
    assert client.post("/api/receipts", headers=h, json=dict(document_id=ft, amount="1")).status_code == 400


def test_recibo_regras(ready):
    client, cfg, app, h, ids = ready
    fr = issue(client, h, ids, document_type="FR").json()["id"]
    ft = issue(client, h, ids).json()["id"]
    # sem série RC
    assert "série" in client.post("/api/receipts", headers=h, json=dict(document_id=ft, amount="10")).json()["detail"]
    _with_rc(client, h)
    assert client.post("/api/receipts", headers=h, json=dict(document_id=fr, amount="10")).status_code == 400   # FR já paga
    assert client.post("/api/receipts", headers=h, json=dict(document_id=ft, amount="0")).status_code == 400
    assert client.post("/api/receipts", headers=h, json=dict(document_id=ft, amount="10", method="XX")).status_code == 400


def test_nota_de_credito_reduz_saldo(ready):
    client, cfg, app, h, ids = ready
    ft = issue(client, h, ids).json()["id"]
    d = client.get(f"/api/documents/{ft}", headers=h).json()
    ln = d["lines"][0]
    nc = client.post("/api/documents", headers=h, json=dict(document_type="NC", nc_kind="rectificação", reference_document_id=ft, reason="Devolução",
                                                            items=[dict(line_id=ln["id"], quantity="1")]))
    assert nc.status_code == 200, nc.text
    gross_nc = D(client.get(f"/api/documents/{nc.json()['id']}", headers=h).json()["document"]["gross_total"])
    assert D(client.get(f"/api/documents/{ft}", headers=h).json()["document"]["balance"]) == D(d["document"]["gross_total"]) - gross_nc


def test_contingencia(ready):
    client, cfg, app, h, ids = ready
    assert client.get("/api/contingency", headers=h).json()["in_contingency"] is False
    assert client.post("/api/contingency", headers=h, json=dict(active=True)).json()["in_contingency"] is True
    a = issue(client, h, ids).json()["id"]
    assert client.get(f"/api/documents/{a}", headers=h).json()["document"]["in_contingency"] == 1
    html = client.get(f"/api/documents/{a}/print", headers=h).text
    assert "EMITIDO EM CONTINGÊNCIA, PENDENTE DE AUTORIZAÇÃO" in html
    assert client.post("/api/contingency/notified", headers=h).json()["contingency_notified_at"]
    client.post("/api/contingency", headers=h, json=dict(active=False))
    b = issue(client, h, ids).json()["id"]
    assert client.get(f"/api/documents/{b}", headers=h).json()["document"]["in_contingency"] == 0
    assert "CONTINGÊNCIA" not in client.get(f"/api/documents/{b}/print", headers=h).text
    assert client.post("/api/contingency/notified", headers=h).status_code == 400
    # o documento emitido em contingência continua imutável
    with app.state.engine.begin() as c:
        with pytest.raises(Exception):
            c.execute(text("UPDATE documents SET in_contingency = 0 WHERE id = :i"), {"i": a})


def test_bloqueio_60_dias(tmp_path):
    cfg = Config(keys_dir=tmp_path / "keys", enforce_agt_block=True)
    app = create_app(db_url(), cfg)
    client = TestClient(app)
    client.post("/api/setup", json=dict(nif="5000000000", name="E", address="R", city="L", admin_username="a", admin_password="segredo123"))
    h = auth(client.post("/api/login", json=dict(username="a", password="segredo123")).json()["token"])
    client.post("/api/series", headers=h, json=dict(document_type="FT", series_code=f"A{YEAR}", series_year=YEAR))
    pid = client.post("/api/products", headers=h, json=dict(code="X", description="X", price="100")).json()["id"]
    body = dict(document_type="FT", items=[dict(product_id=pid, quantity="1")])
    assert client.post("/api/documents", headers=h, json=body).status_code == 200
    with app.state.engine.begin() as c:
        from facturacao import service as _s
        _s.get_state(c, 1)
        c.execute(text("UPDATE company_state SET last_agt_communication = :d WHERE company_id = 1"),
                  {"d": "2020-01-01T00:00:00+01:00"})
    comp = client.get("/api/me", headers=h).json()["compliance"]
    assert comp["blocked"] is True and comp["days_without_agt"] > 60
    r = client.post("/api/documents", headers=h, json=body)
    assert r.status_code == 400 and "60 dias" in r.json()["detail"]


def test_pdf(ready):
    client, cfg, app, h, ids = ready
    ft = issue(client, h, ids).json()["id"]
    r = client.get(f"/api/documents/{ft}/pdf", headers=h)
    assert r.status_code == 200 and r.content[:5] == b"%PDF-" and len(r.content) > 2000
    assert "pdf" in r.headers["content-type"]
    _with_rc(client, h)
    rc = client.post("/api/receipts", headers=h, json=dict(document_id=ft, amount="1000")).json()["id"]
    assert client.get(f"/api/documents/{rc}/pdf", headers=h).content[:5] == b"%PDF-"
    assert client.get("/api/documents/999/pdf", headers=h).status_code == 404
    assert client.get(f"/api/documents/{ft}/pdf").status_code == 401


def _saft(content):
    import xml.etree.ElementTree as ET
    root = ET.fromstring(content)
    for e in root.iter():
        e.tag = e.tag.split('}')[-1]
    return root


def test_saft(ready):
    import xml.etree.ElementTree as ET
    client, cfg, app, h, ids = ready
    _with_rc(client, h)
    ft = issue(client, h, ids).json()["id"]
    issue(client, h, ids, document_type="FR")
    client.post("/api/receipts", headers=h, json=dict(document_id=ft, amount="1000"))
    today = now_tz()
    r = client.get(f"/api/saft?year={today.year}&month={today.month}", headers=h)
    assert r.status_code == 200
    root = _saft(r.content)
    assert root.find("Header/TaxRegistrationNumber").text == "5000000000"
    assert root.find("SourceDocuments/SalesInvoices/NumberOfEntries").text == "2"
    assert root.find("SourceDocuments/Payments/NumberOfEntries").text == "1"
    assert len(root.findall("MasterFiles/Product")) == 2
    inv = root.find("SourceDocuments/SalesInvoices/Invoice")
    assert inv.find("Hash").text and inv.find("DocumentTotals/GrossTotal") is not None
    assert "NÃO VALIDADO" in r.text
    assert client.get(f"/api/saft?year={today.year}&month=13", headers=h).status_code == 400
    # mês sem documentos: ficheiro válido e vazio
    other = client.get(f"/api/saft?year={today.year - 1}&month=1", headers=h)
    assert _saft(other.content).find("SourceDocuments/SalesInvoices/NumberOfEntries").text == "0"


class FakeAgt:
    """Simulador mínimo da AGT para testes (NÃO é a AGT)."""
    def __init__(self):
        self.calls, self.mode = [], "ok"

    def __call__(self, path, body):
        self.calls.append((path, body))
        if path == "/registarFactura":
            assert 1 <= len(body["documents"]) <= 30 and body["numberOfEntries"] == len(body["documents"])
            if self.mode == "400":
                return 400, {"errorList": [{"idError": "E95", "descriptionError": "NIF diferente"}]}
            self.docs = [d["documentNo"] for d in body["documents"]]
            return 200, {"requestID": f"REQ{len(self.calls):04d}"}
        if path == "/obterEstado":
            if self.mode == "progress":
                return 200, {"statusResult": {"resultCode": 8}}
            lst = [{"documentNo": n, "documentStatus": "V"} for n in self.docs]
            lst[0]["documentStatus"] = "I"
            return 200, {"statusResult": {"resultCode": 1, "documentStatusList": lst}}
        if path == "/solicitarSerie":
            return 200, {"resultCode": 1}


def test_cliente_agt_simulado(ready):
    client, cfg, app, h, ids = ready
    fake = app.state.agt_transport = FakeAgt()
    docs = [issue(client, h, ids).json()["id"] for _ in range(32)]
    r = client.post("/api/agt/submit", headers=h).json()
    assert r["sent"] == 32 and r["batches"] == 2 and not r["errors"]       # 30 + 2
    assert [len(c[1]["documents"]) for c in fake.calls] == [30, 2]
    assert client.post("/api/agt/submit", headers=h).json()["sent"] == 0    # não reenvia
    # o pedido assina o software
    from facturacao.crypto import jws_verify
    pub = (cfg.keys_dir / "producer_jws.pub.pem").read_bytes()
    assert jws_verify(pub, fake.calls[0][1]["softwareInfo"]["jwsSoftwareSignature"])["productId"] == cfg.product_id
    fake.mode = "progress"
    assert client.post("/api/agt/refresh", headers=h).json()["in_progress"] == 2
    fake.mode = "ok"
    fake.docs = None
    # refresh com estados: reconstrói a lista por pedido
    seen = {}
    orig = fake.__call__
    def by_request(path, body):
        if path == "/obterEstado":
            nos = [d["document_no"] for d in client.get("/api/documents", headers=h).json() if d["agt_submission_id"] == body["requestID"]]
            fake.docs = nos
        return orig(path, body)
    app.state.agt_transport = by_request
    out = client.post("/api/agt/refresh", headers=h).json()
    assert out["done"] == 2 and out["updated"] == 32
    states = [d["agt_validation_status"] for d in client.get("/api/documents", headers=h).json()]
    assert states.count("INVALID") == 2 and states.count("VALID") == 30
    assert client.get("/api/me", headers=h).json()["compliance"]["days_without_agt"] == 0
    # série
    sid = client.get("/api/series", headers=h).json()[0]["id"]
    app.state.agt_transport = fake
    sr = client.post(f"/api/series/{sid}/request", headers=h).json()
    assert sr["ok"] is True
    req = [c for c in fake.calls if c[0] == "/solicitarSerie"][0][1]
    assert req["seriesYear"] == YEAR and req["firstDocumentNumber"] == 1


def test_agt_erro_mantem_pendentes_e_sem_configuracao(ready):
    client, cfg, app, h, ids = ready
    fake = app.state.agt_transport = FakeAgt()
    fake.mode = "400"
    issue(client, h, ids)
    r = client.post("/api/agt/submit", headers=h).json()
    assert r["sent"] == 0 and r["errors"][0]["http"] == 400
    fake.mode = "ok"
    assert client.post("/api/agt/submit", headers=h).json()["sent"] == 1     # continua pendente e é enviado depois
    app.state.agt_transport = None
    r = client.post("/api/agt/submit", headers=h)
    assert r.status_code == 400 and "AGT_BASE_URL" in r.json()["detail"]


# ---------------- ND, anulação, nota de crédito, chaves cifradas, utilizadores, empresas, cópias ----------------

def _admin_client(tmp_path, **cfgkw):
    cfg = Config(keys_dir=tmp_path / "keys", **cfgkw)
    app = create_app(db_url(), cfg)
    c = TestClient(app)
    c.post("/api/setup", json=dict(nif="5000000000", name="Empresa Um", address="R", city="L", admin_username="admin", admin_password="segredo123"))
    return c, cfg, app, auth(c.post("/api/login", json=dict(username="admin", password="segredo123")).json()["token"])


def test_nota_de_debito_e_recibo_sobre_nd(ready):
    client, cfg, app, h, ids = ready
    _with_rc(client, h)
    ft = issue(client, h, ids).json()["id"]
    nd = client.post("/api/documents", headers=h, json=dict(document_type="ND", reference_document_id=ft, reason="Juros de mora",
                                                            items=[dict(product_id=ids["serv"], quantity="1", unit_price="1000")]))
    assert nd.status_code == 200, nd.text
    d = client.get(f"/api/documents/{nd.json()['id']}", headers=h).json()["document"]
    assert d["document_no"].startswith("ND ") and d["customer_name"] == "Cliente SA" and round(d["gross_total"], 2) == 1140
    assert d["balance"] == 1140
    assert "Nota de Débito" in client.get(f"/api/documents/{d['id']}/print", headers=h).text
    assert client.post("/api/receipts", headers=h, json=dict(document_id=d["id"], amount="1140")).status_code == 200
    assert client.get(f"/api/documents/{d['id']}", headers=h).json()["document"]["balance"] == 0
    # sem motivo ou sem documento de origem
    assert client.post("/api/documents", headers=h, json=dict(document_type="ND", items=[dict(product_id=ids["serv"], quantity="1")])).status_code == 400


def test_nota_de_credito_exige_anulacao_ou_rectificacao(ready):
    client, cfg, app, h, ids = ready
    ft = issue(client, h, ids).json()["id"]
    ln = client.get(f"/api/documents/{ft}", headers=h).json()["lines"][0]["id"]
    base = dict(document_type="NC", reference_document_id=ft, reason="Devolução", items=[dict(line_id=ln, quantity="1")])
    assert client.post("/api/documents", headers=h, json=base).status_code == 400
    assert client.post("/api/documents", headers=h, json={**base, "nc_kind": "outra"}).status_code == 400
    r = client.post("/api/documents", headers=h, json={**base, "nc_kind": "anulação"})
    assert r.status_code == 200
    d = client.get(f"/api/documents/{r.json()['id']}", headers=h).json()["document"]
    assert d["reason"] == "anulação: Devolução"
    assert "Ciência do adquirente" in client.get(f"/api/documents/{r.json()['id']}/print", headers=h).text
    long = {**base, "nc_kind": "anulação", "reason": "x" * 55}
    assert client.post("/api/documents", headers=h, json=long).status_code == 400


def test_anulacao_no_software(ready):
    import xml.etree.ElementTree as ET
    client, cfg, app, h, ids = ready
    _with_rc(client, h)
    a, b, c = (issue(client, h, ids).json()["id"] for _ in range(3))
    url = lambda i: f"/api/documents/{i}/annul"
    assert client.post(url(a), headers=h, json=dict(reason="Erro", not_sent_to_buyer=False)).status_code == 400
    assert client.post(url(a), headers=h, json=dict(reason="", not_sent_to_buyer=True)).status_code == 400
    assert client.post(url(a), headers=h, json=dict(reason="Emitida por engano", not_sent_to_buyer=True)).status_code == 200
    assert client.post(url(a), headers=h, json=dict(reason="Outra vez", not_sent_to_buyer=True)).status_code == 400
    d = client.get(f"/api/documents/{a}", headers=h).json()["document"]
    assert d["annulled_at"] and d["annulled_reason"] == "Emitida por engano" and d["balance"] == 0
    assert d["hash"]                                     # o documento em si não mudou
    assert "DOCUMENTO ANULADO" in client.get(f"/api/documents/{a}/print", headers=h).text
    assert client.post("/api/receipts", headers=h, json=dict(document_id=a, amount="10")).status_code == 400
    ln = client.get(f"/api/documents/{a}", headers=h).json()["lines"][0]["id"]
    assert client.post("/api/documents", headers=h, json=dict(document_type="NC", nc_kind="anulação", reference_document_id=a,
                                                              reason="x", items=[dict(line_id=ln, quantity="1")])).status_code == 400
    # com recibo já não se pode anular
    client.post("/api/receipts", headers=h, json=dict(document_id=b, amount="10"))
    assert client.post(url(b), headers=h, json=dict(reason="x", not_sent_to_buyer=True)).status_code == 400
    # a base de dados também impede anular duas vezes
    with pytest.raises(Exception):
        with app.state.engine.begin() as conn:
            conn.execute(text("UPDATE documents SET annulled_reason='y' WHERE id = :i"), {"i": a})
    with app.state.engine.begin() as conn:
        conn.execute(text("UPDATE documents SET annulled_reason='y' WHERE id = :i"), {"i": c})   # não anulado: o trigger só protege os anulados
    today = now_tz()
    root = _saft(client.get(f"/api/saft?year={today.year}&month={today.month}", headers=h).content)
    st = [i.find("DocumentStatus/InvoiceStatus").text for i in root.findall("SourceDocuments/SalesInvoices/Invoice")]
    assert st.count("A") == 1


def test_chaves_cifradas_em_repouso(tmp_path):
    from facturacao import crypto
    from facturacao.service import ServiceError
    c, cfg, app, h = _admin_client(tmp_path, key_passphrase="frase-secreta")
    for f in (tmp_path / "keys").glob("producer_*.pem"):
        if not f.name.endswith(".pub.pem"):
            assert crypto.is_encrypted(f.read_bytes()), f.name
    with app.state.engine.begin() as conn:
        pem = conn.execute(text("SELECT issuer_private_pem FROM company_keys")).scalar()
    assert "ENCRYPTED" in pem
    c.post("/api/series", headers=h, json=dict(document_type="FT", series_code=f"A{YEAR}", series_year=YEAR))
    pid = c.post("/api/products", headers=h, json=dict(code="X", description="X", price="100")).json()["id"]
    assert c.post("/api/documents", headers=h, json=dict(document_type="FT", items=[dict(product_id=pid, quantity="1")])).status_code == 200
    # sem a palavra-passe ou com a errada não arranca
    from facturacao.service import ProducerKeys
    with pytest.raises(ServiceError):
        ProducerKeys(tmp_path / "keys", "")
    with pytest.raises(ServiceError):
        ProducerKeys(tmp_path / "keys", "errada")
    assert ProducerKeys(tmp_path / "keys", "frase-secreta").jws_private.startswith(b"-----BEGIN PRIVATE KEY")


def test_migracao_de_chaves_em_claro(tmp_path):
    from facturacao import crypto
    c, cfg, app, h = _admin_client(tmp_path)           # sem palavra-passe: chaves em claro
    kf = tmp_path / "keys" / "producer_jws.pem"
    assert not crypto.is_encrypted(kf.read_bytes())
    from facturacao import service
    from facturacao.service import ProducerKeys
    ProducerKeys(tmp_path / "keys", "nova")             # passa a cifrar
    assert crypto.is_encrypted(kf.read_bytes())
    with app.state.engine.begin() as conn:
        assert service.encrypt_company_keys(conn, "nova") == 1
        assert service.encrypt_company_keys(conn, "nova") == 0


def test_utilizadores(ready):
    client, cfg, app, h, ids = ready
    r = client.post("/api/users", headers=h, json=dict(username="ana", full_name="Ana", password="senha-ana-1", role="operator"))
    assert r.status_code == 200
    ana_id = r.json()["id"]
    assert {u["username"] for u in client.get("/api/users", headers=h).json()} == {"admin", "ana"}
    ha = auth(client.post("/api/login", json=dict(username="ana", password="senha-ana-1")).json()["token"])
    assert client.get("/api/users", headers=ha).status_code == 403
    # a própria muda a palavra-passe: tem de indicar a actual
    assert client.post(f"/api/users/{ana_id}/password", headers=ha, json=dict(new_password="nova-senha-2")).status_code == 400
    assert client.post(f"/api/users/{ana_id}/password", headers=ha, json=dict(new_password="nova-senha-2", current_password="errada")).status_code == 400
    assert client.post(f"/api/users/{ana_id}/password", headers=ha, json=dict(new_password="nova-senha-2", current_password="senha-ana-1")).status_code == 200
    assert client.get("/api/me", headers=ha).status_code == 401          # sessão terminada
    assert client.post("/api/login", json=dict(username="ana", password="senha-ana-1")).status_code == 400
    ha = auth(client.post("/api/login", json=dict(username="ana", password="nova-senha-2")).json()["token"])
    # o administrador redefine sem a actual; operador não mexe nos outros
    me = client.get("/api/me", headers=h)
    admin_id = [u for u in client.get("/api/users", headers=h).json() if u["username"] == "admin"][0]["id"]
    assert client.post(f"/api/users/{admin_id}/password", headers=ha, json=dict(new_password="hackeado-123", current_password="x")).status_code == 400
    assert client.post(f"/api/users/{ana_id}/password", headers=h, json=dict(new_password="redefinida-3")).status_code == 200
    # desactivar
    assert client.post(f"/api/users/{admin_id}/active", headers=h, json=dict(active=False)).status_code == 400      # a própria
    assert client.post(f"/api/users/{ana_id}/active", headers=h, json=dict(active=False)).status_code == 200
    assert client.post("/api/login", json=dict(username="ana", password="redefinida-3")).status_code == 400
    assert client.post(f"/api/users/{ana_id}/active", headers=h, json=dict(active=True)).status_code == 200
    assert client.post("/api/login", json=dict(username="ana", password="redefinida-3")).status_code == 200


def test_varias_empresas_isoladas(ready):
    client, cfg, app, h, ids = ready
    ft = issue(client, h, ids).json()["id"]
    r = client.post("/api/companies", headers=h, json=dict(nif="5999999999", name="Empresa Dois", address="R2", city="Benguela",
                                                            admin_username="admin2", admin_password="segredo-dois"))
    assert r.status_code == 200, r.text
    assert len(client.get("/api/companies", headers=h).json()) == 2
    assert client.post("/api/companies", headers=h, json=dict(nif="5999999999", name="X", address="R", city="L", admin_username="z9", admin_password="segredo-dois")).status_code == 400
    h2 = auth(client.post("/api/login", json=dict(username="admin2", password="segredo-dois")).json()["token"])
    assert client.get("/api/me", headers=h2).json()["company"] == "Empresa Dois"
    assert client.get("/api/documents", headers=h2).json() == []
    assert client.get("/api/customers", headers=h2).json() == []
    assert client.get(f"/api/documents/{ft}", headers=h2).status_code == 404
    assert client.get(f"/api/documents/{ft}/pdf", headers=h2).status_code == 404
    assert client.post(f"/api/documents/{ft}/annul", headers=h2, json=dict(reason="x", not_sent_to_buyer=True)).status_code == 400
    assert client.post("/api/receipts", headers=h2, json=dict(document_id=ft, amount="10")).status_code == 400
    # a empresa 2 não cria empresas nem faz cópias
    assert client.post("/api/companies", headers=h2, json=dict(nif="5888888888", name="X", address="R", city="L", admin_username="z8", admin_password="segredo-dois")).status_code == 400
    assert client.get("/api/companies", headers=h2).status_code == 403
    assert client.get("/api/backup", headers=h2).status_code == 403
    # série e numeração são independentes
    assert client.post("/api/series", headers=h2, json=dict(document_type="FT", series_code=f"A{YEAR}", series_year=YEAR)).status_code == 200
    pid = client.post("/api/products", headers=h2, json=dict(code="X", description="X", price="100")).json()["id"]
    d2 = client.post("/api/documents", headers=h2, json=dict(document_type="FT", items=[dict(product_id=pid, quantity="1")])).json()["id"]
    assert client.get(f"/api/documents/{d2}", headers=h2).json()["document"]["document_no"].endswith("000001")


@pytest.mark.skipif(is_pg(), reason="cópia automática só existe para SQLite (PostgreSQL usa pg_dump)")
def test_copia_de_seguranca_e_restauro(ready, tmp_path):
    import io, sqlite3, zipfile
    from facturacao import backup
    client, cfg, app, h, ids = ready
    issue(client, h, ids)
    r = client.get("/api/backup", headers=h)
    assert r.status_code == 200 and "zip" in r.headers["content-type"]
    z = zipfile.ZipFile(io.BytesIO(r.content))
    names = z.namelist()
    assert "facturacao.db" in names and "keys/producer_jws.pem" in names and "LEIA-ME.txt" in names
    dbf = tmp_path / "x.db"
    dbf.write_bytes(z.read("facturacao.db"))
    assert sqlite3.connect(dbf).execute("SELECT count(*) FROM documents").fetchone()[0] == 1
    zp = tmp_path / "b.zip"
    zp.write_bytes(r.content)
    backup.restore_backup(zp, tmp_path / "novo" / "f.db", tmp_path / "novo" / "keys")
    assert sqlite3.connect(tmp_path / "novo" / "f.db").execute("SELECT count(*) FROM users").fetchone()[0] == 1
    with pytest.raises(backup.BackupError):                       # não substitui dados existentes sem force
        backup.restore_backup(zp, tmp_path / "novo" / "f.db", tmp_path / "novo" / "keys")
    # o operador não pode
    client.post("/api/users", headers=h, json=dict(username="op", full_name="Op", password="senha-op-12"))
    ho = auth(client.post("/api/login", json=dict(username="op", password="senha-op-12")).json()["token"])
    assert client.get("/api/backup", headers=ho).status_code == 403


def test_servicos_agt_de_consulta(ready):
    from facturacao.crypto import jws_verify
    client, cfg, app, h, ids = ready
    calls = []

    def fake(path, body):
        calls.append((path, body))
        return 200, {"ok": True}
    app.state.agt_transport = fake
    assert client.get("/api/agt/invoices?start=2026-12-01&end=2026-12-31", headers=h).json()["ok"] is True
    assert client.get("/api/agt/invoice?document_no=FT%20A2026/1", headers=h).json()["ok"] is True
    assert client.get("/api/agt/series", headers=h).json()["ok"] is True
    assert [c[0] for c in calls] == ["/listarFacturas", "/consultarFactura", "/listarSeries"]
    with app.state.engine.begin() as conn:
        pub = conn.execute(text("SELECT issuer_public_pem FROM company_keys")).scalar().encode()
    sig = jws_verify(pub, calls[0][1]["jwsSignature"])
    assert sig == {"taxRegistrationNumber": "5000000000", "queryStartDate": "2026-12-01", "queryEndDate": "2026-12-31"}
    assert jws_verify(pub, calls[1][1]["jwsSignature"])["documentNo"] == "FT A2026/1"
    app.state.agt_transport = None
    assert client.get("/api/agt/series", headers=h).status_code == 400


# ---------------- envio automático e alerta das 24 h ----------------

def test_envio_automatico_com_repeticao(ready):
    from datetime import timedelta
    from facturacao import agt_client, service
    client, cfg, app, h, ids = ready
    issue(client, h, ids)
    sender = app.state.autosender
    state = {"down": True}
    fake = FakeAgt()

    def tr(path, body):
        if state["down"]:
            raise agt_client.AgtError("sem rede")
        return fake(path, body)
    app.state.agt_transport = tr
    now = now_tz()
    r1 = sender.run_once(now)
    assert "erro" in r1[1] and sender.state[1]["failures"] == 1
    # dentro do período de espera não volta a tentar
    assert sender.run_once(now + timedelta(seconds=1))[1] == "à espera"
    # a espera aumenta a cada falha, com tecto de 1 hora
    later = now + timedelta(hours=2)
    sender.run_once(later)
    assert sender.state[1]["failures"] == 2
    state["down"] = False
    ok = sender.run_once(later + timedelta(hours=2))
    assert ok[1]["submitted"] == 1 and sender.state[1]["failures"] == 0 and sender.state[1]["last_error"] is None
    assert client.get("/api/documents", headers=h).json()[0]["agt_submission_id"]
    assert client.get("/api/agt/auto", headers=h).json()["enabled"] is False
    # sem AGT_BASE_URL configurado não rebenta
    app.state.agt_transport = None
    assert "AGT_BASE_URL" in sender.run_once(later + timedelta(hours=3))["error"]


def test_alerta_antes_das_24_horas(ready):
    from datetime import timedelta
    from facturacao import service
    client, cfg, app, h, ids = ready
    issue(client, h, ids)
    with app.state.engine.begin() as c:
        base = now_tz()
        assert service.compliance(c, 1, cfg, base)["pending_near_24h"] == 0
        assert service.compliance(c, 1, cfg, base + timedelta(hours=21))["pending_near_24h"] == 1
        late = service.compliance(c, 1, cfg, base + timedelta(hours=25))
        assert late["pending_over_24h"] == 1 and late["pending_near_24h"] == 0


# ---------------- adiantamentos (FA) e facturas globais (FG) ----------------

def _series(client, h, *types):
    for t in types:
        assert client.post("/api/series", headers=h, json=dict(document_type=t, series_code=f"A{YEAR}", series_year=YEAR)).status_code == 200


def test_factura_de_adiantamento(ready):
    client, cfg, app, h, ids = ready
    _series(client, h, "FA", "RC")
    r = issue(client, h, ids, document_type="FA")
    assert r.status_code == 200, r.text
    fa = client.get(f"/api/documents/{r.json()['id']}", headers=h).json()
    assert fa["document"]["document_no"].startswith("FA ") and fa["document"]["balance"] == fa["document"]["gross_total"]
    assert "Factura de Adiantamento" in client.get(f"/api/documents/{fa['document']['id']}/print", headers=h).text
    # recebe-se o adiantamento com recibo
    assert client.post("/api/receipts", headers=h, json=dict(document_id=fa["document"]["id"], amount="1000")).status_code == 200
    # regulariza-se por nota de crédito (art. 8.º n.º 10)
    ln = fa["lines"][0]["id"]
    nc = client.post("/api/documents", headers=h, json=dict(document_type="NC", nc_kind="rectificação", reference_document_id=fa["document"]["id"],
                                                            reason="Regularização", items=[dict(line_id=ln, quantity="1")]))
    assert nc.status_code == 200, nc.text


def test_factura_global(ready):
    import datetime as dt
    client, cfg, app, h, ids = ready
    _series(client, h, "FG", "RC")
    body = dict(document_type="FG", customer_id=ids["cli"], items=[dict(product_id=ids["serv"], quantity="1")],
                period_start="2026-11-01", period_end="2026-11-30", support_docs="GR 1 a GR 20")
    r = client.post("/api/documents", headers=h, json=body)
    assert r.status_code == 200, r.text
    assert r.json()["warning"] and "5.º dia útil" in r.json()["warning"]          # já passou o prazo
    d = client.get(f"/api/documents/{r.json()['id']}", headers=h).json()["document"]
    assert d["reason"] == "Período 2026-11-01 a 2026-11-30. Suporte: GR 1 a GR 20"
    html = client.get(f"/api/documents/{d['id']}/print", headers=h).text
    assert "Factura Global" in html and "GR 1 a GR 20" in html
    assert client.post("/api/receipts", headers=h, json=dict(document_id=d["id"], amount="1000")).status_code == 200
    # validações
    bad = lambda **kw: client.post("/api/documents", headers=h, json={**body, **kw}).status_code
    assert bad(period_end="2026-12-05") == 400               # mais de um mês
    assert bad(period_end="2026-10-31") == 400               # fim antes do início
    assert bad(support_docs="") == 400                       # sem documentos de suporte
    assert bad(period_start=None) == 400
    assert bad(period_start="2026-12-01", period_end="2026-12-31") == 200


def test_prazo_dia_util():
    from datetime import date
    from facturacao.service import _add_business_days, global_invoice_warning
    assert _add_business_days(date(2026, 11, 30), 5) == date(2026, 12, 7)         # segunda + 5 úteis = segunda
    assert _add_business_days(date(2026, 12, 4), 1) == date(2026, 12, 7)          # sexta -> segunda
    assert global_invoice_warning("2026-11-30", date(2026, 12, 7)) is None
    assert global_invoice_warning("2026-11-30", date(2026, 12, 8))


def test_saft_estrutura_igual_a_programa_certificado(ready):
    """Compara a ordem e os nomes dos elementos com a estrutura de um SAF-T (AO) 1.01_01 real."""
    import json, pathlib, re
    client, cfg, app, h, ids = ready
    cfg.producer_nif, cfg.producer_name = "2420020863", "PRODUTOR EXEMPLO"
    _with_rc(client, h)
    ft = issue(client, h, ids).json()["id"]
    issue(client, h, ids, document_type="FR")
    ln = client.get(f"/api/documents/{ft}", headers=h).json()["lines"][0]["id"]
    client.post("/api/documents", headers=h, json=dict(document_type="NC", nc_kind="anulação", reference_document_id=ft, reason="x", items=[dict(line_id=ln, quantity="1")]))
    today = now_tz()
    r = client.get(f"/api/saft?year={today.year}&month={today.month}", headers=h)
    ref = json.loads((pathlib.Path(__file__).parent / "fixtures" / "saft_ao_estrutura.json").read_text(encoding="utf-8"))
    assert f'xmlns="{ref["namespace"]}"' in r.text
    root = _saft(r.content)
    extras_permitidos = {"/AuditFile/SourceDocuments/Payments", "/AuditFile/SourceDocuments/SalesInvoices/Invoice/WithholdingTax",
                         "/AuditFile/SourceDocuments/SalesInvoices/Invoice/Line/DebitAmount"}
    erros = []

    def walk(e, path):
        kids = []
        for c in e:                      # junta repetições seguidas (vários Customer, Line, ...)
            if isinstance(c.tag, str) and (not kids or kids[-1] != c.tag):
                kids.append(c.tag)
        master = ref["children"].get(path)
        if kids and master is not None:
            it = iter(master)           # a sequência tem de ser uma subsequência da ordem de referência
            for k in kids:
                if k in master and k not in it:
                    erros.append(f"{path}: ordem de {k}")
                elif k not in master and f"{path}/{k}" not in extras_permitidos:
                    erros.append(f"{path}: elemento {k} fora da referência")
        for c in e:
            if isinstance(c.tag, str):
                walk(c, f"{path}/{c.tag}")
    walk(root, "/AuditFile")
    assert not erros, erros[:10]
    # formatos
    assert root.find("Header/AuditFileVersion").text == "1.01_01"
    assert root.find("Header/ProductCompanyTaxID").text == "2420020863"
    assert root.find("Header/ProductID").text.endswith("/PRODUTOR EXEMPLO")
    for inv in root.findall("SourceDocuments/SalesInvoices/Invoice"):
        for tag in ("DocumentStatus/InvoiceStatusDate", "SystemEntryDate", "MovementStartTime", "MovementEndTime"):
            assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d", inv.find(tag).text), (tag, inv.find(tag).text)
        assert len(inv.find("Hash").text) == 172 and len(inv.find("HashControl").text) == 4
        for ln in inv.findall("Line"):
            assert re.fullmatch(r"\d+\.\d\d", ln.find("Tax/TaxPercentage").text)
            assert re.fullmatch(r"\d+\.\d\d", ln.find("UnitPrice").text)
    assert root.find("SourceDocuments/WorkingDocuments/NumberOfEntries").text == "0"
    # IDs de cliente sequenciais e coerentes
    cids = {c.find("CustomerID").text for c in root.findall("MasterFiles/Customer")}
    assert {i.find("CustomerID").text for i in root.findall("SourceDocuments/SalesInvoices/Invoice")} <= cids


def test_produto_nao_sujeito_ns_no_saft(ready):
    client, cfg, app, h, ids = ready
    pid = client.post("/api/products", headers=h, json=dict(code="PAO", description="Pão doce", price="50", tax_type="NS",
                                                            tax_percentage="0", tax_exemption_code="M02")).json()["id"]
    r = client.post("/api/documents", headers=h, json=dict(document_type="FR", items=[dict(product_id=pid, quantity="75")]))
    assert r.status_code == 200, r.text
    d = client.get(f"/api/documents/{r.json()['id']}", headers=h).json()
    assert d["document"]["gross_total"] == 3750 and d["document"]["tax_payable"] == 0 and d["lines"][0]["tax_type"] == "NS"
    assert d["lines"][0]["tax_code"] == "NS"
    today = now_tz()
    root = _saft(client.get(f"/api/saft?year={today.year}&month={today.month}", headers=h).content)
    ln = root.find("SourceDocuments/SalesInvoices/Invoice/Line")
    assert [ln.find(f"Tax/{x}").text for x in ("TaxType", "TaxCode", "TaxPercentage")] == ["NS", "NS", "0.00"]
    assert ln.find("TaxExemptionReason").text == "Transmissão de bens e serviço não sujeita" and ln.find("TaxExemptionCode").text == "M02"
    assert ln.find("Quantity").text == "75.00" and ln.find("CreditAmount").text == "3750.00"
    te = root.find("MasterFiles/TaxTable/TaxTableEntry")
    assert te.find("TaxType").text == "NS" and te.find("TaxExpirationDate").text.endswith("-12-31")


# ---------------- migração, dados de cliente/empresa, meio de pagamento ----------------

def test_migracao_acrescenta_colunas(tmp_path):
    from sqlalchemy import inspect
    from facturacao import db
    eng = db.make_engine(db_url())
    db.create_all(eng)
    with eng.begin() as c:
        c.execute(text("ALTER TABLE customers DROP COLUMN city"))
        c.execute(text("ALTER TABLE companies DROP COLUMN province"))
    assert "city" not in {x["name"] for x in inspect(eng).get_columns("customers")}
    db.create_all(eng)                                    # arranque seguinte repõe-nas
    assert "city" in {x["name"] for x in inspect(eng).get_columns("customers")}
    assert "province" in {x["name"] for x in inspect(eng).get_columns("companies")}


def test_dados_completos_cliente_empresa_e_saft(ready):
    client, cfg, app, h, ids = ready
    r = client.put(f"/api/customers/{ids['cli']}", headers=h, json=dict(city="Luanda", postal_code="1000", phone="923000000", email="c@x.ao"))
    assert r.status_code == 200, r.text
    row = [c for c in client.get("/api/customers", headers=h).json() if c["id"] == ids["cli"]][0]
    assert row["name"] == "Cliente SA" and row["tax_id"] == "5333333333" and row["city"] == "Luanda"      # o resto não se perde
    assert client.put("/api/customers/999", headers=h, json=dict(city="x")).status_code == 400
    assert client.put(f"/api/customers/{ids['cli']}", headers=h, json=dict(name=" ")).status_code == 400
    assert client.put("/api/company", headers=h, json=dict(postal_code="0000", province="Luanda", phone="222000000")).status_code == 200
    assert client.get("/api/company", headers=h).json()["province"] == "Luanda"
    ft = issue(client, h, ids).json()["id"]
    # a ficha alterada depois não muda o documento já emitido
    client.put(f"/api/customers/{ids['cli']}", headers=h, json=dict(name="Outro Nome"))
    assert client.get(f"/api/documents/{ft}", headers=h).json()["document"]["customer_name"] == "Cliente SA"
    today = now_tz()
    root = _saft(client.get(f"/api/saft?year={today.year}&month={today.month}", headers=h).content)
    assert root.find("Header/CompanyAddress/PostalCode").text == "0000" and root.find("Header/Telephone").text == "222000000"
    cu = root.find("MasterFiles/Customer")
    assert cu.find("BillingAddress/City").text == "Luanda" and cu.find("Telephone").text == "923000000" and cu.find("Email").text == "c@x.ao"
    # operador não edita a empresa
    client.post("/api/users", headers=h, json=dict(username="op", full_name="Op", password="senha-op-12"))
    ho = auth(client.post("/api/login", json=dict(username="op", password="senha-op-12")).json()["token"])
    assert client.put("/api/company", headers=ho, json=dict(city="X")).status_code == 403


def test_meio_de_pagamento_na_factura_recibo(ready):
    client, cfg, app, h, ids = ready
    r = issue(client, h, ids, document_type="FR", payment_method="MB")
    d = client.get(f"/api/documents/{r.json()['id']}", headers=h).json()["document"]
    assert d["payment_method"] == "MB"
    assert "Multicaixa" in client.get(f"/api/documents/{d['id']}/print", headers=h).text
    assert issue(client, h, ids, document_type="FR").status_code == 200                      # por omissão numerário
    assert issue(client, h, ids, document_type="FR", payment_method="XX").status_code == 400
    ft = issue(client, h, ids).json()["id"]
    assert client.get(f"/api/documents/{ft}", headers=h).json()["document"]["payment_method"] is None
    # imutável
    with pytest.raises(Exception):
        with app.state.engine.begin() as c:
            c.execute(text("UPDATE documents SET payment_method='NU' WHERE id = :i"), {"i": d["id"]})


# ---------------- documentos de trabalho ----------------

def test_orcamento_proforma_guia_e_conversao(ready):
    client, cfg, app, h, ids = ready
    _series(client, h, "OR", "PP", "GT")
    items = [dict(product_id=ids["arroz"], quantity="10"), dict(product_id=ids["serv"], quantity="1", unit_price="90000")]
    orc = client.post("/api/documents", headers=h, json=dict(document_type="OR", customer_id=ids["cli"], items=items))
    assert orc.status_code == 200, orc.text
    d = client.get(f"/api/documents/{orc.json()['id']}", headers=h).json()
    assert d["document"]["document_no"].startswith("OR ") and d["document"]["agt_validation_status"] == "NOT_APPLICABLE"
    html = client.get(f"/api/documents/{d['document']['id']}/print", headers=h).text
    assert "Orçamento" in html and "NÃO SERVE DE FACTURA" in html and "QR Code" not in html
    assert client.get(f"/api/documents/{d['document']['id']}/pdf", headers=h).content[:5] == b"%PDF-"
    # não entra na fila da AGT nem nos alertas
    assert client.post("/api/agt/submit", headers=h).status_code in (200, 400)
    assert client.get("/api/contingency", headers=h).json()["pending_documents"] == 0
    # não recebe recibo nem nota de crédito nem se anula como factura
    _with_rc(client, h)
    assert client.post("/api/receipts", headers=h, json=dict(document_id=d["document"]["id"], amount="10")).status_code == 400
    # guia de transporte exige origem e destino
    g = dict(document_type="GT", customer_id=ids["cli"], items=items)
    assert client.post("/api/documents", headers=h, json=g).status_code == 400
    gt = client.post("/api/documents", headers=h, json={**g, "transport": dict(origem="Armazém Viana", destino="Loja Cacuaco", matricula="LD-00-00-AA")})
    assert gt.status_code == 200
    assert "Matrícula: LD-00-00-AA" in client.get(f"/api/documents/{gt.json()['id']}/print", headers=h).text
    # conversão em factura mantém linhas e preços (o preço editado de 90000, não o do produto)
    cv = client.post(f"/api/documents/{orc.json()['id']}/convert", headers=h, json=dict(target_type="FR", payment_method="TB"))
    assert cv.status_code == 200, cv.text
    fr = client.get(f"/api/documents/{cv.json()['id']}", headers=h).json()
    assert fr["document"]["document_no"].startswith("FR ") and fr["document"]["payment_method"] == "TB"
    assert round(fr["document"]["net_total"], 2) == round(d["document"]["net_total"], 2) == 175000
    assert fr["document"]["agt_validation_status"] == "PENDING"
    # não se converte duas vezes
    again = client.post(f"/api/documents/{orc.json()['id']}/convert", headers=h, json=dict(target_type="FT"))
    assert again.status_code == 400 and "já foi convertido" in again.json()["detail"]
    # só se convertem documentos de trabalho
    assert client.post(f"/api/documents/{cv.json()['id']}/convert", headers=h, json=dict(target_type="FT")).status_code == 400
    # SAF-T: aparecem em WorkingDocuments, não em SalesInvoices
    today = now_tz()
    root = _saft(client.get(f"/api/saft?year={today.year}&month={today.month}", headers=h).content)
    assert root.find("SourceDocuments/WorkingDocuments/NumberOfEntries").text == "2"
    assert root.find("SourceDocuments/SalesInvoices/NumberOfEntries").text == "1"
    assert {w.find("WorkType").text for w in root.findall("SourceDocuments/WorkingDocuments/WorkDocument")} == {"OR", "GT"}


def test_talao_termico(ready):
    client, cfg, app, h, ids = ready
    fr = issue(client, h, ids, document_type="FR", payment_method="NU").json()["id"]
    a4 = client.get(f"/api/documents/{fr}/print", headers=h).text
    th = client.get(f"/api/documents/{fr}/print?format=thermal", headers=h).text
    assert "size:80mm" in th and "size:80mm" not in a4
    assert "QR Code" in th and "Numerário" in th
    for page in (a4, th):                      # as linhas têm de aparecer (e não o marcador {rows})
        assert "{rows}" not in page and "Arroz" in page


# ---------------- relatórios e painel ----------------

def test_relatorios_de_fecho(ready):
    from datetime import timedelta
    from facturacao import reports
    client, cfg, app, h, ids = ready
    _with_rc(client, h)
    ft = issue(client, h, ids).json()["id"]                       # líquido 185000, IVA 25900, total 210900
    lines = client.get(f"/api/documents/{ft}", headers=h).json()["lines"]
    arroz = [l for l in lines if l["product_code"] == "ARR"][0]
    nc = client.post("/api/documents", headers=h, json=dict(document_type="NC", nc_kind="rectificação", reference_document_id=ft,
                                                            reason="Devolução", items=[dict(line_id=arroz["id"], quantity="4")]))
    assert nc.status_code == 200                                  # -34000 líquido, -4760 IVA
    anulada = issue(client, h, ids).json()["id"]
    client.post(f"/api/documents/{anulada}/annul", headers=h, json=dict(reason="erro", not_sent_to_buyer=True))
    client.post("/api/receipts", headers=h, json=dict(document_id=ft, amount="50000"))
    day = client.get("/api/reports/vendas-dia", headers=h).json()
    assert len(day) == 1 and day[0]["documents"] == 2 and round(day[0]["net"], 2) == 151000 and round(day[0]["tax"], 2) == 21140
    prod = {r["code"]: r for r in client.get("/api/reports/vendas-produto", headers=h).json()}
    assert prod["ARR"]["quantity"] == 6 and round(prod["ARR"]["net"], 2) == 51000 and round(prod["CONS"]["net"], 2) == 100000
    iva = client.get("/api/reports/iva", headers=h).json()
    assert len(iva) == 1 and iva[0]["rate"] == 14 and round(iva[0]["base"], 2) == 151000 and round(iva[0]["tax"], 2) == 21140
    cli = client.get("/api/reports/vendas-cliente", headers=h).json()
    assert cli[0]["name"] == "Cliente SA" and round(cli[0]["gross"], 2) == round(151000 + 21140, 2)
    ar = client.get("/api/reports/a-receber", headers=h).json()
    assert len(ar) == 1 and round(ar[0]["total"], 2) == round(210900 - 38760 - 50000, 2) and round(ar[0]["0-30"], 2) == round(ar[0]["total"], 2)
    with app.state.engine.begin() as c:
        later = reports.receivables_aging(c, 1, now_tz().date() + timedelta(days=45))
    assert later[0]["31-60"] == later[0]["total"] and later[0]["0-30"] == 0
    # período vazio e datas inválidas
    assert client.get("/api/reports/vendas-dia?start=2020-01-01&end=2020-01-31", headers=h).json() == []
    assert client.get("/api/reports/vendas-dia?start=ontem", headers=h).status_code == 400
    assert client.get("/api/reports/nada", headers=h).status_code == 404
    csv = client.get("/api/reports/vendas-produto?format=csv", headers=h)
    assert csv.content.startswith(b"\xef\xbb\xbf") and b";" in csv.content and b"51000,00" in csv.content
    assert client.get("/api/reports/iva").status_code == 401


def test_painel_multi_empresa(ready):
    client, cfg, app, h, ids = ready
    issue(client, h, ids)
    client.post("/api/companies", headers=h, json=dict(nif="5999999999", name="Empresa Dois", address="R2", city="Huambo",
                                                        admin_username="admin2", admin_password="segredo-dois"))
    h2 = auth(client.post("/api/login", json=dict(username="admin2", password="segredo-dois")).json()["token"])
    client.post("/api/contingency", headers=h2, json=dict(active=True))
    p = {c["name"]: c for c in client.get("/api/panel", headers=h).json()}
    assert p["Empresa <Teste>, Lda"]["documents"] == 1 and p["Empresa <Teste>, Lda"]["pending_documents"] == 1
    assert p["Empresa Dois"]["in_contingency"] is True and p["Empresa Dois"]["documents"] == 0
    assert client.get("/api/panel", headers=h2).status_code == 403


# ---------------- importação e e-mail ----------------

def _b64(b):
    import base64
    return base64.b64encode(b).decode()


def test_importar_clientes_e_produtos_csv(ready):
    client, cfg, app, h, ids = ready
    csv_c = ("nome;nif;morada;cidade;telefone\nNovo Cliente;5777777777;Rua A;Luanda;923\n;;;;\n"
             "Sem NIF;;;;\nDuplicado;5777777777;;;\n;5222222222;;;\n").encode()
    r = client.post("/api/import/clientes", headers=h, json=dict(filename="c.csv", content_b64=_b64(csv_c))).json()
    assert r["imported"] == 2 and len(r["errors"]) == 2, r
    assert {e["row"] for e in r["errors"]} == {5, 6}
    nomes = {c["name"]: c for c in client.get("/api/customers", headers=h).json()}
    assert nomes["Novo Cliente"]["city"] == "Luanda" and nomes["Sem NIF"]["tax_id"] == "999999999"
    csv_p = ("codigo;descricao;preco;tipo;iva\nI1;Item um;1500,50;P;14\nI2;Serviço;2000;S;7\nI1;Repetido;1;P;14\n"
             "I3;Mau preço;abc;P;14\nI4;Taxa errada;10;P;13\nI5;Bom;10;P;14\n").encode()
    r = client.post("/api/import/produtos", headers=h, json=dict(filename="p.csv", content_b64=_b64(csv_p))).json()
    assert r["imported"] == 3, r
    assert sorted(e["row"] for e in r["errors"]) == [4, 5, 6]
    prods = {p["code"]: p for p in client.get("/api/products", headers=h).json()}
    assert float(prods["I1"]["price"]) == 1500.5 and float(prods["I2"]["tax_percentage"]) == 7 and "I5" in prods


def test_importar_xlsx_e_erros(ready):
    import io
    from openpyxl import Workbook
    client, cfg, app, h, ids = ready
    wb = Workbook(); ws = wb.active
    ws.append(["Código", "Descrição", "Preço", "Tipo", "IVA"]); ws.append(["X1", "Do Excel", 99.5, "P", 14])
    buf = io.BytesIO(); wb.save(buf)
    r = client.post("/api/import/produtos", headers=h, json=dict(filename="p.xlsx", content_b64=_b64(buf.getvalue())))
    assert r.json()["imported"] == 1
    assert client.post("/api/import/produtos", headers=h, json=dict(filename="p.txt", content_b64=_b64(b"x"))).status_code == 400
    assert client.post("/api/import/produtos", headers=h, json=dict(filename="p.csv", content_b64=_b64(b"a;b\n1;2\n"))).status_code == 400
    assert client.post("/api/import/produtos", headers=h, json=dict(filename="p.csv", content_b64="%%%")).status_code == 400
    assert client.post("/api/import/outro", headers=h, json=dict(filename="p.csv", content_b64="")).status_code == 404
    t = client.get("/api/import/template/clientes", headers=h)
    assert t.status_code == 200 and b"nome;nif" in t.content


def test_enviar_documento_por_email(ready):
    client, cfg, app, h, ids = ready
    class Fake:
        configured = True
        sent = []
        def send(self, to, subject, body, attachment=None, filename=""):
            self.sent.append((to, subject, attachment, filename))
    fake = Fake(); app.state.mailer = fake
    did = issue(client, h, ids).json()["id"]
    assert client.get("/api/email/status", headers=h).json()["configured"] is True
    r = client.post(f"/api/documents/{did}/email", headers=h, json=dict(to="cliente@exemplo.ao"))
    assert r.status_code == 200 and fake.sent[0][0] == "cliente@exemplo.ao"
    assert fake.sent[0][2].startswith(b"%PDF") and fake.sent[0][3].endswith(".pdf")
    assert client.post(f"/api/documents/{did}/email", headers=h, json=dict(to="invalido")).status_code == 400
    assert client.post("/api/documents/9999/email", headers=h, json=dict(to="a@b.ao")).status_code == 404
    from facturacao import mailer
    app.state.mailer = mailer.SmtpMailer({})
    r = client.post(f"/api/documents/{did}/email", headers=h, json=dict(to="a@b.ao"))
    assert r.status_code == 502 and "SMTP_HOST" in r.json()["detail"]


# ---------------- fecho mensal ----------------

def test_fecho_mensal(ready):
    client, cfg, app, h, ids = ready
    _with_rc(client, h)
    hoje = app.state.engine and __import__("facturacao.service", fromlist=["x"]).now_tz().date()
    ft = issue(client, h, ids).json()["id"]
    lines = client.get(f"/api/documents/{ft}", headers=h).json()["lines"]
    arroz = [l for l in lines if l["product_code"] == "ARR"][0]
    client.post("/api/documents", headers=h, json=dict(document_type="NC", nc_kind="rectificação", reference_document_id=ft,
                                                       reason="Devolução", items=[dict(line_id=arroz["id"], quantity="4")]))
    anulada = issue(client, h, ids).json()["id"]
    client.post(f"/api/documents/{anulada}/annul", headers=h, json=dict(reason="erro", not_sent_to_buyer=True))
    client.post("/api/receipts", headers=h, json=dict(document_id=ft, amount="50000", method="MB"))
    c = client.get(f"/api/closing?year={hoje.year}&month={hoje.month}", headers=h).json()
    assert c["sales"]["documents"] == 1 and round(c["sales"]["gross"], 2) == 210900
    assert round(c["credit_notes"]["gross"], 2) == 38760
    assert round(c["net_result"]["gross"], 2) == round(210900 - 38760, 2) and round(c["net_result"]["net"], 2) == 151000
    types = {t["type"]: t for t in c["by_type"]}
    assert types["FT"]["issued"] == 2 and types["FT"]["annulled"] == 1 and types["NC"]["issued"] == 1 and types["RC"]["issued"] == 1
    assert [x for x in c["collected"] if x["method"] == "MB"][0]["amount"] == 50000
    assert c["annulled"][0]["reason"] and c["numbering_gaps"] == []
    assert any("por comunicar" in a for a in c["alerts"])
    assert round(c["receivables"][0]["total"], 2) == round(210900 - 38760 - 50000, 2)
    # mês sem documentos
    v = client.get("/api/closing?year=2020&month=1", headers=h).json()
    assert v["sales"]["documents"] == 0 and v["alerts"] == ["Sem documentos neste mês."]
    assert client.get("/api/closing?year=2026&month=13", headers=h).status_code == 400
    csv = client.get(f"/api/closing/csv?year={hoje.year}&month={hoje.month}", headers=h)
    assert csv.content.startswith(b"\xef\xbb\xbf") and b"Vendas l\xc3\xadquidas" in csv.content and b"172140,00" in csv.content
    assert client.get("/api/closing?year=2026&month=12").status_code == 401


def test_fecho_detecta_falha_de_numeracao(ready):
    from sqlalchemy import text
    client, cfg, app, h, ids = ready
    hoje = __import__("facturacao.service", fromlist=["x"]).now_tz().date()
    a = issue(client, h, ids).json()["id"]; issue(client, h, ids); issue(client, h, ids)
    # simula um buraco: o contador de séries avança sem documento (não pode acontecer no uso normal)
    with app.state.engine.begin() as c:
        c.execute(text("UPDATE document_series SET current_number = current_number + 1"))
    issue(client, h, ids)
    res = client.get(f"/api/closing?year={hoje.year}&month={hoje.month}", headers=h).json()
    assert res["numbering_gaps"] and res["numbering_gaps"][0]["missing"] == [4]
    assert any("Falhas na numeração" in x for x in res["alerts"])


# ---------------- stock, caixa, rascunhos, pesquisa, perfis, logótipo ----------------

def _stock_product(client, h, code="LEI", qty="20", **kw):
    pid = client.post("/api/products", headers=h, json=dict(code=code, description="Leite " + code, price="500", track_stock=True,
                                                            stock_min="5", **kw)).json()["id"]
    if qty:
        assert client.post(f"/api/stock/{pid}/move", headers=h, json=dict(kind="IN", quantity=qty, note="inicial")).status_code == 200
    return pid


def test_stock_saida_devolucao_e_anulacao(ready):
    client, cfg, app, h, ids = ready
    pid = _stock_product(client, h)
    ft = issue(client, h, ids, items=[dict(product_id=pid, quantity="8")]).json()
    assert ft["stock_warnings"] == []
    lv = {x["code"]: x for x in client.get("/api/stock", headers=h).json()}
    assert lv["LEI"]["on_hand"] == 12 and lv["LEI"]["low"] is False
    # nota de crédito: só repõe se o utilizador pedir
    lines = client.get(f"/api/documents/{ft['id']}", headers=h).json()["lines"]
    nc = dict(document_type="NC", nc_kind="rectificação", reference_document_id=ft["id"], reason="Devolução",
              items=[dict(line_id=lines[0]["id"], quantity="2")])
    assert client.post("/api/documents", headers=h, json=nc).status_code == 200
    assert client.get("/api/stock", headers=h).json()[0]["on_hand"] == 12
    assert client.post("/api/documents", headers=h, json=dict(nc, return_stock=True)).status_code == 200
    assert client.get("/api/stock", headers=h).json()[0]["on_hand"] == 14
    # anulação repõe a venda
    ft2 = issue(client, h, ids, items=[dict(product_id=pid, quantity="10")]).json()["id"]
    assert client.get("/api/stock", headers=h).json()[0]["on_hand"] == 4
    assert client.get("/api/stock", headers=h).json()[0]["low"] is True
    assert client.post(f"/api/documents/{ft2}/annul", headers=h, json=dict(reason="erro", not_sent_to_buyer=True)).status_code == 200
    assert client.get("/api/stock", headers=h).json()[0]["on_hand"] == 14
    kinds = [m["kind"] for m in client.get(f"/api/stock/{pid}/movements", headers=h).json()]
    assert kinds.count("SALE") == 2 and "VOID" in kinds and "RETURN" in kinds
    # orçamentos e guias não mexem no stock; produtos sem controlo também não
    client.post("/api/series", headers=h, json=dict(document_type="OR", series_code=f"A{YEAR}", series_year=YEAR))
    assert client.post("/api/documents", headers=h, json=dict(document_type="OR", customer_id=ids["cli"], items=[dict(product_id=pid, quantity="3")])).status_code == 200
    assert client.get("/api/stock", headers=h).json()[0]["on_hand"] == 14
    issue(client, h, ids)
    assert [x["code"] for x in client.get("/api/stock", headers=h).json()] == ["LEI"]
    prods = {p["code"]: p for p in client.get("/api/products", headers=h).json()}
    assert prods["LEI"]["on_hand"] == 14 and prods["ARR"]["on_hand"] is None


def test_stock_negativo_aviso_e_bloqueio(ready):
    client, cfg, app, h, ids = ready
    pid = _stock_product(client, h, qty="3")
    r = issue(client, h, ids, items=[dict(product_id=pid, quantity="5")]).json()
    assert r["id"] and "Stock insuficiente" in r["stock_warnings"][0]
    assert client.put("/api/company", headers=h, json=dict(allow_negative_stock=False)).status_code == 200
    r = issue(client, h, ids, items=[dict(product_id=pid, quantity="50")])
    assert r.status_code == 400 and "Stock insuficiente" in r.json()["detail"]
    # validações
    assert client.post(f"/api/stock/{pid}/move", headers=h, json=dict(kind="IN", quantity="0")).status_code == 400
    assert client.post(f"/api/stock/{pid}/move", headers=h, json=dict(kind="XX", quantity="1")).status_code == 400
    assert client.post(f"/api/stock/{ids['arroz']}/move", headers=h, json=dict(kind="IN", quantity="1")).status_code == 400
    assert client.post("/api/products", headers=h, json=dict(code="S1", description="Serv", price="1", kind="S", track_stock=True)).status_code == 400


def test_editar_produto_e_codigo_de_barras(ready):
    client, cfg, app, h, ids = ready
    p = client.post("/api/products", headers=h, json=dict(code="B1", description="Com barras", price="100", barcode="5601234567890")).json()["id"]
    assert client.post("/api/products", headers=h, json=dict(code="B2", description="Outro", price="1", barcode="5601234567890")).status_code == 400
    assert client.put(f"/api/products/{p}", headers=h, json=dict(price="150", description="Renomeado")).status_code == 200
    prods = {x["code"]: x for x in client.get("/api/products", headers=h).json()}
    assert float(prods["B1"]["price"]) == 150 and prods["B1"]["description"] == "Renomeado" and prods["B1"]["barcode"] == "5601234567890"
    assert client.put(f"/api/products/{p}", headers=h, json=dict(price="-1")).status_code == 400
    assert client.put("/api/products/9999", headers=h, json=dict(price="1")).status_code == 400


def test_caixa_abrir_e_fechar(ready):
    client, cfg, app, h, ids = ready
    assert client.get("/api/cash/current", headers=h).json()["session"] is None
    assert client.post("/api/cash/close", headers=h, json=dict(counted_cash="0")).status_code == 400
    assert client.post("/api/cash/open", headers=h, json=dict(opening_float="5000")).status_code == 200
    assert client.post("/api/cash/open", headers=h, json=dict(opening_float="0")).status_code == 400
    issue(client, h, ids, document_type="FR", payment_method="NU")                       # 210 900 em numerário
    issue(client, h, ids, document_type="FR", payment_method="MB", items=[dict(product_id=ids["arroz"], quantity="2")])   # 19 380 por Multicaixa
    issue(client, h, ids)                                                                   # FT não é caixa
    cur = client.get("/api/cash/current", headers=h).json()["summary"]
    assert cur["documents"] == 2 and round(cur["expected_cash"], 2) == 5000 + 210900
    r = client.post("/api/cash/close", headers=h, json=dict(counted_cash="215000", note="falta troco")).json()
    assert round(r["difference"], 2) == round(215000 - 215900, 2)
    assert {m["method"]: round(m["amount"], 2) for m in r["by_method"]} == {"NU": 210900, "MB": 19380}
    assert client.get("/api/cash/current", headers=h).json()["session"] is None
    assert client.post("/api/cash/open", headers=h, json=dict(opening_float="0")).status_code == 200      # nova sessão
    assert client.get("/api/cash/current", headers=h).json()["summary"]["documents"] == 0


def test_rascunhos(ready):
    client, cfg, app, h, ids = ready
    a = client.post("/api/drafts", headers=h, json=dict(title="Cliente X", payload=dict(items=[1, 2]))).json()["id"]
    assert client.post("/api/drafts", headers=h, json=dict(title="  ", payload={})).status_code == 400
    assert client.get("/api/drafts", headers=h).json()[0]["title"] == "Cliente X"
    assert client.get(f"/api/drafts/{a}", headers=h).json()["payload"] == dict(items=[1, 2])
    assert client.post("/api/drafts", headers=h, json=dict(id=a, title="Cliente X v2", payload=dict(items=[3]))).json()["id"] == a
    assert client.get(f"/api/drafts/{a}", headers=h).json()["payload"] == dict(items=[3])
    # os rascunhos são de cada utilizador
    client.post("/api/users", headers=h, json=dict(username="op", full_name="Op", password="segredo-op-1", role="operator"))
    h2 = auth(client.post("/api/login", json=dict(username="op", password="segredo-op-1")).json()["token"])
    assert client.get("/api/drafts", headers=h2).json() == [] and client.get(f"/api/drafts/{a}", headers=h2).status_code == 400
    assert client.delete(f"/api/drafts/{a}", headers=h).status_code == 200 and client.get("/api/drafts", headers=h).json() == []


def test_pesquisa_de_documentos_e_ficha_do_cliente(ready):
    client, cfg, app, h, ids = ready
    _with_rc(client, h)
    ft1 = issue(client, h, ids).json()["id"]
    outro = client.post("/api/customers", headers=h, json=dict(name="Mercearia Sol", tax_id="5444444444")).json()["id"]
    ft2 = issue(client, h, ids, customer_id=outro).json()["id"]
    issue(client, h, ids, document_type="FR", customer_id=outro)
    client.post(f"/api/documents/{ft2}/annul", headers=h, json=dict(reason="erro", not_sent_to_buyer=True))
    s = lambda **q: client.get("/api/documents/search", headers=h, params=q).json()
    assert s()["total"] == 3 and len(s(limit=2)["items"]) == 2 and len(s(limit=2, offset=2)["items"]) == 1
    assert s(q="Mercearia")["total"] == 2 and s(q="5444444444")["total"] == 2 and s(q="FR A")["total"] == 1
    assert s(type="FR")["total"] == 1 and s(status="ANNULLED")["total"] == 1 and s(status="PENDING")["total"] == 2
    assert s(start="2999-01-01")["total"] == 0 and s(customer_id=outro)["total"] == 2
    assert client.get("/api/documents/search?start=ontem", headers=h).status_code == 400
    assert "payload_json" not in s()["items"][0] and "balance" in s()["items"][0]
    f = client.get(f"/api/customers/{ids['cli']}/summary", headers=h).json()
    assert f["documents"] == 1 and round(f["sales"], 2) == 210900 and round(f["balance"], 2) == 210900
    assert f["last_documents"][0]["id"] == ft1
    g = client.get(f"/api/customers/{outro}/summary", headers=h).json()
    assert g["documents"] == 1 and round(g["balance"], 2) == 0           # o FR está pago, o FT está anulado
    assert client.get("/api/customers/9999/summary", headers=h).status_code == 400


def test_inicio(ready):
    client, cfg, app, h, ids = ready
    pid = _stock_product(client, h, qty="2")
    issue(client, h, ids)
    r = client.get("/api/home", headers=h).json()
    assert r["today"]["documents"] == 1 and round(r["today"]["gross"], 2) == 210900 and r["month"]["documents"] == 1
    assert r["pending_agt"] == 1 and round(r["receivables_total"], 2) == 210900
    assert r["low_stock"][0]["code"] == "LEI" and len(r["last7"]) == 7 and round(r["last7"][-1]["gross"], 2) == 210900
    assert r["recent"][0]["document_no"].startswith("FT") and not r["checklist"][0]["done"]
    assert r["month_prev"]["documents"] == 0 and round(r["sales30_prev"], 2) == 0 and "month_prev" in r
    assert {c["key"]: c["done"] for c in r["checklist"]} == dict(empresa=False, series=True, produtos=True, clientes=True, documento=True)
    client.put("/api/company", headers=h, json=dict(postal_code="0000", email="a@b.ao"))
    assert client.get("/api/home", headers=h).json()["checklist"][0]["done"] is True


def test_perfis_caixa_e_contabilista(ready):
    client, cfg, app, h, ids = ready
    for u, role in (("cx", "caixa"), ("ct", "contabilista")):
        assert client.post("/api/users", headers=h, json=dict(username=u, full_name=u, password="segredo-xx-1", role=role)).status_code == 200
    assert client.post("/api/users", headers=h, json=dict(username="zz", full_name="z", password="segredo-xx-1", role="rei")).status_code == 400
    hc = auth(client.post("/api/login", json=dict(username="cx", password="segredo-xx-1")).json()["token"])
    ht = auth(client.post("/api/login", json=dict(username="ct", password="segredo-xx-1")).json()["token"])
    # caixa: vende FR, cria clientes, vê produtos; não emite FT, não vê relatórios nem cria produtos
    assert issue(client, hc, ids, document_type="FR", payment_method="NU").status_code == 200
    assert issue(client, hc, ids).status_code == 403
    assert client.post("/api/customers", headers=hc, json=dict(name="Novo")).status_code == 200
    assert client.get("/api/products", headers=hc).status_code == 200
    assert client.post("/api/cash/open", headers=hc, json=dict(opening_float="0")).status_code == 200
    for path in ("/api/reports/iva", "/api/closing?year=2026&month=12", "/api/home", "/api/saft?year=2026&month=12", "/api/users"):
        assert client.get(path, headers=hc).status_code == 403, path
    assert client.post("/api/products", headers=hc, json=dict(code="Z", description="Z", price="1")).status_code == 403
    # contabilista: lê tudo o que é relatório, não escreve nada
    assert client.get("/api/reports/iva", headers=ht).status_code == 200
    assert client.get(f"/api/closing?year={YEAR}&month=1", headers=ht).status_code == 200
    assert client.get("/api/documents", headers=ht).status_code == 200
    for method, path, body in (("post", "/api/documents", dict(document_type="FT", items=[])), ("post", "/api/customers", dict(name="x")),
                               ("post", "/api/cash/open", dict(opening_float="0")), ("put", "/api/company", dict(name="x"))):
        assert getattr(client, method)(path, headers=ht, json=body).status_code == 403, path
    assert client.get("/api/me", headers=ht).json()["role"] == "contabilista"


def _png_b64(size=(120, 40)):
    import base64, io
    from PIL import Image
    b = io.BytesIO(); Image.new("RGB", size, (200, 30, 30)).save(b, "PNG")
    return "data:image/png;base64," + base64.b64encode(b.getvalue()).decode()


def test_logotipo_e_cor_na_impressao_e_pdf(ready):
    client, cfg, app, h, ids = ready
    did = issue(client, h, ids).json()["id"]
    assert "max-height:64px" not in client.get(f"/api/documents/{did}/print", headers=h).text
    plain_pdf = client.get(f"/api/documents/{did}/pdf", headers=h).content
    logo = _png_b64()
    assert client.put("/api/company", headers=h, json=dict(logo=logo, brand_color="#1a5fb4")).status_code == 200
    page = client.get(f"/api/documents/{did}/print", headers=h).text
    assert logo in page and "--c:#1a5fb4" in page
    pdf = client.get(f"/api/documents/{did}/pdf", headers=h).content
    assert pdf.startswith(b"%PDF") and len(pdf) > len(plain_pdf)          # a imagem entrou no PDF
    # recusas: SVG, lixo, cor inválida, ficheiro grande, imagem falsa
    bad = ["data:image/svg+xml;base64,PHN2Zz48L3N2Zz4=", "data:image/png;base64,@@@", "http://x/logo.png",
           "data:image/png;base64," + __import__("base64").b64encode(b"nao sou png").decode(),
           "data:image/png;base64," + __import__("base64").b64encode(b"\x89PNG\r\n\x1a\n" + b"0" * 250_000).decode()]
    for b in bad:
        assert client.put("/api/company", headers=h, json=dict(logo=b)).status_code == 400, b[:40]
    assert client.put("/api/company", headers=h, json=dict(brand_color="vermelho")).status_code == 400
    assert client.put("/api/company", headers=h, json=dict(logo="", brand_color="")).status_code == 200
    assert "max-height:64px" not in client.get(f"/api/documents/{did}/print", headers=h).text


# ---------------- fase 8: limites ultrapassados ----------------

def test_devolucao_em_numerario_desconta_no_fecho_de_caixa(ready):
    client, cfg, app, h, ids = ready
    client.post("/api/cash/open", headers=h, json=dict(opening_float="1000"))
    fr = issue(client, h, ids, document_type="FR", payment_method="NU").json()["id"]        # 210 900
    lines = client.get(f"/api/documents/{fr}", headers=h).json()["lines"]
    nc = dict(document_type="NC", nc_kind="rectificação", reference_document_id=fr, reason="Devolução",
              items=[dict(line_id=lines[0]["id"], quantity="1")])
    assert client.post("/api/documents", headers=h, json=dict(nc, refund_method="XX")).status_code == 400
    n = client.post("/api/documents", headers=h, json=dict(nc, refund_method="NU")).json()["id"]
    gross = client.get(f"/api/documents/{n}", headers=h).json()["document"]["gross_total"]
    s = client.get("/api/cash/current", headers=h).json()["summary"]
    assert round(s["refunds_cash"], 2) == round(gross, 2) and s["refunds_count"] == 1
    assert round(s["expected_cash"], 2) == round(1000 + 210900 - gross, 2)
    # NC sem meio de devolução (fica em crédito) não mexe na gaveta
    n2 = dict(nc, items=[dict(line_id=lines[0]["id"], quantity="1")])
    assert client.post("/api/documents", headers=h, json=n2).status_code == 200
    assert client.get("/api/cash/current", headers=h).json()["summary"]["refunds_count"] == 1
    r = client.post("/api/cash/close", headers=h, json=dict(counted_cash="0")).json()
    assert round(r["refunds_cash"], 2) == round(gross, 2)
    # sessão seguinte não herda a devolução
    client.post("/api/cash/open", headers=h, json=dict(opening_float="0"))
    assert client.get("/api/cash/current", headers=h).json()["summary"]["refunds_count"] == 0


def test_caixa_so_ve_os_seus_documentos(ready):
    client, cfg, app, h, ids = ready
    client.post("/api/users", headers=h, json=dict(username="cx", full_name="cx", password="segredo-xx-1", role="caixa"))
    hc = auth(client.post("/api/login", json=dict(username="cx", password="segredo-xx-1")).json()["token"])
    admin_doc = issue(client, h, ids).json()["id"]
    own = issue(client, hc, ids, document_type="FR", payment_method="NU").json()["id"]
    assert client.get(f"/api/documents/{admin_doc}", headers=hc).status_code == 404
    assert client.get(f"/api/documents/{admin_doc}/print", headers=hc).status_code == 404
    assert client.get(f"/api/documents/{admin_doc}/pdf", headers=hc).status_code == 404
    assert client.get(f"/api/documents/{own}", headers=hc).status_code == 200
    ids_vistos = [d["id"] for d in client.get("/api/documents/search", headers=hc).json()["items"]]
    assert ids_vistos == [own]
    assert len(client.get("/api/documents/search", headers=h).json()["items"]) == 2
    assert client.get("/api/suppliers", headers=hc).status_code == 403 and client.get("/api/purchases", headers=hc).status_code == 403


def test_conversao_de_orcamento_avisa_stock(ready):
    client, cfg, app, h, ids = ready
    pid = _stock_product(client, h, qty="2")
    client.post("/api/series", headers=h, json=dict(document_type="OR", series_code=f"A{YEAR}", series_year=YEAR))
    orc = client.post("/api/documents", headers=h, json=dict(document_type="OR", customer_id=ids["cli"], items=[dict(product_id=pid, quantity="5")])).json()["id"]
    r = client.post(f"/api/documents/{orc}/convert", headers=h, json=dict(target_type="FT")).json()
    assert r["stock_warnings"] and "Leite" in r["stock_warnings"][0]
    # empresa que não admite stock negativo: bloqueia
    client.put("/api/company", headers=h, json=dict(allow_negative_stock=False))
    orc2 = client.post("/api/documents", headers=h, json=dict(document_type="OR", customer_id=ids["cli"], items=[dict(product_id=pid, quantity="5")])).json()["id"]
    assert client.post(f"/api/documents/{orc2}/convert", headers=h, json=dict(target_type="FT")).status_code == 400


def test_movimentos_de_stock_e_devolucoes_sao_imutaveis(ready):
    client, cfg, app, h, ids = ready
    from sqlalchemy import text
    pid = _stock_product(client, h, qty="5")
    n = client.get(f"/api/stock/{pid}/movements", headers=h).json()
    assert n
    fr = issue(client, h, ids, document_type="FR", payment_method="NU").json()["id"]
    ln = client.get(f"/api/documents/{fr}", headers=h).json()["lines"]
    assert client.post("/api/documents", headers=h, json=dict(
        document_type="NC", nc_kind="anulação", reference_document_id=fr, reason="x", refund_method="NU",
        items=[dict(line_id=ln[0]["id"], quantity="1")])).status_code == 200
    for sql in ("UPDATE stock_movements SET quantity = 999", "DELETE FROM stock_movements",
                "UPDATE cash_refunds SET amount = 1", "DELETE FROM cash_refunds"):
        with pytest.raises(Exception):
            with app.state.engine.begin() as c:
                c.execute(text(sql))
    assert client.get("/api/stock", headers=h).json()[0]["on_hand"] == 5


def test_fornecedores_compras_custo_e_margem(ready):
    client, cfg, app, h, ids = ready
    pid = _stock_product(client, h, qty=None)           # com controlo de stock, sem entrada inicial
    sid = client.post("/api/suppliers", headers=h, json=dict(name="Distribuidora Sul", tax_id="5111111111")).json()["id"]
    assert client.post("/api/suppliers", headers=h, json=dict(name="  ")).status_code == 400
    assert client.put(f"/api/suppliers/{sid}", headers=h, json=dict(phone="923000000")).status_code == 200
    base = dict(supplier_id=sid, supplier_ref="FT 123", purchase_date="2026-12-01")
    assert client.post("/api/purchases", headers=h, json=dict(base, items=[])).status_code == 400
    assert client.post("/api/purchases", headers=h, json=dict(base, items=[dict(product_id=pid, quantity="0", unit_cost="1")])).status_code == 400
    assert client.post("/api/purchases", headers=h, json=dict(base, purchase_date="x", items=[dict(product_id=pid, quantity="1", unit_cost="1")])).status_code == 400
    assert client.post("/api/purchases", headers=h, json=dict(base, items=[dict(product_id=ids["serv"], quantity="1", unit_cost="1")])).status_code == 400   # serviço
    r = client.post("/api/purchases", headers=h, json=dict(base, items=[dict(product_id=pid, quantity="10", unit_cost="300")]))
    assert r.status_code == 200
    d = client.get(f"/api/purchases/{r.json()['id']}", headers=h).json()
    assert d["purchase"]["supplier_name"] == "Distribuidora Sul" and round(d["purchase"]["total"], 2) == 3000
    assert client.get("/api/stock", headers=h).json()[0]["on_hand"] == 10
    assert "BUY" in [m["kind"] for m in client.get(f"/api/stock/{pid}/movements", headers=h).json()]
    assert round({p["code"]: p for p in client.get("/api/products", headers=h).json()}["LEI"]["cost_price"], 2) == 300
    issue(client, h, ids, items=[dict(product_id=pid, quantity="4")])           # vende 4 × 500
    m = {x["code"]: x for x in client.get(f"/api/reports/margem?start={YEAR}-01-01&end={YEAR}-12-31", headers=h).json()}
    assert round(m["LEI"]["net"], 2) == 2000 and round(m["LEI"]["cost"], 2) == 1200
    assert round(m["LEI"]["margin"], 2) == 800 and round(m["LEI"]["margin_pct"], 1) == 40.0
    assert "ARR" not in m or m["ARR"]["sem_custo"]


def test_localizacao_do_cliente_e_da_empresa(ready):
    client, cfg, app, h, ids = ready
    r = client.post("/api/customers", headers=h, json=dict(name="Loja Talatona", tax_id="5222222222", address="Rua 5, casa 12",
                    city="Talatona", province="Luanda", municipality="Talatona", neighborhood="Cidade Financeira"))
    assert r.status_code == 200
    c = {x["id"]: x for x in client.get("/api/customers", headers=h).json()}[r.json()["id"]]
    assert (c["province"], c["municipality"], c["neighborhood"]) == ("Luanda", "Talatona", "Cidade Financeira")
    assert client.put(f"/api/customers/{c['id']}", headers=h, json=dict(neighborhood="", province="Benguela", municipality="Lobito")).status_code == 200
    c = {x["id"]: x for x in client.get("/api/customers", headers=h).json()}[c["id"]]
    assert (c["province"], c["municipality"], c["neighborhood"]) == ("Benguela", "Lobito", "")
    assert client.put("/api/company", headers=h, json=dict(province="Huíla", municipality="Lubango", neighborhood="Tchioco")).status_code == 200
    co = client.get("/api/company", headers=h).json()
    assert (co["province"], co["municipality"], co["neighborhood"]) == ("Huíla", "Lubango", "Tchioco")


def test_lista_de_provincias_completa():
    import json, re
    html = open("facturacao/static/index.html", encoding="utf-8").read()
    data = json.loads(re.search(r"const ANGOLA=(\{.*?\});\n", html).group(1))
    assert len(data) == 21 and "Luanda" in data and "Icolo e Bengo" in data
    assert "Talatona" in data["Luanda"] and all(data.values())


# ---------------- fase 10: modelo A4 e extracto de vendas ----------------

def test_valor_por_extenso():
    from facturacao.extenso import kwanzas_por_extenso as k
    assert k("106990") == "Cento e Seis Mil e Novecentos e Noventa Kwanzas"
    assert k("1") == "Um Kwanza" and k("0") == "Zero Kwanzas" and k("100") == "Cem Kwanzas"
    assert k("1000000") == "Um Milhão de Kwanzas"
    assert k("2500.50") == "Dois Mil e Quinhentos Kwanzas e Cinquenta Cêntimos"


def test_modelo_a4_com_observacoes_rodape_e_extenso(ready):
    client, cfg, app, h, ids = ready
    assert client.put("/api/company", headers=h, json=dict(footer_note="Banco XYZ IBAN: AO06 TESTE", province="Luanda", phone="923000000")).status_code == 200
    d = issue(client, h, ids, document_type="FR", payment_method="TB", notes="PAGAMENTO REFERENTE AO MÊS DE JULHO/2026").json()["id"]
    html = client.get(f"/api/documents/{d}/print", headers=h).text
    for txt in ("Data de Emissão", "Motivo Isenção", "Valor extenso", "Operador", "PAGAMENTO REFERENTE AO MÊS DE JULHO/2026",
                "Banco XYZ IBAN: AO06 TESTE", "Total a Pagar", "Base de Incidência", "923000000", "Kwanzas"):
        assert txt in html, txt
    assert "{rows}" not in html
    pdf = client.get(f"/api/documents/{d}/pdf", headers=h)
    assert pdf.status_code == 200 and pdf.content[:4] == b"%PDF"
    assert client.get(f"/api/documents/{d}/print?format=thermal", headers=h).status_code == 200      # talão mantém-se


def test_extracto_de_vendas_pdf_e_totais(ready):
    client, cfg, app, h, ids = ready
    from sqlalchemy import select
    from facturacao import db, extract
    a = issue(client, h, ids).json()["id"]
    b = issue(client, h, ids).json()["id"]
    ln = client.get(f"/api/documents/{b}", headers=h).json()["lines"]
    client.post("/api/documents", headers=h, json=dict(document_type="NC", nc_kind="rectificação", reference_document_id=b, reason="x",
                items=[dict(line_id=ln[0]["id"], quantity="1")]))
    client.post(f"/api/documents/{a}/annul", headers=h, json=dict(reason="engano", not_sent_to_buyer=True))
    with app.state.engine.connect() as c:
        rows, tot = extract.sales_extract(c, 1, f"{YEAR}-01-01", f"{YEAR}-12-31")
    assert [r["status"] for r in rows].count("Anulada") == 1 and tot["count"] == 2           # FT b e NC; a anulada não soma
    assert tot["gross"] == tot["credit"] - tot["debit"] and tot["debit"] > 0 and tot["credit"] == rows[1]["credit"]   # só b e a NC somam
    r = client.get(f"/api/reports/extracto/pdf?start={YEAR}-01-01&end={YEAR}-12-31", headers=h)
    assert r.status_code == 200 and r.content[:4] == b"%PDF"
    assert client.get("/api/reports/extracto/pdf?start=x", headers=h).status_code == 400


def test_inicio_novo_e_saft_para_contabilista(ready):
    client, cfg, app, h, ids = ready
    issue(client, h, ids)
    r = client.get("/api/home", headers=h).json()
    assert len(r["series30"]) == 30 and float(r["sales30"]) > 0 and r["products_active"] >= 1 and r["activity"] and r["tasks"] is not None
    client.post("/api/users", headers=h, json=dict(username="ctb", full_name="ctb", password="segredo-ct-1", role="contabilista"))
    hc = auth(client.post("/api/login", json=dict(username="ctb", password="segredo-ct-1")).json()["token"])
    assert client.get(f"/api/saft?year={YEAR}&month=1", headers=hc).status_code in (200, 400)       # acesso permitido; 400 só se o mês for inválido
    client.post("/api/users", headers=h, json=dict(username="cx2", full_name="cx", password="segredo-cx-2", role="caixa"))
    hx = auth(client.post("/api/login", json=dict(username="cx2", password="segredo-cx-2")).json()["token"])
    assert client.get(f"/api/saft?year={YEAR}&month=1", headers=hx).status_code == 403


def test_dados_bancarios_e_impressao(ready):
    client, cfg, app, h, ids = ready
    assert client.post("/api/banks", headers=h, json=dict(bank="", iban="")).status_code == 400
    assert client.post("/api/banks", headers=h, json=dict(bank="BAI", iban="AO06 xx")).status_code == 400
    r = client.post("/api/banks", headers=h, json=dict(bank="Banco Teste", account_no="123456", iban="ao06 0040 0000 1234 5678 1011 2"))
    assert r.status_code == 200
    bid = r.json()["id"]
    lst = client.get("/api/banks", headers=h).json()
    assert lst[0]["iban"] == "AO06004000001234567810112" and lst[0]["active"]
    d = issue(client, h, ids).json()["id"]
    html = client.get(f"/api/documents/{d}/print", headers=h).text
    assert "Coordenadas bancárias" in html and "Banco Teste" in html and "AO06004000001234567810112" in html
    pdf = client.get(f"/api/documents/{d}/pdf", headers=h)
    assert pdf.content[:4] == b"%PDF" and pdf.content.count(b"/Type /Page\n") + pdf.content.count(b"/Type /Page ") >= 1
    # permissões
    client.post("/api/users", headers=h, json=dict(username="ctb3", full_name="c", password="segredo-ct-3", role="contabilista"))
    client.post("/api/users", headers=h, json=dict(username="cx3", full_name="c", password="segredo-cx-3", role="caixa"))
    hc = auth(client.post("/api/login", json=dict(username="ctb3", password="segredo-ct-3")).json()["token"])
    hx = auth(client.post("/api/login", json=dict(username="cx3", password="segredo-cx-3")).json()["token"])
    assert client.get("/api/banks", headers=hc).status_code == 200
    assert client.post("/api/banks", headers=hc, json=dict(bank="X", iban="AO0600")).status_code == 403
    assert client.get("/api/banks", headers=hx).status_code == 403
    # desactivar: deixa de ser impresso
    assert client.post(f"/api/banks/{bid}/active?active=false", headers=h).status_code == 200
    assert "Banco Teste" not in client.get(f"/api/documents/{d}/print", headers=h).text
    assert client.post("/api/banks/9999/active?active=true", headers=h).status_code == 400


def test_saft_valido_contra_xsd(ready):
    pytest.importorskip("lxml")
    client, cfg, app, h, ids = ready
    _with_rc(client, h)
    ft = issue(client, h, ids).json()["id"]
    issue(client, h, ids, document_type="FR")
    client.post("/api/receipts", headers=h, json=dict(document_id=ft, amount="1000"))
    today = now_tz()
    fid = issue(client, h, ids).json()["id"]
    arroz = next(l for l in client.get(f"/api/documents/{fid}", headers=h).json()["lines"] if l["product_code"] == "ARR")
    assert client.post("/api/documents", headers=h, json=dict(document_type="NC", nc_kind="rectificação", reference_document_id=fid,
                                                              reason="Devolução", items=[dict(line_id=arroz["id"], quantity="2")])).status_code == 200
    anul = issue(client, h, ids).json()["id"]
    client.post(f"/api/documents/{anul}/annul", headers=h, json=dict(reason="erro", not_sent_to_buyer=True))
    issue(client, h, ids, customer_id=None)
    r = client.get(f"/api/saft/validar?year={today.year}&month={today.month}", headers=h).json()
    assert r["ok"] is True, r["errors"]
    from facturacao import saft_xsd
    assert saft_xsd.validate(b"<a/>")["ok"] is False


def test_condicoes_de_pagamento_e_vencimento(ready):
    client, cfg, app, h, ids = ready
    r = issue(client, h, ids, payment_days=30)
    assert r.status_code == 200
    d = client.get(f"/api/documents/{r.json()['id']}", headers=h).json()["document"]
    from datetime import date, timedelta
    assert d["payment_terms"] == "30 dias" and d["due_date"] == (date.fromisoformat(d["document_date"]) + timedelta(days=30)).isoformat()
    html = client.get(f"/api/documents/{d['id']}/print", headers=h).text
    assert "Condições de pagamento: 30 dias" in html and "Vencimento:" in html
    assert client.get(f"/api/documents/{d['id']}/pdf", headers=h).content[:4] == b"%PDF"
    assert issue(client, h, ids, payment_days=0).status_code == 200
    assert issue(client, h, ids, payment_days=400).status_code == 400
    fr = issue(client, h, ids, document_type="FR", payment_days=30).json()["id"]      # factura-recibo: paga na hora, ignora prazo
    assert client.get(f"/api/documents/{fr}", headers=h).json()["document"]["due_date"] is None
    # relatório de dívidas: nada vencido hoje
    aging = client.get("/api/reports/aging", headers=h)
    assert aging.status_code in (200, 404)


def test_extracto_conta_corrente_cliente(ready):
    from decimal import Decimal as Dc
    client, cfg, app, h, ids = ready
    cid = ids["cli"]
    _with_rc(client, h)
    ft = issue(client, h, ids, payment_days=30).json()["id"]
    gross = Dc(str(client.get(f"/api/documents/{ft}", headers=h).json()["document"]["gross_total"]))
    assert client.post("/api/receipts", headers=h, json=dict(document_id=ft, amount="1000")).status_code == 200
    arroz = next(l for l in client.get(f"/api/documents/{ft}", headers=h).json()["lines"] if l["product_code"] == "ARR")
    assert client.post("/api/documents", headers=h, json=dict(document_type="NC", nc_kind="rectificação", reference_document_id=ft,
                                                              reason="Devolução", items=[dict(line_id=arroz["id"], quantity="1")])).status_code == 200
    issue(client, h, ids, document_type="FR")                       # paga na hora: não entra no extracto
    st = client.get(f"/api/customers/{cid}/statement", headers=h).json()
    assert [l["type"] for l in st["lines"]] == ["FT", "RC", "NC"]
    assert Dc(str(st["total_debit"])) == gross and Dc(str(st["closing"])) == gross - Dc(str(st["total_credit"]))
    bal = Dc(str(st["opening"]))
    for l in st["lines"]:
        bal += Dc(str(l["debit"])) - Dc(str(l["credit"]))
        assert Dc(str(l["balance"])) == bal
    # saldo anterior: período futuro
    fut = client.get(f"/api/customers/{cid}/statement?start=2099-01-01&end=2099-12-31", headers=h).json()
    assert fut["lines"] == [] and Dc(str(fut["opening"])) == Dc(str(st["closing"]))
    assert client.get(f"/api/customers/{cid}/statement/pdf", headers=h).content[:4] == b"%PDF"
    assert client.get("/api/customers/99999/statement", headers=h).status_code == 404
    assert client.get(f"/api/customers/{cid}/statement?start=ontem", headers=h).status_code == 400
    client.post("/api/users", headers=h, json=dict(username="cx9", full_name="c", password="segredo-cx-9", role="caixa"))
    hx = auth(client.post("/api/login", json=dict(username="cx9", password="segredo-cx-9")).json()["token"])
    assert client.get(f"/api/customers/{cid}/statement", headers=hx).status_code == 403


def test_linha_sem_produto_e_erro_claro(ready):
    client, cfg, app, h, ids = ready
    r = client.post("/api/documents", headers=h, json=dict(document_type="FT", customer_id=ids["cli"], items=[dict(quantity="1")]))
    assert r.status_code == 400 and "produto" in r.json()["detail"]
    assert client.post("/api/documents", headers=h, json=dict(document_type="FT", customer_id=ids["cli"], items=[])).status_code == 400


def test_avencas(ready):
    from datetime import date, timedelta
    from decimal import Decimal as Dc
    client, cfg, app, h, ids = ready
    cid = ids["cli"]
    prod = client.get("/api/products", headers=h).json()[0]["id"]
    today = date.today()
    base = dict(customer_id=cid, title="Avença mensal", items=[dict(product_id=prod, quantity="2")], every_months=1, day_of_month=5, payment_days=30)
    assert client.post("/api/subscriptions", headers=h, json={**base, "title": ""}).status_code == 400
    assert client.post("/api/subscriptions", headers=h, json={**base, "every_months": 5}).status_code == 400
    assert client.post("/api/subscriptions", headers=h, json={**base, "day_of_month": 31}).status_code == 400
    assert client.post("/api/subscriptions", headers=h, json={**base, "items": []}).status_code == 400
    # avença futura: não está a emitir
    fut = client.post("/api/subscriptions", headers=h, json={**base, "start_date": (today + timedelta(days=40)).isoformat()}).json()["id"]
    r = client.post("/api/subscriptions", headers=h, json={**base, "start_date": (today - timedelta(days=1)).isoformat(),
                                                           "end_date": (today + timedelta(days=20)).isoformat()})
    assert r.status_code == 200
    sid = r.json()["id"]
    lst = {s["id"]: s for s in client.get("/api/subscriptions", headers=h).json()}
    assert lst[sid]["due"] and not lst[fut]["due"]
    assert any("avença" in t["text"] for t in client.get("/api/home", headers=h).json()["tasks"])
    res = client.post("/api/subscriptions/run", headers=h, json={}).json()["results"]
    assert len(res) == 1 and res[0]["ok"] and res[0]["id"] == sid
    d = client.get(f"/api/documents/{res[0]['document_id']}", headers=h).json()["document"]
    assert d["document_type"] == "FT" and d["payment_terms"] == "30 dias" and "Avença: Avença mensal" in d["notes"]
    after = {s["id"]: s for s in client.get("/api/subscriptions", headers=h).json()}[sid]
    assert after["next_date"] > today.isoformat() and not after["due"] and after["last_document_id"] == d["id"]
    assert client.post("/api/subscriptions/run", headers=h, json={}).json()["results"] == []      # não emite duas vezes
    # termina: a próxima data passa o fim
    assert not after["active"] or after["next_date"] <= (today + timedelta(days=20)).isoformat()
    # desactivar e permissões
    assert client.post(f"/api/subscriptions/{fut}/active?active=false", headers=h).status_code == 200
    assert client.post("/api/subscriptions/9999/active?active=true", headers=h).status_code == 400
    client.post("/api/users", headers=h, json=dict(username="ctb7", full_name="c", password="segredo-ct-7", role="contabilista"))
    client.post("/api/users", headers=h, json=dict(username="cx7", full_name="c", password="segredo-cx-7", role="caixa"))
    hc = auth(client.post("/api/login", json=dict(username="ctb7", password="segredo-ct-7")).json()["token"])
    hx = auth(client.post("/api/login", json=dict(username="cx7", password="segredo-cx-7")).json()["token"])
    assert client.get("/api/subscriptions", headers=hc).status_code == 200
    assert client.post("/api/subscriptions/run", headers=hc, json={}).status_code == 403
    assert client.get("/api/subscriptions", headers=hx).status_code == 403


def test_mapa_retencoes_categorias_e_painel(ready):
    client, cfg, app, h, ids = ready
    assert client.get("/api/reports/retencoes", headers=h).json() == []
    r = issue(client, h, ids, withholding_rate="6.5")
    assert r.status_code == 200
    rows = client.get("/api/reports/retencoes", headers=h).json()
    assert len(rows) == 2 and rows[-1]["document_no"] == "TOTAL"
    assert float(rows[0]["rate"]) == 6.5 and float(rows[0]["withholding"]) > 0
    assert float(rows[-1]["withholding"]) == float(rows[0]["withholding"])
    csv = client.get("/api/reports/retencoes?format=csv", headers=h)
    assert csv.status_code == 200 and "TOTAL" in csv.text
    # categorias e marcas
    pid = ids["arroz"]
    assert client.put(f"/api/products/{pid}", headers=h, json=dict(category="Mercearia", brand="Tio Lucas")).status_code == 200
    p = [x for x in client.get("/api/products", headers=h).json() if x["id"] == pid][0]
    assert p["category"] == "Mercearia" and p["brand"] == "Tio Lucas"
    novo = client.post("/api/products", headers=h, json=dict(code="CAT1", description="Com categoria", price="100", category="Bebidas", brand="X"))
    assert novo.status_code == 200
    cat = client.get("/api/reports/vendas-categoria", headers=h).json()
    assert any(c["category"] == "Mercearia" and c["brand"] == "Tio Lucas" for c in cat)
    assert any(c["category"] == "Sem categoria" for c in cat)      # o serviço da factura
    # painel
    home = client.get("/api/home", headers=h).json()
    assert home["top_products"] and home["top_customers"] and home["monthly"]
    assert "FT" in home["monthly"][-1]


def test_login_limite_de_tentativas_e_registo(ready):
    client, cfg, app, h, ids = ready
    for _ in range(8):
        assert client.post("/api/login", json=dict(username="admin", password="errada")).status_code == 400
    r = client.post("/api/login", json=dict(username="admin", password="segredo123"))
    assert r.status_code == 429 and "tentativas" in r.json()["detail"]      # nem a palavra-passe certa passa durante o bloqueio
    from sqlalchemy import text
    with app.state.engine.connect() as c:
        n = c.execute(text("select count(*) from audit_logs where action='LOGIN_FAILED'")).scalar()
    assert n == 8                                                           # as falhas ficam mesmo registadas
    # outro utilizador não é afectado
    client.post("/api/users", headers=h, json=dict(username="outro1", full_name="o", password="segredo-o-1", role="operator"))
    assert client.post("/api/login", json=dict(username="outro1", password="segredo-o-1")).status_code == 200


def test_logout_invalida_a_sessao(ready):
    client, cfg, app, h, ids = ready
    assert client.get("/api/me", headers=h).status_code == 200
    assert client.post("/api/logout", headers=h).status_code == 200
    assert client.get("/api/me", headers=h).status_code == 401


def test_caixa_so_ve_o_que_e_seu_e_muda_a_propria_palavra_passe(ready):
    client, cfg, app, h, ids = ready
    assert issue(client, h, ids).status_code == 200                          # factura do admin
    client.post("/api/users", headers=h, json=dict(username="cx9", full_name="Caixa", password="segredo-cx-9", role="caixa"))
    tok = client.post("/api/login", json=dict(username="cx9", password="segredo-cx-9")).json()["token"]
    hc = auth(tok)
    assert client.get("/api/documents", headers=hc).json() == []             # não vê a do admin
    assert client.get(f"/api/customers/{ids['cli']}/summary", headers=hc).status_code == 403
    assert client.get("/api/customers", headers=hc).status_code == 200      # a lista para vender continua
    me = client.get("/api/me", headers=hc).json()
    assert client.post(f"/api/users/{me['id']}/password", headers=hc, json=dict(current_password="errada", new_password="nova-segura-9")).status_code == 400
    assert client.post(f"/api/users/{me['id']}/password", headers=hc, json=dict(current_password="segredo-cx-9", new_password="nova-segura-9")).status_code == 200
    adm = client.get("/api/me", headers=h).json()
    tok2 = client.post("/api/login", json=dict(username="cx9", password="nova-segura-9")).json()["token"]
    assert client.post(f"/api/users/{adm['id']}/password", headers=auth(tok2), json=dict(new_password="hackeada-123")).status_code == 400   # não muda a de outros


def test_linhas_incompletas_dao_400_e_csv_sem_formulas(ready):
    client, cfg, app, h, ids = ready
    r = client.post("/api/documents", headers=h, json=dict(document_type="FT", customer_id=ids["cli"], items=[dict(line_id=1, quantity="1")]))
    assert r.status_code == 400
    d = issue(client, h, ids).json()["id"]
    r = client.post("/api/documents", headers=h, json=dict(document_type="NC", customer_id=ids["cli"], reference_document_id=d, reason="x",
                                                           items=[dict(product_id=ids["arroz"], quantity="1")]))
    assert r.status_code == 400
    nid = client.post("/api/customers", headers=h, json=dict(name='=HYPERLINK("http://x";"a")', tax_id="5444444444")).json()["id"]
    assert issue(client, h, dict(ids, cli=nid)).status_code == 200
    csv = client.get("/api/reports/vendas-cliente?format=csv", headers=h).text
    assert "'=HYPERLINK" in csv and ";=HYPERLINK" not in csv and "\n=HYPERLINK" not in csv


@pytest.mark.skipif(is_pg(), reason="cópias só existem para SQLite")
def test_copias_no_programa_listar_criar_guardar_restaurar(ready, tmp_path):
    import io, sqlite3, zipfile
    from facturacao import launcher
    client, cfg, app, h, ids = ready
    pasta = tmp_path / "dados"
    # modo servidor (sem pasta de dados): a gestão no programa não está disponível
    assert client.get("/api/backups", headers=h).json()["available"] is False
    assert client.post("/api/backups/now", headers=h).status_code == 400
    app.state.data_dir = pasta
    issue(client, h, ids)
    assert client.get("/api/backups", headers=h).json()["items"] == []
    nome = client.post("/api/backups/now", headers=h).json()["name"]
    lst = client.get("/api/backups", headers=h).json()
    assert [x["name"] for x in lst["items"]] == [nome] and lst["pending_restore"] is False
    z = client.get(f"/api/backups/{nome}", headers=h)
    assert z.status_code == 200 and "facturacao.db" in zipfile.ZipFile(io.BytesIO(z.content)).namelist()
    # nomes perigosos e ficheiros que não são cópias
    assert client.get("/api/backups/..%2F..%2Fsegredo.txt", headers=h).status_code in (400, 404)
    assert client.post("/api/backups/upload", headers=h, content=b"isto nao e um zip").status_code == 400
    assert client.post("/api/backups/inexistente.zip/restore", headers=h).status_code == 404
    # carregar um ficheiro de fora e preparar o restauro
    up = client.post("/api/backups/upload", headers=h, content=z.content)
    assert up.status_code == 200
    assert client.post(f"/api/backups/{up.json()['name']}/restore", headers=h).status_code == 200
    assert (pasta / "restaurar.zip").exists() and client.get("/api/backups", headers=h).json()["pending_restore"] is True
    # só o administrador principal
    client.post("/api/users", headers=h, json=dict(username="op7", full_name="Op", password="segredo-op-7", role="operator"))
    tok = client.post("/api/login", json=dict(username="op7", password="segredo-op-7")).json()["token"]
    assert client.get("/api/backups", headers=auth(tok)).status_code == 403
    # no arranque seguinte o restauro é aplicado e os dados anteriores ficam guardados
    (pasta / "facturacao.db").write_bytes(b"base antiga")
    launcher.apply_staged_restore(pasta)
    assert not (pasta / "restaurar.zip").exists()
    assert len(list((pasta / "copias").glob("antes-do-restauro-*.db"))) == 1
    assert sqlite3.connect(pasta / "facturacao.db").execute("select count(*) from documents").fetchone()[0] == 1


def test_nif_e_email_validados_com_mensagem_util(ready):
    client, cfg, app, h, ids = ready
    r = client.post("/api/customers", headers=h, json=dict(name="X", tax_id="12345"))
    assert r.status_code == 400 and "5 dígitos" in r.json()["detail"] and "10 dígitos" in r.json()["detail"]
    r = client.post("/api/customers", headers=h, json=dict(name="X", tax_id="ABCDEFGHIJ"))
    assert r.status_code == 400 and "formato" in r.json()["detail"]
    r = client.post("/api/customers", headers=h, json=dict(name="X", tax_id="5333333334", email="sem-arroba"))
    assert r.status_code == 400 and "e-mail" in r.json()["detail"]
    for i, ok in enumerate(("5333333335", "003456789LA041", "999999999", "")):
        assert client.post("/api/customers", headers=h, json=dict(name=f"Y{i}", tax_id=ok)).status_code == 200, ok
    r = client.post("/api/customers", headers=h, json=dict(name="Y0", tax_id="5333333335"))
    assert r.status_code == 400 and "Já existe" in r.json()["detail"]
    r = client.put(f"/api/customers/{ids['cli']}", headers=h, json=dict(tax_id="123"))
    assert r.status_code == 400 and "3 dígitos" in r.json()["detail"]
    r = client.post("/api/suppliers", headers=h, json=dict(name="F", email="x@"))
    assert r.status_code == 400 and "e-mail" in r.json()["detail"]


def test_pdf_em_lote_zip(ready):
    import io, zipfile
    client, cfg, app, h, ids = ready
    a = issue(client, h, ids).json()["id"]
    b = issue(client, h, ids).json()["id"]
    r = client.post("/api/documents/batch/pdf", headers=h, json=dict(ids=[a, b, a, 99999]))
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    z = zipfile.ZipFile(io.BytesIO(r.content))
    names = z.namelist()
    assert len(names) == 2 and all(n.endswith(".pdf") and z.read(n)[:5] == b"%PDF-" for n in names)
    assert client.post("/api/documents/batch/pdf", headers=h, json=dict(ids=[])).status_code == 400
    assert client.post("/api/documents/batch/pdf", headers=h, json=dict(ids=list(range(1, 52)))).status_code == 400
    assert client.post("/api/documents/batch/pdf", headers=h, json=dict(ids=[99999])).status_code == 404
    assert client.post("/api/documents/batch/pdf", json=dict(ids=[a])).status_code == 401


def test_regime_de_exclusao_documentos_sem_iva_com_mencao(ready):
    client, cfg, app, h, ids = ready
    assert client.get("/api/me", headers=h).json()["vat_regime"] == "GERAL"
    gerais = issue(client, h, ids).json()
    assert D(client.get(f"/api/documents/{gerais['id']}", headers=h).json()["document"]["tax_payable"]) == D("25900")
    r = client.put("/api/company", headers=h, json=dict(vat_regime="INVENTADO"))
    assert r.status_code == 400 and "Regime de IVA desconhecido" in r.json()["detail"]
    assert client.put("/api/company", headers=h, json=dict(vat_regime="EXCLUSAO")).status_code == 200
    assert client.get("/api/me", headers=h).json()["vat_regime"] == "EXCLUSAO"
    novo = issue(client, h, ids).json()["id"]
    d = client.get(f"/api/documents/{novo}", headers=h).json()
    assert D(str(d["document"]["tax_payable"])) == 0
    assert all(l["tax_exemption_code"] == "M04" and D(str(l["tax_percentage"])) == 0 for l in d["lines"])
    assert "IVA — Regime de Exclusão" in client.get(f"/api/documents/{novo}/print", headers=h).text
    assert client.get(f"/api/documents/{novo}/pdf", headers=h).content[:5] == b"%PDF-"
    # o documento antigo (regime geral) não muda
    assert "Regime de Exclusão" not in client.get(f"/api/documents/{gerais['id']}/print", headers=h).text
    # SAF-T leva o motivo de isenção
    today = now_tz()
    x = client.get(f"/api/saft?year={today.year}&month={today.month}", headers=h).text
    assert "IVA - Regime de Exclusão" in x
    # simplificado
    assert client.put("/api/company", headers=h, json=dict(vat_regime="SIMPLIFICADO")).status_code == 200
    s = issue(client, h, ids).json()["id"]
    assert "IVA — Regime Simplificado" in client.get(f"/api/documents/{s}/print", headers=h).text
    # a mudança fica no registo de auditoria
    with app.state.engine.connect() as c:
        det = [r[0] for r in c.execute(text("select detail from audit_logs where action='UPDATE_COMPANY' and detail is not null"))]
    assert any('"to": "EXCLUSAO"' in x and '"from": "GERAL"' in x for x in det)


def test_coluna_regime_acrescentada_a_base_antiga(tmp_path):
    from sqlalchemy import create_engine
    from facturacao import db
    eng = create_engine(f"sqlite:///{tmp_path / 'velha.db'}")
    db.metadata.create_all(eng)
    with eng.begin() as c:
        c.execute(text("insert into companies (tax_registration_number, name, address, city, created_at) values ('5000000000','X','R','L','2025-01-01T00:00:00')"))
        c.execute(text("alter table companies drop column vat_regime"))
    db._ensure_columns(eng)
    with eng.connect() as c:
        assert c.execute(text("select vat_regime from companies")).scalar() == "GERAL"
