#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
VENV_DIR="${SCRIPT_DIR}/.venv"

sudo apt update
sudo apt install -y \
  python3-full \
  python3-venv \
  python3-picamera2 \
  python3-opencv \
  python3-pil \
  python3-numpy \
  python3-gpiozero \
  python3-lgpio

python3 -m venv --system-site-packages "${VENV_DIR}"
"${VENV_DIR}/bin/python" -m pip install --upgrade pip
"${VENV_DIR}/bin/python" -m pip install -r "${SCRIPT_DIR}/requirements.txt"
mkdir -p "${SCRIPT_DIR}/outputs" "${SCRIPT_DIR}/data"
chmod +x "${SCRIPT_DIR}/run_live.sh" "${SCRIPT_DIR}/start_web.sh" "${SCRIPT_DIR}/install_web_service.sh" "${SCRIPT_DIR}/install_sensor_support.sh"

echo
echo "Installation complete."
echo "Activate with: source ${VENV_DIR}/bin/activate"
echo "Then run:      python ${SCRIPT_DIR}/check_model.py"
echo "Workflow check: python ${SCRIPT_DIR}/check_workflow.py"
