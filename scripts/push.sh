#!/usr/bin/env bash
# Push al repo GitHub y actualiza el harvester local en el equipo principal.
# Uso: bash scripts/push.sh [mensaje-commit]
# Ejecuta `git push` y, si tiene exito, corre `python harvester.py update` para
# que la copia instalada en este equipo quede al dia con el sha pusheado.
set -e
REPO_DIR="$(cd "$(dirname "$0")/.." && pwd)"
cd "$REPO_DIR"
git push origin main
if [ $? -eq 0 ]; then
  PY="C:/Users/User/AppData/Local/Programs/Python/Python313/python.exe"
  [ -x "$PY" ] || PY="python"
  "$PY" harvester.py update
fi
