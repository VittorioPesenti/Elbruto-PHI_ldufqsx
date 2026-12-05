#!/usr/bin/env bash
# Rebalancea el estado cifrado en N shards, sin perder llaves.
#
# Se ejecuta desde GitHub Actions (workflow "Rebalancear estado"), donde
# ESTADO_PASS está disponible como secreto. Hace:
#   1) descifra todos los shards actuales
#   2) los junta en una lista única
#   3) la reparte en N shards
#   4) vuelve a cifrar y hace commit
set -euo pipefail

MAESTRO="${MAESTRO:-PHI_ldufqsx}"
PASS="${ESTADO_PASS:?Falta ESTADO_PASS}"
SHARDS="${SHARDS:-15}"

if ! [[ "$SHARDS" =~ ^[0-9]+$ ]] || [ "$SHARDS" -lt 2 ]; then
  echo "SHARDS debe ser un número >= 2." >&2
  exit 2
fi

rm -rf .trabajo/rebalanceo
mkdir -p .trabajo/rebalanceo/planos .trabajo/rebalanceo/nuevo

shopt -s nullglob
encontrados=0

for enc in estado/shard_*.json.enc; do
  base="$(basename "$enc" .enc)"
  if ! openssl enc -d -a -aes-256-cbc -pbkdf2 -iter 200000 \
        -in "$enc" -out ".trabajo/rebalanceo/planos/$base" -pass env:ESTADO_PASS; then
    echo "ERROR: no pude descifrar $enc" >&2
    exit 2
  fi
  encontrados=$((encontrados + 1))
done

if [ "$encontrados" -eq 0 ]; then
  echo "No hay shards cifrados en estado/. Nada que rebalancear."
  exit 0
fi

python elbruto_alumnos.py --maestro "$MAESTRO" --archivo .trabajo/rebalanceo/union.json \
  fusionar --patron '.trabajo/rebalanceo/planos/shard_*.json'

python elbruto_alumnos.py --maestro "$MAESTRO" --archivo .trabajo/rebalanceo/union.json \
  repartir --shards "$SHARDS" --salida .trabajo/rebalanceo/nuevo/shard_ --forzar

rm -f estado/shard_*.json.enc estado/shard_*.json
for f in .trabajo/rebalanceo/nuevo/shard_*.json; do
  base="$(basename "$f" .json)"
  openssl enc -a -aes-256-cbc -pbkdf2 -iter 200000 -salt \
    -in "$f" -out "estado/$base.json.enc" -pass env:ESTADO_PASS
done

echo "Shards nuevos: $(ls -1 estado/shard_*.json.enc | wc -l)"

git add -A estado
if git diff --cached --quiet; then
  echo "El estado ya estaba rebalanceado; no hay cambios."
  exit 0
fi

git commit -q -m "rebalancear estado a ${SHARDS} shards"
for i in 1 2 3 4 5 6; do
  if git push -q origin "HEAD:${GITHUB_REF_NAME}"; then
    echo "Listo: estado rebalanceado a ${SHARDS} shards."
    exit 0
  fi
  git pull -q --rebase --autostash origin "${GITHUB_REF_NAME}" || true
  sleep $((RANDOM % 5 + 3))
done
echo "No pude subir el estado rebalanceado." >&2
exit 1
