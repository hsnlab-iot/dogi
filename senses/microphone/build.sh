#!/bin/sh
set -eu

SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
cd "$SCRIPT_DIR"

: "${GEMINI_API_KEY:?Export GEMINI_API_KEY before running this script}"

sudo dtoverlay googlevoicehat-soundcard
docker build -f cloud/Dockerfile -t pi-voice-cloud "$SCRIPT_DIR/.."
AUDIO_GID=$(getent group audio | cut -d: -f3)
docker run --rm -it \
  --device=/dev/snd \
  --group-add "$AUDIO_GID" \
  -e ALSA_DEVICE=plughw:3,0 \
  -e WAKE_WORD=/models/openwakeword/hey_doggy_25000steps.onnx \
  -e STT_ENGINE=gemini \
  -e LANGUAGE=hu \
  -e GEMINI_API_KEY \
  -e GEMINI_MODEL=gemini-3.5-transcribe \
  -e OLLAMA_URL="${OLLAMA_URL:-http://10.6.6.20:11434}" \
  -e EYE_CLIENT_URL="http://192.168.1.248:8080" \
  -e EYE_DISPLAY_URL="${EYE_DISPLAY_URL:-http://192.168.1.248:8090}" \
  -e VOICE_SERVER_URL="${VOICE_SERVER_URL:-http://192.168.1.248:8081}" \
  -e VOICE_ALSA_DEVICE="${VOICE_ALSA_DEVICE:-plughw:CARD=MAX98357A,DEV=0}" \
  -e ROBOT_TOKEN \
  -v "$SCRIPT_DIR/models/openwakeword:/models/openwakeword" \
  -v "$SCRIPT_DIR/../assets/eyes:/assets/eyes:ro" \
  -v "$SCRIPT_DIR/../assets/barks:/assets/barks:ro" \
  pi-voice-cloud