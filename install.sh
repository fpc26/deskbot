#!/usr/bin/env bash
# One-command install for Raspberry Pi OS 64-bit / Debian arm64.
# Usage: curl -fsSL <raw install.sh> | sudo bash
#    or: sudo ./install.sh
set -euo pipefail

INSTALL_DIR="${INSTALL_DIR:-/opt/kosmo-desk-voice}"
REPO_RAW="${REPO_RAW:-https://raw.githubusercontent.com/fpc26/kosmo-desk-voice/main}"
IMAGE="${IMAGE:-ghcr.io/fpc26/kosmo-desk-voice:0.1.0}"

if [[ "$(id -u)" -ne 0 ]]; then
  echo "Run as root: sudo $0" >&2
  exit 1
fi

export DEBIAN_FRONTEND=noninteractive

if ! command -v docker >/dev/null 2>&1; then
  echo "Installing Docker..."
  apt-get update
  apt-get install -y ca-certificates curl
  curl -fsSL https://get.docker.com | sh
  systemctl enable --now docker
fi

if ! docker compose version >/dev/null 2>&1; then
  apt-get update
  apt-get install -y docker-compose-plugin
fi

apt-get update
apt-get install -y alsa-utils

mkdir -p "${INSTALL_DIR}/data"
chown -R 1000:1000 "${INSTALL_DIR}/data"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [[ -f "${SCRIPT_DIR}/docker-compose.yml" ]]; then
  cp "${SCRIPT_DIR}/docker-compose.yml" "${INSTALL_DIR}/docker-compose.yml"
  cp "${SCRIPT_DIR}/systemd/kosmo-desk-voice.service" /etc/systemd/system/kosmo-desk-voice.service
else
  curl -fsSL "${REPO_RAW}/docker-compose.yml" -o "${INSTALL_DIR}/docker-compose.yml"
  curl -fsSL "${REPO_RAW}/systemd/kosmo-desk-voice.service" -o /etc/systemd/system/kosmo-desk-voice.service
fi

detect_usb() {
  local kind="$1"
  local bin="arecord"
  [[ "${kind}" == "playback" ]] && bin="aplay"
  local line card device
  line="$("${bin}" -l 2>/dev/null | grep -iE 'usb|jabra|speak' | head -n1 || true)"
  if [[ -z "${line}" ]]; then
    line="$("${bin}" -l 2>/dev/null | grep -E '^card ' | head -n1 || true)"
  fi
  if [[ "${line}" =~ card\ ([0-9]+):.*device\ ([0-9]+): ]]; then
    card="${BASH_REMATCH[1]}"
    device="${BASH_REMATCH[2]}"
    echo "plughw:${card},${device}"
  fi
}

CAPTURE_DEVICE="$(detect_usb capture || true)"
PLAYBACK_DEVICE="$(detect_usb playback || true)"
cat > "${INSTALL_DIR}/.env" <<EOF
CAPTURE_DEVICE=${CAPTURE_DEVICE}
PLAYBACK_DEVICE=${PLAYBACK_DEVICE}
EOF

echo "Detected capture device: ${CAPTURE_DEVICE:-none}"
echo "Detected playback device: ${PLAYBACK_DEVICE:-none}"
echo "Pulling ${IMAGE}..."
docker pull "${IMAGE}"

# Rewrite the compose image in case IMAGE was overridden.
sed -i "s|image: ghcr.io/fpc26/kosmo-desk-voice:.*|image: ${IMAGE}|" "${INSTALL_DIR}/docker-compose.yml"

systemctl daemon-reload
systemctl enable --now kosmo-desk-voice.service

echo
echo "Kosmo Desk Voice is installed."
echo "Open http://$(hostname -I | awk '{print $1}'):8747 and set a settings password."
echo "USB audio is passed through /dev/snd. If capture fails, stop other apps using the speakerphone."
