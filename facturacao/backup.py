"""Cópias de segurança (SQLite) e restauro.

A cópia leva a base de dados inteira (todas as empresas da instalação) e as chaves do produtor.
Guarde-a fora do computador/servidor. Sem a FACT_KEY_PASSPHRASE as chaves cifradas não abrem,
por isso guarde a palavra-passe SEPARADA da cópia. PostgreSQL: usar pg_dump.

Uso na linha de comandos:
    python -m facturacao.backup make  <pasta_destino>
    python -m facturacao.backup restore <ficheiro.zip> <ficheiro_db> <pasta_chaves>
"""
import io
import os
import sqlite3
import sys
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path

LEIA_ME = """Cópia de segurança do programa de facturação.
- facturacao.db: base de dados SQLite (todas as empresas).
- keys/: chaves do produtor do software (cifradas se FACT_KEY_PASSPHRASE estava definida).
Guarde este ficheiro em local seguro e a palavra-passe das chaves SEPARADAMENTE.
Restaurar: python -m facturacao.backup restore <este.zip> <ficheiro_db> <pasta_chaves>
"""


class BackupError(Exception):
    pass


def make_backup(engine, keys_dir, extra=None) -> bytes:
    """extra: ficheiros adicionais {nome_no_zip: bytes} (o lançador local junta aqui o segredo das chaves)."""
    if engine.dialect.name != "sqlite":
        raise BackupError("Cópia automática só para SQLite. Em PostgreSQL use pg_dump.")
    with tempfile.TemporaryDirectory() as tmp:
        dest = Path(tmp) / "facturacao.db"
        raw = engine.raw_connection()
        try:
            target = sqlite3.connect(dest)
            raw.driver_connection.backup(target)         # cópia consistente, mesmo com o programa a trabalhar
            target.close()
        finally:
            raw.close()
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            z.write(dest, "facturacao.db")
            z.writestr("LEIA-ME.txt", LEIA_ME)
            for name, content in (extra or {}).items():
                z.writestr(name, content)
            kd = Path(keys_dir)
            if kd.exists():
                for f in sorted(kd.glob("*.pem")):
                    z.write(f, f"keys/{f.name}")
        return buf.getvalue()


def restore_backup(zip_path, db_path, keys_dir, force=False):
    db_path, keys_dir = Path(db_path), Path(keys_dir)
    if (db_path.exists() or any(keys_dir.glob("*.pem"))) and not force:
        raise BackupError("Já existem dados neste destino. Use force=True só se quiser substituí-los.")
    with zipfile.ZipFile(zip_path) as z:
        names = z.namelist()
        if "facturacao.db" not in names:
            raise BackupError("O ficheiro não é uma cópia válida (falta facturacao.db).")
        db_path.parent.mkdir(parents=True, exist_ok=True)
        db_path.write_bytes(z.read("facturacao.db"))
        keys_dir.mkdir(parents=True, exist_ok=True)
        for n in names:
            if n.startswith("keys/") and n.endswith(".pem") and "/" not in n[5:] and ".." not in n:
                p = keys_dir / n[5:]
                p.write_bytes(z.read(n))
                os.chmod(p, 0o600)
    c = sqlite3.connect(db_path)           # verificação de integridade
    ok = c.execute("PRAGMA integrity_check").fetchone()[0]
    c.close()
    if ok != "ok":
        raise BackupError("A base de dados restaurada está danificada.")


if __name__ == "__main__":
    a = sys.argv[1:]
    from . import db
    if len(a) == 2 and a[0] == "make":
        url = os.environ.get("DATABASE_URL", "sqlite:///facturacao.db")
        data = make_backup(db.make_engine(url), os.environ.get("FACT_KEYS_DIR", "keys"))
        out = Path(a[1]); out.mkdir(parents=True, exist_ok=True)
        f = out / f"copia-facturacao-{datetime.now():%Y%m%d-%H%M%S}.zip"
        f.write_bytes(data); print("Cópia criada:", f)
    elif len(a) == 4 and a[0] == "restore":
        restore_backup(a[1], a[2], a[3]); print("Restaurado.")
    else:
        print(__doc__)
