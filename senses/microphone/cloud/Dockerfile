FROM python:3.11-slim-bookworm

RUN apt-get update \
    && apt-get install -y --no-install-recommends alsa-utils \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY microphone/cloud/requirements.txt ./requirements.txt
RUN python -m pip install --no-cache-dir -r requirements.txt \
    && python -m pip install --no-cache-dir --no-deps openwakeword==0.6.0

COPY microphone/cloud/listen.py microphone/cloud/connector.py \
    microphone/cloud/reaction_dispatch.py ./
COPY speaker/text-to-bark/voice_client.py ./voice_client.py

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    MODELS_DIR=/models/openwakeword \
    WAKE_WORD=/models/openwakeword/hey_doggy_25000steps.onnx \
    STT_ENGINE=gemini \
    LANGUAGE=hu \
    GEMINI_MODEL=gemini-3.5-transcribe

CMD ["python", "listen.py"]