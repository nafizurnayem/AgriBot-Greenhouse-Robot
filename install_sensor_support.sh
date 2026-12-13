#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"

if [[ ! -x "${SCRIPT_DIR}/.venv/bin/python" ]]; then
  echo "Run ./install.sh before installing optional sensor support." >&2
  exit 1
fi

sudo apt update
sudo apt install -y libgpiod2 python3-libgpiod i2c-tools
"${SCRIPT_DIR}/.venv/bin/python" -m pip install -r "${SCRIPT_DIR}/requirements-sensors.txt"

echo "Sensor libraries installed. Wire and calibrate the hardware, then update sensor_config.json."
echo "Do not enable dht22_ads1115 while calibration fields are null."
