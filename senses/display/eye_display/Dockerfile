# syntax=docker/dockerfile:1

# ---------- build stage: compile spidev / lgpio into a venv ----------
FROM python:3.12-slim-bookworm AS builder

COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential swig \
    && rm -rf /var/lib/apt/lists/*

RUN uv venv /opt/venv
ENV VIRTUAL_ENV=/opt/venv
RUN uv pip install spidev gpiozero lgpio pillow numpy

# ---------- runtime stage ----------
FROM python:3.12-slim-bookworm

# DejaVu font used by the clock demo
RUN apt-get update \
    && apt-get install -y --no-install-recommends fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*

COPY --from=builder /opt/venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH" \
    GPIOZERO_PIN_FACTORY=lgpio \
    PYTHONUNBUFFERED=1 \
    TZ=Europe/Berlin

# lgpio writes small temporary files to the working directory
WORKDIR /app
COPY main.py .

EXPOSE 8090
CMD ["python", "main.py"]

# Build (on the Pi, 64-bit OS):
#   docker build -t dogzilla-eye-display .
#
# Run (pass through the SPI0 CE0 device and GPIO chip):
#   docker run --rm -it -p 8090:8090 \
#     --device /dev/spidev0.0 \
#     --device /dev/gpiochip0 \
#     dogzilla-eye-display