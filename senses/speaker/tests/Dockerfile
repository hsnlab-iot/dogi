# syntax=docker/dockerfile:1

FROM python:3.12-slim-bookworm

RUN apt-get update \
    && apt-get install -y --no-install-recommends alsa-utils \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY pi_main.py pi_test_wav.py test.wav ./

ENV ALSA_DEVICE=plughw:CARD=sndrpihifiberry,DEV=0 \
    PYTHONUNBUFFERED=1

CMD ["python3", "pi_test_wav.py"]

# Build on the Pi:
#   docker build -t rpi-amplifier-test .
#
# Run the WAV test:
#   docker run --rm -it --device /dev/snd --group-add audio \
#     rpi-amplifier-test
#
# Run the tone test:
#   docker run --rm -it --device /dev/snd --group-add audio \
#     rpi-amplifier-test python3 pi_main.py
