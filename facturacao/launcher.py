"""Lançador para instalação local (um servidor por cliente, funciona sem internet).

Arranca o servidor, abre o browser, guarda tudo numa pasta do utilizador e faz uma cópia de segurança por dia.
Uso (ou o executável gerado pelo PyInstaller):
    facturacao                      arranca em http://localhost:8000
    facturacao --lan                também acessível pelos outros computadores da rede local
    facturacao --copias D:\\Copias  segunda cópia diária noutra pasta ou disco externo
    facturacao --restaurar copia.zip

LIMITE CONHECIDO: o segredo que cifra as chaves fica na pasta de dados (e dentro das cópias, para ser possível
restaurar). Protege contra copiar só a pasta de chaves, não contra quem tenha acesso ao computador inteiro.
"""
import argparse
import json
import os
import secrets
import shutil
import socket
import sys
import threading
import time
import urllib.request
import webbrowser
import zipfile
from datetime import datetime
from pathlib import Path

PORT = 8000
KEEP_BACKUPS = 30
SECRET_NAME = "segredo.txt"


def data_dir(env=os.environ, platform=sys.platform) -> Path:
    if env.get("FACT_DATA_DIR"):
        return Path(env["FACT_DATA_DIR"])
    if platform.startswith("win"):
        return Path(env.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "Facturacao"
    if platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "Facturacao"
    return Path(env.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "facturacao"


def load_secret(folder: Path) -> str:
    """Segredo aleatório que cifra as chaves privadas; criado no primeiro arranque."""
    folder.mkdir(parents=True, exist_ok=True)
    f = folder / SECRET_NAME
    if not f.exists():
        f.write_text(secrets.token_urlsafe(32), encoding="utf-8")
        try:
            os.chmod(f, 0o600)
        except OSError:
            pass
    return f.read_text(encoding="utf-8").strip()


def run_backup(engine, folder: Path, extra_dir=None, now=None, keep=KEEP_BACKUPS, force=False):
    """Uma cópia por dia em <dados>/copias (e noutra pasta, se existir). Devolve o caminho ou None se já feita hoje."""
    from . import backup
    now = now or datetime.now()
    dest = folder / "copias"
    dest.mkdir(parents=True, exist_ok=True)
    stamp = now.strftime("%Y%m%d")
    if not force and any(dest.glob(f"facturacao-{stamp}-*.zip")):
        return None
    secret = folder / SECRET_NAME
    data = backup.make_backup(engine, folder / "keys", {SECRET_NAME: secret.read_bytes()} if secret.exists() else None)
    name = f"facturacao-{stamp}-{now.strftime('%H%M%S' if force else '%H%M')}.zip"
    (dest / name).write_bytes(data)
    for old in sorted(dest.glob("facturacao-*.zip"))[:-keep]:
        old.unlink()
    if extra_dir:
        try:
            Path(extra_dir).mkdir(parents=True, exist_ok=True)
            (Path(extra_dir) / name).write_bytes(data)
        except OSError as e:
            print(f"AVISO: não foi possível copiar para {extra_dir}: {e}")
    return dest / name


def restore(zip_path, folder: Path, force=False):
    from . import backup
    folder.mkdir(parents=True, exist_ok=True)
    backup.restore_backup(zip_path, folder / "facturacao.db", folder / "keys", force=force)
    with zipfile.ZipFile(zip_path) as z:
        if SECRET_NAME in z.namelist():
            (folder / SECRET_NAME).write_bytes(z.read(SECRET_NAME))


STAGED = "restaurar.zip"


def apply_staged_restore(folder: Path):
    """Se o utilizador pediu um restauro no programa, aplica-se aqui, antes de abrir a base de dados.
    Os dados actuais não se perdem: ficam em copias/antes-do-restauro-AAAAMMDD-HHMMSS.db."""
    staged = folder / STAGED
    if not staged.exists():
        return None
    try:
        if (folder / "facturacao.db").exists():
            (folder / "copias").mkdir(parents=True, exist_ok=True)
            shutil.copy2(folder / "facturacao.db", folder / "copias" / f"antes-do-restauro-{datetime.now():%Y%m%d-%H%M%S}.db")
        restore(staged, folder, force=True)
        msg = "Cópia reposta."
    except Exception as e:                                   # nunca impedir o arranque
        msg = f"AVISO: não foi possível repor a cópia: {e}"
    finally:
        staged.unlink(missing_ok=True)
    print(msg)
    return msg


RESET_FILE = "redefinir-palavra-passe.txt"


def apply_password_reset(folder: Path, engine):
    """Recuperação de acesso: quem tem acesso à pasta dos dados (e só esse) cria o ficheiro
    `redefinir-palavra-passe.txt` com duas linhas (utilizador e nova palavra-passe). É usado uma vez e apagado."""
    f = folder / RESET_FILE
    if not f.exists():
        return None
    from sqlalchemy import delete, select, update
    from . import db
    from .service import audit, hash_password
    try:
        lines = [ln.strip() for ln in f.read_text(encoding="utf-8-sig").splitlines() if ln.strip()]
        if len(lines) < 2:
            raise ValueError("o ficheiro deve ter duas linhas: o utilizador e a nova palavra-passe")
        user, new = lines[0], lines[1]
        if len(new) < 8:
            raise ValueError("a nova palavra-passe deve ter pelo menos 8 caracteres")
        with engine.begin() as conn:
            u = conn.execute(select(db.users.c.id, db.users.c.company_id).where(db.users.c.username == user)).first()
            if not u:
                raise ValueError(f"o utilizador «{user}» não existe")
            conn.execute(update(db.users).where(db.users.c.id == u[0]).values(password_hash=hash_password(new), active=True))
            conn.execute(delete(db.sessions).where(db.sessions.c.user_id == u[0]))
            audit(conn, u[1], u[0], "PASSWORD_RESET_FILE", "user", u[0])
        msg = f"Palavra-passe de «{user}» redefinida."
    except Exception as e:                                   # nunca impedir o arranque
        msg = f"AVISO: não foi possível redefinir a palavra-passe: {e}"
    finally:
        f.unlink(missing_ok=True)                            # nunca deixar a palavra-passe em texto
    print(msg)
    return msg


def free_port(start=PORT, host="127.0.0.1") -> int:
    for p in range(start, start + 50):
        with socket.socket() as s:
            if s.connect_ex((host, p)) != 0:
                return p
    raise RuntimeError("Não há portas livres entre %d e %d." % (start, start + 49))


def already_running(port=PORT) -> bool:
    """Já há um destes programas nesta porta? Então só se abre o browser."""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/status", timeout=1.5) as r:
            return "installed" in json.loads(r.read())
    except Exception:
        return False


def lan_addresses():
    out = set()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if not ip.startswith("127."):
                out.add(ip)
    except OSError:
        pass
    return sorted(out)


def _backup_loop(engine, folder, extra_dir):
    while True:
        try:
            made = run_backup(engine, folder, extra_dir)
            if made:
                print(f"Cópia de segurança feita: {made}")
        except Exception as e:                       # nunca deve parar o servidor
            print(f"AVISO: cópia de segurança falhou: {e}")
        time.sleep(3600)


def _ensure_streams(folder: Path):
    """Sem janela de consola (executável «windowed»), print() não tem para onde escrever: manda-se para um ficheiro."""
    if sys.stdout is None or sys.stderr is None:
        folder.mkdir(parents=True, exist_ok=True)
        log = open(folder / "programa.log", "a", encoding="utf-8", buffering=1)
        sys.stdout = sys.stdout or log
        sys.stderr = sys.stderr or log


class _Api:
    """Funções que a janela própria oferece à interface (gravar ficheiros com «Guardar como» e abri-los)."""

    def __init__(self):
        self._window = None
        self._saved = set()                      # só se abrem ficheiros gravados por este programa

    def save(self, name, b64):
        import base64
        import re
        import webview
        safe = re.sub(r'[\\/:*?"<>|\s]+', "_", str(name))[:120] or "ficheiro"
        kind = getattr(getattr(webview, "FileDialog", None), "SAVE", None) or webview.SAVE_DIALOG
        dest = self._window.create_file_dialog(kind, save_filename=safe)
        if not dest:
            return {"cancelled": True}
        path = Path(dest if isinstance(dest, str) else dest[0])
        path.write_bytes(base64.b64decode(b64))
        self._saved.add(str(path))
        return {"path": str(path)}

    def open_path(self, path):
        if str(path) not in self._saved or not Path(path).exists():
            return False
        if sys.platform.startswith("win"):
            os.startfile(path)                   # noqa: S606
        else:
            import subprocess
            subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(path)])   # noqa: S603
        return True


