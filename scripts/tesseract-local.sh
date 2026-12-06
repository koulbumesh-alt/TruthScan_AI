#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
RUNTIME_DIR="${TRUTHSCAN_TESSERACT_RUNTIME:-$PROJECT_DIR/.runtime/tesseract}"
BINARY="$RUNTIME_DIR/usr/bin/tesseract"
LIB_DIR="$RUNTIME_DIR/usr/lib/x86_64-linux-gnu"
TESSDATA_DIR="$RUNTIME_DIR/usr/share/tesseract-ocr/5/tessdata"

if [[ ! -x "$BINARY" ]]; then
  echo "Local Tesseract runtime is missing. Run scripts/install_local_tesseract_debian.sh." >&2
  exit 127
fi

export LD_LIBRARY_PATH="$LIB_DIR${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
export TESSDATA_PREFIX="$TESSDATA_DIR"
exec "$BINARY" "$@"
