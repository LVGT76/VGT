#!/bin/sh
# Cópia diária da base de dados e das chaves. Pôr no cron do servidor, por exemplo:
#   0 2 * * *  /caminho/website/copia-diaria.sh /mnt/disco-externo/copias
# Guarde as cópias FORA do servidor e a FACT_KEY_PASSPHRASE separada delas.
set -e
cd "$(dirname "$0")"
DEST="${1:?indique a pasta de destino}"
mkdir -p "$DEST"
D=$(date +%Y%m%d-%H%M)
docker compose exec -T db pg_dump -U facturacao -Fc facturacao > "$DEST/db-$D.dump"
docker run --rm -v facturacao_keys:/k:ro alpine tar czf - -C /k . > "$DEST/chaves-$D.tar.gz"
find "$DEST" -name 'db-*.dump' -mtime +30 -delete
find "$DEST" -name 'chaves-*.tar.gz' -mtime +30 -delete
echo "Cópia feita em $DEST ($D)"
