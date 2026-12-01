#!/usr/bin/env python3
"""Generate and play a 400 Hz tone through Raspberry Pi ALSA I2S."""

import math
import os
import struct
import subprocess
import tempfile
import wave

SAMPLE_RATE = 48000
FREQUENCY = 400
DURATION = float(os.getenv("TONE_DURATION", "3"))
VOLUME = float(os.getenv("VOLUME", "0.20"))
DEVICE = os.getenv("ALSA_DEVICE", "plughw:CARD=MAX98357A,DEV=0")


def create_tone(path):
    frame_count = int(SAMPLE_RATE * DURATION)
    with wave.open(path, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(SAMPLE_RATE)
        frames = bytearray(frame_count * 2)
        for i in range(frame_count):
            sample = int(32767 * VOLUME * math.sin(
                2 * math.pi * FREQUENCY * i / SAMPLE_RATE
            ))
            struct.pack_into("<h", frames, i * 2, sample)
        wav.writeframes(frames)


def main():
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tone:
        tone_path = tone.name

    try:
        create_tone(tone_path)
        print("Playing 400 Hz tone for %.1f seconds" % DURATION)
        subprocess.run(["aplay", "-D", DEVICE, tone_path], check=True)
    finally:
        os.unlink(tone_path)


if __name__ == "__main__":
    main()