def _open_window(server, url, port) -> bool:
    """Abre o programa numa janela própria (Edge WebView2 no Windows, WebKit no Mac). Devolve False se não for possível
    (então usa-se o browser). Ao fechar a janela, o servidor pára."""
    try:
        import webview
    except Exception:
        return False
    t = threading.Thread(target=server.run, daemon=True)
    t.start()
    for _ in range(100):                                   # espera até 10 s pelo servidor
        if already_running(port):
            break
        time.sleep(0.1)
    try:
        try:                                               # sem isto, «Descarregar» (PDF, CSV, SAF-T) não faz nada na janela
            webview.settings["ALLOW_DOWNLOADS"] = True
        except Exception:
            pass
        api = _Api()
        api._window = webview.create_window("VGT · Facturação electrónica", url, width=1366, height=860, min_size=(1000, 650), js_api=api)
        # Windows: só o motor Edge (WebView2); o motor antigo (Internet Explorer) não mostraria a interface bem, e então abre-se o browser
        webview.start(gui="edgechromium" if sys.platform.startswith("win") else None)
    except Exception as e:
        print(f"AVISO: não foi possível abrir a janela ({e}); a usar o browser.")
        webbrowser.open(url)
        t.join()                                           # continua a servir até se fechar o programa
        return True
    server.should_exit = True
    t.join(timeout=5)
    return True


