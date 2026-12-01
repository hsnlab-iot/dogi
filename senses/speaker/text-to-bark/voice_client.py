#!/usr/bin/env python3
"""Play a local WAV or request speech and play it through Raspberry Pi ALSA."""

import argparse
import base64
import json
import os
import subprocess
import tempfile
import urllib.error
import urllib.request

SERVER_URL = os.getenv("VOICE_SERVER_URL", "http://127.0.0.1:8081").rstrip("/")
ROBOT_TOKEN = os.getenv("ROBOT_TOKEN", "")
DEVICE = os.getenv(
    "VOICE_ALSA_DEVICE",
    os.getenv("ALSA_DEVICE", "plughw:CARD=MAX98357A,DEV=0"),
)
VOLUME = float(os.getenv("VOLUME", "0.10"))


def request_speech(prompt: str) -> bytes:
    payload = json.dumps({"prompt": prompt}).encode("utf-8")
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if ROBOT_TOKEN:
        headers["X-Robot-Token"] = ROBOT_TOKEN

    request = urllib.request.Request(
        SERVER_URL + "/speak",
        data=payload,
        headers=headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            result = json.loads(response.read())
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise SystemExit(f"TTS server returned HTTP {exc.code}: {detail}")
    except urllib.error.URLError as exc:
        raise SystemExit(f"Could not reach TTS server: {exc.reason}")

    if result.get("format") != "wav":
        raise SystemExit("TTS server did not return WAV audio")
    try:
        return base64.b64decode(result["audio_base64"])
    except (KeyError, ValueError) as exc:
        raise SystemExit("TTS server returned invalid audio") from exc


def scale_wav(path: str, factor: float) -> str:
    if factor == 1.0:
        return path

    import array
    import wave

    with wave.open(path, "rb") as src:
        params = src.getparams()
        if src.getsampwidth() != 2:
            raise SystemExit("VOLUME scaling only supports 16-bit WAV files")
        samples = array.array("h", src.readframes(src.getnframes()))

    if os.name != "nt":
        if array.array("h").itemsize != 2:
            raise SystemExit("Unsupported 16-bit WAV platform")

    for index, sample in enumerate(samples):
        samples[index] = max(-32768, min(32767, int(sample * factor)))

    temp = tempfile.NamedTemporaryFile(suffix=".wav", delete=False)
    temp.close()
    with wave.open(temp.name, "wb") as dst:
        dst.setparams(params)
        dst.writeframes(samples.tobytes())
    return temp.name


def play_wav(path: str) -> None:
    play_file = path
    try:
        play_file = scale_wav(path, VOLUME)
        print("device:", DEVICE)
        print("volume:", VOLUME)
        subprocess.run(["aplay", "-D", DEVICE, play_file], check=True)
    finally:
        if play_file != path:
            os.unlink(play_file)


def speak_text(prompt: str) -> None:
    audio = request_speech(prompt)
    temp = tempfile.NamedTemporaryFile(suffix=".wav", delete=False)
    temp.write(audio)
    temp.close()
    try:
        print("text:", prompt)
        print("server:", SERVER_URL)
        play_wav(temp.name)
    finally:
        os.unlink(temp.name)


def main():
    parser = argparse.ArgumentParser(description="Play a WAV file or ask a voice server to speak text")
    parser.add_argument("--wav", help="Local WAV file to play without requesting TTS")
    parser.add_argument("prompt", nargs="*", help="Text to speak")
    args = parser.parse_args()
    if args.wav:
        if args.prompt:
            parser.error("--wav cannot be combined with a text prompt")
        play_wav(args.wav)
    elif args.prompt:
        speak_text(" ".join(args.prompt))
    else:
        parser.error("provide a text prompt or --wav FILE")


if __name__ == "__main__":
    main()
