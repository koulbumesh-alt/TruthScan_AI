#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

if [[ -x .venv/bin/python ]]; then
  PYTHON_BIN="${PYTHON_BIN:-.venv/bin/python}"
else
  PYTHON_BIN="${PYTHON_BIN:-python}"
fi

"$PYTHON_BIN" -m unittest discover -s backend/tests
"$PYTHON_BIN" -m py_compile backend/app/*.py backend/tests/*.py
node --check app.js
bash -n API_KEY_SETUP/2_INSTALL_KEYS.sh scripts/*.sh

"$PYTHON_BIN" - <<'PY'
from pathlib import Path
import yaml

blueprint = yaml.safe_load(Path("render.yaml").read_text(encoding="utf-8"))
service = blueprint["services"][0]
assert service["runtime"] == "docker"
assert service["numInstances"] == 1
assert service["healthCheckPath"] == "/api/v1/ready"
assert service["disk"]["mountPath"] == "/var/data"
assert any(
    item.get("key") == "TRUTHSCAN_DATABASE_PATH"
    and item.get("value") == "/var/data/truthscan.db"
    for item in service["envVars"]
)
print("Render Blueprint structure: OK")
PY

printf 'TRUTHSCAN release validation passed.\n'
