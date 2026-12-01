#!/usr/bin/env python3
"""Send a generated reaction to the eye display and speaker client."""

import json
import os
import subprocess
import sys
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

DEFAULT_EXPRESSIONS_PATH = "/assets/eyes/eye_expressions.json"


def display_expression(expression, display_url, timeout):
    manifest_path = Path(
        os.getenv("EYE_EXPRESSIONS_PATH", DEFAULT_EXPRESSIONS_PATH)
    )
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        animation = manifest["eyes"][expression]["animation"]
    except (OSError, json.JSONDecodeError, KeyError, TypeError) as exc:
        raise RuntimeError(
            "Could not find animation for expression {!r}: {}".format(expression, exc)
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
        headers={"Content-Type": "image/gif"},
        method="POST",
    )
    try:
        with urlopen(request, timeout=timeout) as response:
            print("Eye expression {!r}: HTTP {}".format(expression, response.status), flush=True)
    except (HTTPError, URLError, TimeoutError, OSError) as exc:
        raise RuntimeError("Could not display eye expression: {}".format(exc)) from exc


def dispatch_reaction(reaction):
    expression = reaction["eye_expression"]
    speech = reaction["speech"]
    display_url = os.getenv("EYE_DISPLAY_URL", "http://192.168.1.248:8090").strip()
    display_timeout = float(os.getenv("EYE_DISPLAY_TIMEOUT", "5"))

    try:
        if display_url:
            display_expression(expression, display_url, display_timeout)
    except (RuntimeError, ValueError) as exc:
        print("Could not display eye expression: {}".format(exc), flush=True)

    try:
        voice_client_path = Path(__file__).with_name("voice_client.py")
        if not voice_client_path.is_file():
            voice_client_path = (
                Path(__file__).resolve().parents[2]
                / "speaker"
                / "text-to-bark"
                / "voice_client.py"
            )
        subprocess.run([sys.executable, str(voice_client_path), speech], check=True)
    except (Exception, SystemExit) as exc:
        print("Could not speak Dogi response: {}".format(exc), flush=True)