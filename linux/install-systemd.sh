#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PY_BIN="${PYTHON_BIN:-$(command -v python3)}"
UNIT_DIR="${HOME}/.config/systemd/user"
UNIT_FILE="${UNIT_DIR}/veeco.service"

mkdir -p "${UNIT_DIR}"

"${PY_BIN}" - <<PY > "${UNIT_FILE}"
import sys
sys.path.insert(0, "${ROOT_DIR}")
from workbench import platform_os
print(platform_os.render_systemd_unit(python_bin="${PY_BIN}", workdir="${ROOT_DIR}"), end="")
PY

systemctl --user daemon-reload
systemctl --user enable --now veeco.service
echo "Installed and started ${UNIT_FILE} -> http://127.0.0.1:8765"
