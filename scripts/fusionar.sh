#!/usr/bin/env bash
# Junta todos los shards (cifrados o no) en una lista única y muestra el estado.
# No guarda nada en el repo: es solo para que veas el panorama en los logs.
set -uo pipefail

MAESTRO="${MAESTRO:-PHI_ldufqsx}"
PASS="${ESTADO_PASS:-}"
PERMITIR_PLANO="${PERMITIR_PLANO:-0}"

rm -rf .trabajo/planos
mkdir -p .trabajo/planos

shopt -s nullglob
encontrados=0

for enc in estado/shard_*.json.enc; do
  if [ -z "$PASS" ]; then
    echo "ERROR: hay archivos cifrados y falta ESTADO_PASS." >&2
    exit 2
  fi
  base="$(basename "$enc" .enc)"
  if ! openssl enc -d -a -aes-256-cbc -pbkdf2 -iter 200000 \
        -in "$enc" -out ".trabajo/planos/$base" -pass env:ESTADO_PASS; then
    echo "ERROR: no pude descifrar $enc" >&2
    exit 2
  fi
  encontrados=$((encontrados + 1))
done

for plano in estado/shard_*.json; do
  if [ -z "$PASS" ] && [ "$PERMITIR_PLANO" != "1" ]; then
    echo "AVISO: ignorando $plano (sin cifrar)." >&2
    continue
  fi
  cp "$plano" ".trabajo/planos/$(basename "$plano")"
  encontrados=$((encontrados + 1))
done

if [ "$encontrados" -eq 0 ]; then
  echo "Todavía no hay archivos de estado en estado/shard_* (los crea el primer worker)."
  exit 0
fi

python elbruto_alumnos.py --maestro "$MAESTRO" --archivo .trabajo/union.json \
  fusionar --patron '.trabajo/planos/shard_*.json'
# --solo-maestro: con miles de alumnos, listar uno por uno tardaría media hora.
python elbruto_alumnos.py --maestro "$MAESTRO" --archivo .trabajo/union.json estado --solo-maestro
