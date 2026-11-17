#!/bin/zsh
# Recrea backend/.venv con Python 3.9 y las versiones exactas de requirements.lock.txt.
# Python 3.13+ no sirve: pydantic-core 2.27 no compila ahí.
set -euo pipefail
BACKEND="$(cd "$(dirname "$0")/.." && pwd)"
PY="${PYTHON:-/Library/Developer/CommandLineTools/usr/bin/python3}"
"$PY" -c 'import sys; assert sys.version_info[:2] == (3, 9), f"Se necesita Python 3.9, este es {sys.version.split()[0]}"'
if [[ -d "$BACKEND/.venv" ]]; then
  mv "$BACKEND/.venv" "$BACKEND/.venv.old-$(date +%s)"
  echo "El entorno anterior quedó en $BACKEND/.venv.old-* (bórralo cuando confirmes que todo sirve)."
fi
"$PY" -m venv "$BACKEND/.venv"
"$BACKEND/.venv/bin/pip" install -q -r "$BACKEND/requirements.lock.txt"
echo "Listo: $("$BACKEND/.venv/bin/python" --version)"
