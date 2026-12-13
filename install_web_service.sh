#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
DEPLOY_USER="$(id -un)"
SERVICE_PATH="/etc/systemd/system/greenhouse-upload.service"

if [[ ! -x "${SCRIPT_DIR}/.venv/bin/python" ]]; then
  echo "Run ./install.sh before installing the web service." >&2
  exit 1
fi

sudo usermod -aG video,i2c,gpio "${DEPLOY_USER}"
if [[ -f "${SCRIPT_DIR}/.env" ]]; then
  chmod 600 "${SCRIPT_DIR}/.env"
fi

sudo tee "${SERVICE_PATH}" >/dev/null <<EOF
[Unit]
Description=Greenhouse Disease Image Upload Classifier
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=${DEPLOY_USER}
WorkingDirectory=${SCRIPT_DIR}
ExecStart=${SCRIPT_DIR}/.venv/bin/python ${SCRIPT_DIR}/web_app.py --host 0.0.0.0 --port 8080
Restart=on-failure
RestartSec=3
Environment=PYTHONUNBUFFERED=1
Environment=ENABLE_CAMERA_STREAM=1
EnvironmentFile=-${SCRIPT_DIR}/.env
NoNewPrivileges=true
PrivateTmp=true
UMask=0077

[Install]
WantedBy=multi-user.target
EOF

sudo systemctl daemon-reload
sudo systemctl enable --now greenhouse-upload.service
sudo systemctl --no-pager --full status greenhouse-upload.service

echo
echo "Pins and wheel test: see WIRING.md (run motor_test.py with the service stopped)."
echo "Upload interface installed. Open http://$(hostname -I | awk '{print $1}'):8080"
