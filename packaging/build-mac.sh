#!/bin/sh
# Gera dist/VGT.app no Mac em que corre (Intel ou Apple Silicon, conforme o Mac).
set -e
cd "$(dirname "$0")/.."
python3 -m venv .venv-build
. .venv-build/bin/activate
python -m pip install -r requirements.txt pyinstaller
python -m pip install -r requirements-app.txt || echo "sem pywebview: abre no browser"
pyinstaller --noconfirm --clean --distpath dist --workpath build-tmp packaging/facturacao.spec
echo "Pronto: dist/VGT.app"
