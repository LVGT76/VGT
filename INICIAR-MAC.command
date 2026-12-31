#!/bin/sh
# Duplo clique no Mac (a primeira vez: botao direito > Abrir). Precisa de Python 3.13 (python.org).
cd "$(dirname "$0")"
if [ ! -f .venv/instalado3.txt ]; then
  rm -rf .venv; python3 -m venv .venv || { echo "Instale o Python 3 em python.org"; exit 1; }
  .venv/bin/python -m pip install --upgrade pip
  .venv/bin/python -m pip install -r requirements.txt || { echo "Erro a instalar"; exit 1; }
  .venv/bin/python -m pip install -r requirements-app.txt || echo "Sem janela propria: abre no browser."
  echo ok > .venv/instalado3.txt
fi
echo "Dados em ~/Library/Application Support/Facturacao"
exec .venv/bin/python -m facturacao.launcher
