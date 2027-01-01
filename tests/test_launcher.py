import json
import threading
import zipfile
from datetime import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from sqlalchemy import text

from facturacao import db, launcher
from facturacao.app import create_app
from pathlib import Path

from facturacao.service import Config


def test_pasta_de_dados_por_sistema(tmp_path):
    assert launcher.data_dir({"FACT_DATA_DIR": str(tmp_path)}, "linux") == tmp_path
    assert str(launcher.data_dir({"LOCALAPPDATA": r"C:\U\L"}, "win32")).endswith("Facturacao")
    assert "Application Support" in str(launcher.data_dir({}, "darwin"))
    assert launcher.data_dir({"XDG_DATA_HOME": "/x"}, "linux") == Path("/x") / "facturacao"     # Path: no Windows a barra é outra


def test_segredo_criado_uma_vez(tmp_path):
    a = launcher.load_secret(tmp_path / "d")
    assert len(a) >= 32 and launcher.load_secret(tmp_path / "d") == a


def _instalacao(tmp_path):
    folder = tmp_path / "dados"
    secret = launcher.load_secret(folder)
    cfg = Config(keys_dir=folder / "keys", key_passphrase=secret)
    app = create_app(f"sqlite:///{(folder / 'facturacao.db').as_posix()}", cfg)
    return folder, app


def test_copia_diaria_restauro_e_limpeza(tmp_path):
    folder, app = _instalacao(tmp_path)
    from fastapi.testclient import TestClient
    c = TestClient(app)
    assert c.post("/api/setup", json=dict(nif="5000000000", name="Empresa", address="R", city="L",
                                            admin_username="a", admin_password="segredo123")).status_code == 200
    usb = tmp_path / "usb"
    f1 = launcher.run_backup(app.state.engine, folder, usb, now=datetime(2026, 12, 1, 10, 0))
    assert f1.exists() and (usb / f1.name).exists()
    assert launcher.run_backup(app.state.engine, folder, usb, now=datetime(2026, 12, 1, 18, 0)) is None   # já feita hoje
    with zipfile.ZipFile(f1) as z:
        names = z.namelist()
    assert "facturacao.db" in names and launcher.SECRET_NAME in names and any(n.startswith("keys/") for n in names)
    for dia in range(2, 6):
        launcher.run_backup(app.state.engine, folder, None, now=datetime(2026, 12, dia, 9, 0), keep=3)
    assert len(list((folder / "copias").glob("*.zip"))) == 3
    # restauro numa pasta nova: a empresa e o segredo voltam, e as chaves cifradas abrem
    novo = tmp_path / "outro"
    launcher.restore(usb / f1.name, novo)
    assert (novo / launcher.SECRET_NAME).read_text() == (folder / launcher.SECRET_NAME).read_text()
    cfg = Config(keys_dir=novo / "keys", key_passphrase=launcher.load_secret(novo))
    app2 = create_app(f"sqlite:///{(novo / 'facturacao.db').as_posix()}", cfg)
    assert TestClient(app2).get("/api/status").json()["installed"] is True
    with pytest.raises(Exception):
        launcher.restore(usb / f1.name, novo)            # não substitui dados existentes


def test_porta_livre_e_instancia_existente():
    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200); self.end_headers(); self.wfile.write(json.dumps({"installed": True}).encode())
        def log_message(self, *a): pass
    srv = HTTPServer(("127.0.0.1", 0), H)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        assert launcher.already_running(port) is True
        assert launcher.free_port(port) == port + 1
    finally:
        srv.shutdown()
    assert launcher.already_running(port) is False


