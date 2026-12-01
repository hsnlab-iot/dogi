#!/usr/bin/env python3
"""Choose a robot-dog expression and reply from a transcript using Ollama."""

import json
import os
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


DEFAULT_OLLAMA_URL = "http://10.6.6.20:11434"
DEFAULT_OLLAMA_MODEL = "gemma4:e4b"
DEFAULT_EXPRESSIONS_PATH = "/assets/eyes/eye_expressions.json"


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

    expression_catalog = [
        {"name": name, "description": str(details.get("description", ""))}
        for name, details in expressions.items()
        if isinstance(details, dict)
    ]
    if not expression_catalog:
        raise RuntimeError("Eye expression manifest contains no valid expression entries")

    allowed_names = [item["name"] for item in expression_catalog]
    response_schema = {
        "type": "object",
        "properties": {
            "eye_expression": {"type": "string", "enum": allowed_names},
            "speech": {"type": "string"},
        },
        "required": ["eye_expression", "speech"],
        "additionalProperties": False,
    }
    system_prompt = (
        "You are the personality controller for a friendly robot dog. "
        "Read the Hungarian user transcript, choose the most fitting eye expression, "
        "and write one short, natural reply in Hungarian. Do not claim that a real-world "
        "action was completed. Return only JSON matching the supplied schema. "
        "Available expressions: {}"
    ).format(json.dumps(expression_catalog, ensure_ascii=False))
    payload = {
        "model": os.getenv("OLLAMA_MODEL", DEFAULT_OLLAMA_MODEL),
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": transcript},
        ],
        "format": response_schema,
        "stream": False,
        "options": {"temperature": 0.2},
    }
    ollama_url = os.getenv("OLLAMA_URL", DEFAULT_OLLAMA_URL).rstrip("/")
    request = Request(
        ollama_url + "/api/chat",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    try:
        with urlopen(request, timeout=float(os.getenv("OLLAMA_TIMEOUT", "45"))) as response:
            result = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:500]
        raise RuntimeError("Ollama returned HTTP {}: {}".format(exc.code, detail)) from exc
    except (URLError, TimeoutError, OSError) as exc:
        raise RuntimeError("Could not reach Ollama at {}: {}".format(ollama_url, exc)) from exc
    except json.JSONDecodeError as exc:
        raise RuntimeError("Ollama returned invalid JSON") from exc

    try:
        content = result["message"]["content"]
        reaction = json.loads(content)
        expression = reaction["eye_expression"]
        speech = reaction["speech"]
    except (KeyError, TypeError, json.JSONDecodeError) as exc:
        raise RuntimeError("Ollama did not return the required expression/speech JSON") from exc

    if expression not in expressions:
        raise RuntimeError("Ollama selected an unknown eye expression: {!r}".format(expression))
    if not isinstance(speech, str) or not speech.strip():
        raise RuntimeError("Ollama returned empty speech")
    if len(speech.strip()) > 240:
        raise RuntimeError("Ollama speech is too long (maximum 240 characters)")

    return {"eye_expression": expression, "speech": speech.strip()}

if __name__ == "__main__":
    print(json.dumps(create_reaction("Jó kutyus! Ugrik, hopp!"), ensure_ascii=False))