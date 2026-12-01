# syntax=docker/dockerfile:1

FROM python:3.12-slim-bookworm

RUN apt-get update \
    && apt-get install -y --no-install-recommends alsa-utils espeak-ng \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt ./
RUN python3 -m pip install --no-cache-dir -r requirements.txt

COPY voice_server.py voice_client.py ./

ENV ALSA_DEVICE=plughw:CARD=MAX98357A,DEV=0 \
    VOICE_HOST=0.0.0.0 \
    VOICE_PORT=8081 \
    PYTHONUNBUFFERED=1

EXPOSE 8081

CMD ["python3", "voice_server.py"]


# docker run --rm -it \
#   --device /dev/snd \
#   --group-add audio \
#   -p 8081:8081 \
#   -e ALSA_DEVICE=plughw:CARD=MAX98357A,DEV=0 \
#   rpi-amplifier-test python3 voice_server.


# docker run --rm -it \
#   --network host \
#   --device /dev/snd \
#   --group-add audio \
#   -e VOICE_SERVER_URL=http://127.0.0.1:8081 \
#   -e ALSA_DEVICE=plughw:CARD=MAX98357A,DEV=0 \
#   rpi-amplifier-test \
#   python3 voice_client.py "Hello, I am the robot dog"