def _get(url, tok=None, body=None):
    import urllib.request
    req = urllib.request.Request(url, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json", **({"Authorization": "Bearer " + tok} if tok else {})})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, r.read(), r.headers
    except urllib.error.HTTPError as e:
        raise AssertionError(f"{url} -> {e.code}: {e.read().decode()[:300]}")


def test_arranque_completo_pelo_lancador_com_pasta_com_espacos_e_acentos(tmp_path):
    """O caminho que o programa instalado faz: main() -> servidor real -> instalar, facturar, PDF, SAF-T, XSD, cópia, parar."""
    import time
    from datetime import date
    pasta = tmp_path / "João da Silva ç" / "Dados VGT"
    porta = launcher.free_port(18700)
    res = {}
    t = threading.Thread(target=lambda: res.setdefault("rc", launcher.main(["--sem-browser", "--dados", str(pasta), "--porta", str(porta)])), daemon=True)
    t.start()
    B = f"http://127.0.0.1:{porta}"
    for _ in range(100):
        if launcher.already_running(porta):
            break
        time.sleep(0.1)
    assert launcher.already_running(porta)
    assert _get(B + "/")[1].lstrip().lower().startswith(b"<!doctype html")
    assert _get(B + "/assets/emblema.png")[0] == 200
    assert _get(B + "/api/setup", body=dict(nif="5417001234", name="Empresa Ç, Lda", address="Rua 1", city="Luanda",
                                            admin_username="admin", admin_password="segredo123"))[0] == 200
    tok = json.loads(_get(B + "/api/login", body=dict(username="admin", password="segredo123"))[1])["token"]
    y = date.today().year
    _get(B + "/api/series", tok, dict(document_type="FT", series_code=f"A{y}", series_year=y))
    cid = json.loads(_get(B + "/api/customers", tok, dict(name="Cliente", tax_id="5333333333"))[1])["id"]
    pid = json.loads(_get(B + "/api/products", tok, dict(code="A", description="Arroz", price="1000"))[1])["id"]
    doc = json.loads(_get(B + "/api/documents", tok, dict(document_type="FT", customer_id=cid, items=[dict(product_id=pid, quantity="3")]))[1])
    # regressão: a gravação tem de estar concluída ANTES da resposta (o próximo pedido tem de ver o que o anterior criou)
    for i in range(30):
        n = json.loads(_get(B + "/api/customers", tok, dict(name=f"Cli {i}", tax_id="5333333333"))[1])["id"]
        assert any(c["id"] == n for c in json.loads(_get(B + "/api/customers", tok)[1]))
    st, pdf, hd = _get(B + f"/api/documents/{doc['id']}/pdf", tok)
    assert st == 200 and pdf[:4] == b"%PDF"
    m = date.today()
    st, xml, _ = _get(B + f"/api/saft?year={m.year}&month={m.month}", tok)
    assert st == 200 and b"<AuditFile" in xml
    val = json.loads(_get(B + f"/api/saft/validar?year={m.year}&month={m.month}", tok)[1])
    assert val.get("valid") is True or val.get("valido") is True or not val.get("errors", val.get("erros", []))
    assert (pasta / "facturacao.db").exists() and (pasta / "keys").exists() and (pasta / "segredo.txt").exists()
    for _ in range(50):                                      # a cópia diária corre em segundo plano
        if any((pasta / "copias").glob("*.zip")):
            break
        time.sleep(0.1)
    assert any((pasta / "copias").glob("*.zip"))


def test_api_da_janela_grava_com_o_nome_certo_e_so_abre_o_que_gravou(tmp_path, monkeypatch):
    import base64
    import sys
    import types
    fake = types.ModuleType("webview")
    fake.SAVE_DIALOG = 30
    monkeypatch.setitem(sys.modules, "webview", fake)
    pedidos = []

    class Janela:
        def create_file_dialog(self, kind, save_filename=""):
            pedidos.append(save_filename)
            return str(tmp_path / save_filename) if save_filename != "cancela.pdf" else None

    api = launcher._Api()
    api._window = Janela()
    r = api.save("FT A2026/000001: teste?.pdf", base64.b64encode(b"%PDF-1.4 x").decode())
    assert pedidos == ["FT_A2026_000001_teste_.pdf"]                   # sem caracteres proibidos no Windows
    assert (tmp_path / "FT_A2026_000001_teste_.pdf").read_bytes().startswith(b"%PDF") and r["path"].endswith(".pdf")
    assert api.save("cancela.pdf", "")["cancelled"] is True
    assert api.open_path(str(tmp_path / "outro.txt")) is False          # só se abre o que o programa gravou
    (tmp_path / "estranho.exe").write_bytes(b"x")
    assert api.open_path(str(tmp_path / "estranho.exe")) is False


def test_recuperar_palavra_passe_por_ficheiro(tmp_path):
    from fastapi.testclient import TestClient
    folder, app = _instalacao(tmp_path)
    c = TestClient(app)
    c.post("/api/setup", json=dict(nif="5417001234", name="Exemplo Lda", address="Rua 1", city="Luanda",
                                   admin_username="admin", admin_password="segredo123"))
    for _ in range(8):                                        # bloqueia o utilizador
        c.post("/api/login", json=dict(username="admin", password="errada"))
    assert c.post("/api/login", json=dict(username="admin", password="segredo123")).status_code == 429
    f = folder / launcher.RESET_FILE
    f.write_text("admin\nnova-palavra-1\n", encoding="utf-8")
    assert "redefinida" in launcher.apply_password_reset(folder, app.state.engine)
    assert not f.exists()                                      # o ficheiro com a palavra-passe é apagado
    assert c.post("/api/login", json=dict(username="admin", password="segredo123")).status_code == 400
    assert c.post("/api/login", json=dict(username="admin", password="nova-palavra-1")).status_code == 200
    # ficheiro inválido: não rebenta e apaga-se na mesma
    f.write_text("admin\ncurta\n", encoding="utf-8")
    assert "AVISO" in launcher.apply_password_reset(folder, app.state.engine) and not f.exists()
    f.write_text("ninguem\numa-palavra-longa\n", encoding="utf-8")
    assert "não existe" in launcher.apply_password_reset(folder, app.state.engine)
