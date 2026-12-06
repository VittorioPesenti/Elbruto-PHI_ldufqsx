#!/usr/bin/env bash
# Worker de ElBruto para GitHub Actions.
#
# Cada worker trabaja SOLO sobre su propio archivo de estado:
#   estado/shard_00.json(.enc), estado/shard_01.json(.enc), ...
# Por eso se pueden correr 10 o 20 jobs en paralelo sin que se pisen.
#
# Variables que recibe (desde el workflow):
#   SHARD, MAESTRO, ACCION, HILOS, HILOS_CREAR, NIVEL, MAXIMO, CANTIDAD,
#   PREFIJO, ESTADO_PASS, PERMITIR_PLANO, GITHUB_REF_NAME
set -uo pipefail

SHARD="${SHARD:?Falta la variable SHARD}"
MAESTRO="${MAESTRO:-PHI_ldufqsx}"
ACCION="${ACCION:-entrenar}"
HILOS="${HILOS:-2}"
HILOS_CREAR="${HILOS_CREAR:-1}"
MAX_MINUTOS="${MAX_MINUTOS:-0}"
NIVEL="${NIVEL:-50}"
MAXIMO="${MAXIMO:-100}"
CANTIDAD="${CANTIDAD:-10}"
PREFIJO="${PREFIJO:-}"
PASS="${ESTADO_PASS:-}"
PERMITIR_PLANO="${PERMITIR_PLANO:-0}"
SHARD2="$(printf '%02d' "$SHARD")"

PLANO=".trabajo/shard_${SHARD2}.json"
CRUDO="estado/shard_${SHARD2}.json"
CIFRADO="estado/shard_${SHARD2}.json.enc"
HASH_OK=".trabajo/shard_${SHARD2}.hash"
FLAG=".trabajo/corriendo_${SHARD2}"

mkdir -p .trabajo estado

if [ -z "$PASS" ] && [ "$PERMITIR_PLANO" != "1" ]; then
  echo "ERROR: falta el secreto ESTADO_PASS." >&2
  echo "Ponlo en Settings > Secrets and variables > Actions (recomendado), o," >&2
  echo "si el repo es PRIVADO, crea la variable PERMITIR_PLANO=1 para guardar sin cifrar." >&2
  exit 2
fi

# --- Estado inicial (descifra si hace falta) -----------------------------------
if [ -f "$CIFRADO" ]; then
  if [ -z "$PASS" ]; then
    echo "ERROR: existe $CIFRADO pero falta ESTADO_PASS." >&2
    exit 2
  fi
  if ! openssl enc -d -a -aes-256-cbc -pbkdf2 -iter 200000 \
        -in "$CIFRADO" -out "$PLANO" -pass env:ESTADO_PASS; then
    echo "ERROR: no pude descifrar $CIFRADO (¿ESTADO_PASS incorrecta?)." >&2
    exit 2
  fi
elif [ -f "$CRUDO" ]; then
  cp "$CRUDO" "$PLANO"
else
  printf '{"maestro":"%s","alumnos":[]}\n' "$MAESTRO" > "$PLANO"
fi

# --- Guardar: cifrar + commit + push con reintentos ---------------------------
guardar() {
  local hash i
  hash="$(sha256sum "$PLANO" | cut -d' ' -f1)"
  if [ -f "$HASH_OK" ] && [ "$hash" = "$(cat "$HASH_OK")" ]; then
    return 0   # nada cambió desde el último guardado
  fi

  if [ -n "$PASS" ]; then
    if ! openssl enc -a -aes-256-cbc -pbkdf2 -iter 200000 -salt \
          -in "$PLANO" -out "$CIFRADO" -pass env:ESTADO_PASS; then
      echo "AVISO: no pude cifrar el shard ${SHARD2}." >&2
      return 1
    fi
    git add "$CIFRADO"
  else
    cp "$PLANO" "$CRUDO"
    git add -f "$CRUDO"
  fi

  if git diff --cached --quiet; then
    echo "$hash" > "$HASH_OK"
    return 0
  fi

  git commit -q -m "estado shard ${SHARD2} (${ACCION})" || return 1

  for i in 1 2 3 4 5 6; do
    if git push -q origin "HEAD:${GITHUB_REF_NAME}" 2>/dev/null; then
      echo "$hash" > "$HASH_OK"
      return 0
    fi
    git pull -q --rebase --autostash origin "${GITHUB_REF_NAME}" 2>/dev/null || true
    sleep $((RANDOM % 5 + 3))
  done
  echo "AVISO: no pude subir el estado del shard ${SHARD2}; se reintentará." >&2
  return 1
}

# --- Comando -------------------------------------------------------------------
ARGS=(--maestro "$MAESTRO" --archivo "$PLANO" --hilos "$HILOS")
if [ "${MAX_MINUTOS:-0}" -gt 0 ] 2>/dev/null; then
  ARGS+=(--max-minutos "$MAX_MINUTOS")
fi
case "$ACCION" in
  subir)
    ARGS+=(subir --nivel "$NIVEL" --max "$MAXIMO" --hilos-crear "$HILOS_CREAR" --hilos-entrenar "$HILOS")
    ;;
  crear)
    ARGS+=(crear "$CANTIDAD")
    ;;
  estado)
    ARGS+=(estado)
    ;;
  *)
    ARGS+=(entrenar)
    ;;
esac
if [ -n "$PREFIJO" ] && { [ "$ACCION" = "subir" ] || [ "$ACCION" = "crear" ]; }; then
  ARGS+=(--prefijo "$PREFIJO")
fi

echo "== shard ${SHARD2} | accion=${ACCION} | hilos=${HILOS} | cifrado=$([ -n "$PASS" ] && echo si || echo no) =="

# Guarda cada 2 minutos mientras corre: si el job se corta, no se pierden llaves.
touch "$FLAG"
(
  n=0
  while [ -f "$FLAG" ]; do
    sleep 10
    n=$((n + 10))
    if [ "$n" -ge 120 ]; then
      [ -f "$FLAG" ] && guardar || true
      n=0
    fi
  done
) &
SINCRO=$!

finalizar() {
  rm -f "$FLAG"
  wait "$SINCRO" 2>/dev/null || true
  guardar || true
}
trap 'finalizar; exit 143' TERM INT

python elbruto_alumnos.py "${ARGS[@]}"
RC=$?

finalizar
exit "$RC"
