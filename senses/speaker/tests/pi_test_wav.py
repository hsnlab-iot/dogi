#!/usr/bin/env python3
"""Play a WAV through the Raspberry Pi ALSA I2S output, with optional volume scaling."""

import array
import os
import subprocess
import tempfile
import wave

WAV_FILE = os.getenv("WAV_FILE", "Funny_Vine_Dog_Sings_Star_Wars_Song.wav")
DEVICE = os.getenv("ALSA_DEVICE", "plughw:CARD=MAX98357A,DEV=0")
LOOP = os.getenv("LOOP", "0") == "1"
VOLUME = float(os.getenv("VOLUME", "0.1"))  # 0.0-1.0, e.g. 0.3 = about 30% amplitude


def scaled_copy(path, factor):
    """Write a copy of a 16-bit PCM WAV with every sample multiplied by factor."""
    with wave.open(path, "rb") as src:
        params = src.getparams()
        if params.sampwidth != 2:
            raise SystemExit("VOLUME scaling only supports 16-bit WAV files")
        samples = array.array("h", src.readframes(src.getnframes()))

    for i, s in enumerate(samples):
        samples[i] = max(-32768, min(32767, int(s * factor)))

    out = tempfile.NamedTemporaryFile(suffix=".wav", delete=False)
    out.close()
    with wave.open(out.name, "wb") as dst:
        dst.setparams(params)
        dst.writeframes(samples.tobytes())
    return out.name


def main():
    with wave.open(WAV_FILE, "rb") as wav:
        channels = wav.getnchannels()
        rate = wav.getframerate()
        bits = wav.getsampwidth() * 8

    print("file:", WAV_FILE)
    print("channels:", channels, "rate:", rate, "bits:", bits)
    print("volume:", VOLUME)

    play_file = WAV_FILE
    if VOLUME != 1.0:
        play_file = scaled_copy(WAV_FILE, VOLUME)

    try:
        while True:
            subprocess.run(["aplay", "-D", DEVICE, play_file], check=True)
            if not LOOP:
                break
    finally:
        if play_file != WAV_FILE:
            os.remove(play_file)


if __name__ == "__main__":
    main()