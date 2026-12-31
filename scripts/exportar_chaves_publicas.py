"""Exporta as chaves PÚBLICAS do produtor (as que a AGT pede no registo do software; formato PEM guardado em .txt).
Uso:  python scripts/exportar_chaves_publicas.py <pasta_das_chaves> [pasta_de_saida]
Nunca exporta chaves privadas."""
import shutil
import sys
from pathlib import Path

keys = Path(sys.argv[1])
out = Path(sys.argv[2] if len(sys.argv) > 2 else "chaves-publicas")
out.mkdir(parents=True, exist_ok=True)
found = False
for name in ("producer_classic", "producer_jws"):
    pub = keys / f"{name}.pub.pem"
    if pub.exists():
        text = pub.read_text(encoding="utf-8")
        assert "PRIVATE" not in text, "isto não é uma chave pública!"
        (out / f"{name}_publica.txt").write_text(text, encoding="utf-8")
        found = True
        print("Exportada:", out / f"{name}_publica.txt")
if not found:
    sys.exit("Não encontrei ficheiros .pub.pem em " + str(keys))
