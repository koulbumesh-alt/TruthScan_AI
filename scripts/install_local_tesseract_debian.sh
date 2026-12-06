#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
RUNTIME_DIR="${TRUTHSCAN_TESSERACT_RUNTIME:-$PROJECT_DIR/.runtime/tesseract}"
DOWNLOAD_DIR="$(mktemp -d -t truthscan-tesseract-XXXXXX)"
trap 'rm -rf "$DOWNLOAD_DIR"' EXIT

if ! command -v apt >/dev/null || ! command -v dpkg-deb >/dev/null; then
  echo "This installer requires Debian/Ubuntu apt and dpkg-deb." >&2
  exit 1
fi

packages=(
  tesseract-ocr
  tesseract-ocr-eng
  tesseract-ocr-hin
  tesseract-ocr-pan
  tesseract-ocr-osd
  libtesseract5
  libleptonica6
  libarchive13t64
  libgif7
)

rm -rf "$RUNTIME_DIR"
mkdir -p "$RUNTIME_DIR"
cd "$DOWNLOAD_DIR"
apt download "${packages[@]}"
for package in ./*.deb; do
  dpkg-deb -x "$package" "$RUNTIME_DIR"
done

chmod +x "$PROJECT_DIR/scripts/tesseract-local.sh"
"$PROJECT_DIR/scripts/tesseract-local.sh" --version | head -n 2
"$PROJECT_DIR/scripts/tesseract-local.sh" --list-langs

echo "Local Tesseract OCR runtime installed at: $RUNTIME_DIR"
echo "English, Hindi, Punjabi, and orientation data are enabled. No root access was required."