def main(argv=None):
    ap = argparse.ArgumentParser(prog="facturacao")
    ap.add_argument("--porta", type=int, default=PORT)
    ap.add_argument("--lan", action="store_true", help="aceitar ligações de outros computadores da rede local")
    ap.add_argument("--dados", help="pasta de dados (por omissão, a do utilizador)")
    ap.add_argument("--copias", default=os.environ.get("FACT_BACKUP_DIR"), help="segunda pasta para as cópias diárias")
    ap.add_argument("--sem-browser", action="store_true")
    ap.add_argument("--browser", action="store_true", help="abrir no browser em vez da janela própria do programa")
    ap.add_argument("--restaurar", metavar="ZIP", help="repõe uma cópia de segurança e sai")
    a = ap.parse_args(argv)

    folder = Path(a.dados) if a.dados else data_dir()
    if a.restaurar:
        restore(a.restaurar, folder)
        print(f"Cópia reposta em {folder}.")
        return 0
    _ensure_streams(folder)
    if already_running(a.porta):
        print("O programa já está aberto; vou abrir o browser.")
        webbrowser.open(f"http://localhost:{a.porta}")
        return 0

    from .app import create_app
    from .service import Config
    import uvicorn

    apply_staged_restore(folder)
    secret = load_secret(folder)
    cfg = Config(keys_dir=folder / "keys", key_passphrase=secret)
    app = create_app(f"sqlite:///{(folder / 'facturacao.db').as_posix()}", cfg)
    app.state.data_dir = folder          # permite ao programa gerir as cópias de segurança
    apply_password_reset(folder, app.state.engine)
    app.state.backup_extra_dir = a.copias
    port = free_port(a.porta)
    host = "0.0.0.0" if a.lan else "127.0.0.1"
    threading.Thread(target=_backup_loop, args=(app.state.engine, folder, a.copias), daemon=True).start()

    print("=" * 60)
    print(" Programa de facturação a funcionar. NÃO FECHE ESTA JANELA.")
    print(f" Neste computador:  http://localhost:{port}")
    if a.lan:
        for ip in lan_addresses():
            print(f" Outros computadores: http://{ip}:{port}")
        print(" (rede local sem HTTPS: use só numa rede de confiança; pode ser preciso permitir a porta na firewall)")
    print(f" Dados e cópias em: {folder}")
    print("=" * 60)
    config = uvicorn.Config(app, host=host, port=port, log_level="warning", log_config=None)
    server = uvicorn.Server(config)
    url = f"http://localhost:{port}"
    if a.sem_browser:
        server.run()
        return 0
    if not a.browser and _open_window(server, url, port):
        return 0
    threading.Timer(1.5, lambda: webbrowser.open(url)).start()
    server.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
