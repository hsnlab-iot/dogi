#!/usr/bin/env python3
"""Choose one robot-dog emotion from a transcript using Ollama."""

import json
import os
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener


DEFAULT_OLLAMA_URL = "http://10.6.6.20:11434"
DEFAULT_OLLAMA_MODEL = "gemma4:e4b"
DEFAULT_EXPRESSIONS_PATH = "/assets/eyes/eye_expressions.json"
DEFAULT_BARKS_PATH = "/assets/barks/barks.json"


def create_reaction(transcript):
    transcript = str(transcript).strip()
    if not transcript:
        raise ValueError("Transcript is empty")

    expressions_path = Path(
        os.getenv("EYE_EXPRESSIONS_PATH", DEFAULT_EXPRESSIONS_PATH)
    )
    try:
        manifest = json.loads(expressions_path.read_text(encoding="utf-8"))
        expressions = manifest["eyes"]
    except (OSError, json.JSONDecodeError, KeyError, TypeError) as exc:
        raise RuntimeError("Could not load eye expression manifest {}: {}".format(
            expressions_path, exc
        )) from exc

    if not isinstance(expressions, dict) or not expressions:
        raise RuntimeError("Eye expression manifest has no usable 'eyes' entries")

    barks_path = Path(os.getenv("BARKS_PATH", DEFAULT_BARKS_PATH))
    try:
        sounds = json.loads(barks_path.read_text(encoding="utf-8"))["sounds"]
    except (OSError, json.JSONDecodeError, KeyError, TypeError) as exc:
        raise RuntimeError("Could not load bark manifest {}: {}".format(
            barks_path, exc
        )) from exc
    if not isinstance(sounds, dict) or not sounds:
        raise RuntimeError("Bark manifest has no usable 'sounds' entries")

    expression_catalog = [
        {
            "name": name,
            "eyes": str(details.get("description", "")),
            "bark": str(sounds[name].get("description", "")),
        }
        for name, details in expressions.items()
        if isinstance(details, dict)
        and isinstance(details.get("animation"), str)
        and isinstance(sounds.get(name), dict)
        and isinstance(sounds[name].get("file"), str)
    ]
    if not expression_catalog:
        raise RuntimeError("Eye and bark manifests have no matching usable emotions")

    allowed_names = [item["name"] for item in expression_catalog]
    response_schema = {
        "type": "object",
        "properties": {
            "emotion": {"type": "string", "enum": allowed_names},
        },
        "required": ["emotion"],
        "additionalProperties": False,
    }
    system_prompt = (
        "You are the personality controller for a friendly robot dog. "
        "Read the Hungarian user transcript and choose exactly one emotion for the "
        "dog's reaction. The same emotion selects both its eyes and its bark. "
        "Do not generate speech or explanations. Return only JSON matching the "
        "supplied schema. Available emotions: {}"
    ).format(json.dumps(expression_catalog, ensure_ascii=False))
    payload = {
        "model": os.getenv("OLLAMA_MODEL", DEFAULT_OLLAMA_MODEL),
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": transcript},
        ],
        "format": response_schema,
        "stream": False,
        "think": False,
        "options": {"temperature": 0.2, "num_predict": 64},
    }
    ollama_url = os.getenv("OLLAMA_URL", DEFAULT_OLLAMA_URL).rstrip("/")
    request = Request(
        ollama_url + "/api/chat",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    timeout = float(os.getenv("OLLAMA_TIMEOUT", "180"))
    try:
        opener = build_opener(ProxyHandler({}))
        with opener.open(request, timeout=timeout) as response:
            result = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:500]
        raise RuntimeError("Ollama returned HTTP {}: {}".format(exc.code, detail)) from exc
    except TimeoutError as exc:
        raise RuntimeError(
            "Ollama request to {} timed out after {}s; check server load or increase OLLAMA_TIMEOUT"
            .format(ollama_url, timeout)
        ) from exc
    except (URLError, OSError) as exc:
        raise RuntimeError("Could not reach Ollama at {}: {}".format(ollama_url, exc)) from exc
    except json.JSONDecodeError as exc:
        raise RuntimeError("Ollama returned invalid JSON") from exc

    try:
        content = result["message"]["content"]
        reaction = json.loads(content)
        emotion = reaction["emotion"]
    except (KeyError, TypeError, json.JSONDecodeError) as exc:
        raise RuntimeError("Ollama did not return the required emotion JSON") from exc

    if set(reaction) != {"emotion"}:
        raise RuntimeError("Ollama must return only one emotion field")
    if not isinstance(emotion, str) or emotion not in allowed_names:
        raise RuntimeError("Ollama selected an unknown emotion: {!r}".format(emotion))

    return {"emotion": emotion}

if __name__ == "__main__":
    print(json.dumps(create_reaction("Jó kutyus! Ugrik, hopp!"), ensure_ascii=False))