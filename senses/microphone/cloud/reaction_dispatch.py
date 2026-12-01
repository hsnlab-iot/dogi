#!/usr/bin/env python3
"""Display eyes and play a matching bark for one emotion."""

import json
import os
import subprocess
import sys
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

DEFAULT_EXPRESSIONS_PATH = "/assets/eyes/eye_expressions.json"
DEFAULT_BARKS_PATH = "/assets/barks/barks.json"


def display_expression(expression, display_url, timeout, *, animated=True):
    manifest_path = Path(
        os.getenv("EYE_EXPRESSIONS_PATH", DEFAULT_EXPRESSIONS_PATH)
    )
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        asset_key = "animation" if animated else "still"
        animation = manifest["eyes"][expression][asset_key]
    except (OSError, json.JSONDecodeError, KeyError, TypeError) as exc:
        raise RuntimeError(
            "Could not find eye asset for expression {!r}: {}".format(expression, exc)
        ) from exc

    asset_root = manifest_path.parent.resolve()
    animation_path = (asset_root / animation).resolve()
    if not animation_path.is_relative_to(asset_root):
        raise RuntimeError("Expression animation path escapes the eye assets directory")
    try:
        image_data = animation_path.read_bytes()
    except OSError as exc:
        raise RuntimeError("Could not read eye animation {}: {}".format(animation_path, exc)) from exc

    request = Request(
        display_url.rstrip("/") + "/display",
        data=image_data,
        headers={"Content-Type": "image/gif" if animated else "image/png"},
        method="POST",
    )
    try:
        with urlopen(request, timeout=timeout) as response:
            print("Eye expression {!r}: HTTP {}".format(expression, response.status), flush=True)
    except (HTTPError, URLError, TimeoutError, OSError) as exc:
        raise RuntimeError("Could not display eye expression: {}".format(exc)) from exc


def display_waiting():
    display_url = os.getenv("EYE_DISPLAY_URL", "http://192.168.1.248:8090").strip()
    try:
        if display_url:
            display_expression(
                "waiting", display_url, float(os.getenv("EYE_DISPLAY_TIMEOUT", "5")),
                animated=False,
            )
    except (RuntimeError, ValueError) as exc:
        print("Could not display static waiting eye: {}".format(exc), flush=True)


def play_bark(emotion):
    manifest_path = Path(os.getenv("BARKS_PATH", DEFAULT_BARKS_PATH))
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        filename = manifest["sounds"][emotion]["file"]
        asset_root = manifest_path.parent.resolve()
        bark_path = (asset_root / filename).resolve()
    except (OSError, json.JSONDecodeError, KeyError, TypeError) as exc:
        raise RuntimeError("Could not find bark for emotion {!r}: {}".format(emotion, exc)) from exc

    if not bark_path.is_relative_to(asset_root):
        raise RuntimeError("Bark path escapes the bark assets directory")
    if not bark_path.is_file():
        raise RuntimeError("Bark file not found: {}".format(bark_path))

    voice_client_path = Path(__file__).with_name("voice_client.py")
    if not voice_client_path.is_file():
        voice_client_path = (
            Path(__file__).resolve().parents[2]
            / "speaker"
            / "text-to-bark"
            / "voice_client.py"
        )
    subprocess.run(
        [sys.executable, str(voice_client_path), "--wav", str(bark_path)], check=True
    )


def dispatch_reaction(reaction):
    emotion = reaction["emotion"]
    display_url = os.getenv("EYE_DISPLAY_URL", "http://192.168.1.248:8090").strip()
    display_timeout = float(os.getenv("EYE_DISPLAY_TIMEOUT", "5"))

    try:
        if display_url:
            display_expression(emotion, display_url, display_timeout)
    except (RuntimeError, ValueError) as exc:
        print("Could not display eye expression: {}".format(exc), flush=True)

    try:
        play_bark(emotion)
    except (RuntimeError, ValueError, OSError, subprocess.CalledProcessError) as exc:
        print("Could not play Dogi bark: {}".format(exc), flush=True)