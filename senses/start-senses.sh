#!/bin/sh
set -eu

SENSES_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
REPO_DIR=$(CDPATH= cd -- "$SENSES_DIR/.." && pwd)
cd "$REPO_DIR"

sudo -v

overlay_is_loaded() {
  sudo dtoverlay -l 2>/dev/null | grep -F -- "$1" >/dev/null 2>&1
}

ensure_overlay() {
  if overlay_is_loaded "$1"; then
    echo "Device-tree overlay already loaded: $1"
  else
    echo "Loading device-tree overlay: $1"
    sudo dtoverlay "$1"
  fi
}

ensure_overlay googlevoicehat-soundcard
# ensure_overlay max98357a

# Set the amplifier shutdown pin high; repeating this GPIO state is safe.
sudo pinctrl 16 op dh

if [ -e /dev/spidev0.0 ]; then
  echo "SPI device already available: /dev/spidev0.0"
else
  if ! command -v dtparam >/dev/null 2>&1; then
    echo "SPI is disabled and dtparam is unavailable; enable SPI and reboot." >&2
    exit 1
  fi
  sudo dtparam spi=on
  if [ ! -e /dev/spidev0.0 ]; then
    echo "SPI was enabled, but /dev/spidev0.0 is still missing; reboot the Pi and retry." >&2
    exit 1
  fi
fi

if [ -z "${AUDIO_GID:-}" ]; then
  AUDIO_GID=$(getent group audio | cut -d: -f3)
fi
if [ -z "$AUDIO_GID" ]; then
  echo "Could not determine the host audio group ID" >&2
  exit 1
fi
export AUDIO_GID

docker compose -f "$SENSES_DIR/docker-compose.yaml" \
  --env-file "$SENSES_DIR/.env" \
  up --build