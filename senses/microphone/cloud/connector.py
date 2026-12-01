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
        "You select the emotion expressed by a robot dog's eyes and bark. "
        "Understand Hungarian and English transcripts. Choose exactly one available emotion. "
        "Priority rules: first follow an explicit request to act or feel a particular way; "
        "otherwise reflect an emotion or state the user names or attributes to the dog, "
        "or mirror the user's clearly expressed emotion. For example, being called sleepy "
        "means sleepy, not happy; being called sad means sad, not a cheerful attempt to comfort. "
        "Respect negation: do not select an emotion the user explicitly denies. "
        "For multiple cues, prefer the last explicit positive request. "
        "Otherwise infer the intended reaction from the situation, implied meaning, and humor, "
        "even when no emotion word is spoken. Treat playful fictional situations as roleplay, "
        "not as factual claims to correct. Choose how the dog would feel in that situation. "
        "Rewards or praise suggest happy; losing a treat suggests sad; an unfair intrusion "
        "suggests angry; an unexpected absurd event suggests surprised; exhaustion or bedtime "
        "suggests sleepy; a shared secret suggests wink; affection suggests love; an upcoming "
        "walk or game suggests excited; a puzzle suggests thinking; a looming vacuum cleaner "
        "suggests scared; a delayed reward or being told to stay suggests waiting. "
        "These are contextual examples, not keyword rules: interpret the whole transcript. "
        "Use happy for praise or joy, not as a generic friendly default. "
        "Use neutral only for genuinely matter-of-fact input without a meaningful emotional "
        "situation, not merely because the user did not name an emotion. "
        "Never select a name outside the supplied schema. "
        "Do not generate speech or explanations. Return only JSON matching the "
        "supplied schema. Available emotions: {}"
    ).format(json.dumps(expression_catalog, ensure_ascii=False))
    examples = [
        ("álmos vagy", "sleepy"),
        ("Be sleepy", "sleepy"),
        ("Szomorú vagyok", "sad"),
        ("Légy mérges!", "angry"),
        ("Megszavaztak a hónap legjobb kutyájának!", "happy"),
        ("Elfogyott a jutifalat, és a bolt is bezárt.", "sad"),
        ("A macska elfoglalta a fekhelyedet, és még lakbért is kér.", "angry"),
        ("A postás ma neked hozott fizetést!", "surprised"),
        ("Egész nap labdát kergettél, már a szemedet sem bírod nyitva tartani.", "sleepy"),
        ("Tudom, ki tüntette el a zoknit, de köztünk marad.", "wink"),
        ("Te vagy a legjobb barátom, gyere ide egy nagy ölelésre!", "love"),
        ("Elő a pórázzal, indulunk a parkba labdázni!", "excited"),
        ("Ha elásol egy kekszet, kinő belőle egy kekszfa?", "thinking"),
        ("A porszívó megtanulta a nevedet, és téged keres.", "scared"),
        ("A jutifalat még töltődik: kilencvenkilenc százalék. Maradj itt.", "waiting"),
        ("What time is it?", "neutral"),
        ("Don't be sleepy. Be happy instead.", "happy"),
    ]
    messages = [{"role": "system", "content": system_prompt}]
    for example, emotion in examples:
        if emotion in allowed_names:
            messages.extend([
                {"role": "user", "content": example},
                {"role": "assistant", "content": json.dumps({"emotion": emotion})},
            ])
    messages.append({"role": "user", "content": transcript})
    payload = {
        "model": os.getenv("OLLAMA_MODEL", DEFAULT_OLLAMA_MODEL),
        "messages": messages,
        "format": response_schema,
        "stream": False,
        "think": False,
        "options": {"temperature": 0, "num_predict": 64},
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