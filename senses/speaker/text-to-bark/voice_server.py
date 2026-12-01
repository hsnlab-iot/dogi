#!/usr/bin/env python3
"""Small TTS server for the robot dog's speaker."""

import base64
import json
import os
import subprocess
import tempfile
from pathlib import Path

import uvicorn
from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel, Field

HOST = os.getenv("VOICE_HOST", "0.0.0.0")
PORT = int(os.getenv("VOICE_PORT", "8081"))
ROBOT_TOKEN = os.getenv("ROBOT_TOKEN", "")
TTS_API_URL = os.getenv("TTS_API_URL", "").rstrip("/")
TTS_API_KEY = os.getenv("TTS_API_KEY", "")
TTS_MODEL = os.getenv("TTS_MODEL", "tts-1")
TTS_VOICE = os.getenv("TTS_VOICE", "alloy")
ESPEAK_VOICE = os.getenv("ESPEAK_VOICE", "en")
MAX_PROMPT_LENGTH = int(os.getenv("MAX_PROMPT_LENGTH", "1000"))

app = FastAPI(title="Dogzilla Voice")


class SpeakRequest(BaseModel):
    prompt: str = Field(..., min_length=1, max_length=MAX_PROMPT_LENGTH)


def authorized(token: str, x_robot_token: str) -> bool:
    if not ROBOT_TOKEN:
        return True
    return token == ROBOT_TOKEN or x_robot_token == ROBOT_TOKEN


def synthesize_local(text: str) -> bytes:
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as temp:
        path = temp.name
    try:
        subprocess.run(
            ["espeak-ng", "-v", ESPEAK_VOICE, "-w", path, text],
            check=True,
            capture_output=True,
        )
        return Path(path).read_bytes()
    finally:
        try:
            os.unlink(path)
        except FileNotFoundError:
            pass


def synthesize_remote(text: str) -> bytes:
    import urllib.request

    payload = json.dumps({
        "model": TTS_MODEL,
        "voice": TTS_VOICE,
        "input": text,
        "response_format": "wav",
    }).encode("utf-8")
    headers = {"Content-Type": "application/json", "Accept": "audio/wav, application/json"}
    if TTS_API_KEY:
        headers["Authorization"] = f"Bearer {TTS_API_KEY}"

    request = urllib.request.Request(TTS_API_URL, data=payload, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=90) as response:
            content_type = response.headers.get("Content-Type", "").lower()
            data = response.read()
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Remote TTS request failed: {exc}") from exc

    if "json" in content_type:
        try:
            result = json.loads(data)
        except json.JSONDecodeError as exc:
            raise HTTPException(status_code=502, detail="Remote TTS returned invalid JSON") from exc
        encoded = result.get("audio_base64") or result.get("audio") or result.get("b64_json")
        if not encoded:
            raise HTTPException(status_code=502, detail="Remote TTS returned no audio")
        if encoded.startswith("data:audio/"):
            encoded = encoded.split(",", 1)[-1]
        try:
            data = base64.b64decode(encoded)
        except Exception as exc:
            raise HTTPException(status_code=502, detail="Remote TTS returned invalid base64 audio") from exc

    if not data:
        raise HTTPException(status_code=502, detail="Remote TTS returned empty audio")
    return data


@app.post("/speak")
def speak(request: SpeakRequest, token: str = "", x_robot_token: str = Header("")):
    if not authorized(token, x_robot_token):
        raise HTTPException(status_code=401, detail="bad token")

    text = request.prompt.strip()
    if TTS_API_URL:
        audio = synthesize_remote(text)
    else:
        try:
            audio = synthesize_local(text)
        except FileNotFoundError:
            raise HTTPException(
                status_code=503,
                detail="No TTS configured: set TTS_API_URL or install espeak-ng",
            )
        except subprocess.CalledProcessError as exc:
            raise HTTPException(status_code=502, detail=f"Local TTS failed: {exc.stderr}")

    return JSONResponse({
        "text": text,
        "format": "wav",
        "audio_base64": base64.b64encode(audio).decode("ascii"),
    })


@app.get("/health")
def health():
    return {"ok": True, "provider": "remote" if TTS_API_URL else "espeak-ng"}


@app.get("/text", response_class=HTMLResponse)
@app.get("/", response_class=HTMLResponse, include_in_schema=False)
def text_interface():
    return """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Dogzilla Text to Speech</title>
  <style>
    :root { color-scheme: light; font-family: Georgia, "Times New Roman", serif; }
    * { box-sizing: border-box; }
    body { margin: 0; min-height: 100vh; display: grid; place-items: center; background: #f3efe5; color: #18202a; }
    main { width: min(680px, calc(100vw - 32px)); }
    h1 { margin: 0 0 8px; font-size: clamp(28px, 7vw, 44px); }
    p { margin: 0 0 18px; color: #59616b; }
    form { display: grid; gap: 12px; }
    textarea, input { width: 100%; border: 1px solid #9a9fa5; background: #fff; color: #18202a; font: 18px Georgia, "Times New Roman", serif; }
    textarea { min-height: 180px; resize: vertical; padding: 16px; }
    input { height: 44px; padding: 0 12px; }
    button { width: 100%; height: 48px; border: 0; background: #176b87; color: white; font: bold 17px Georgia, "Times New Roman", serif; cursor: pointer; }
    button:disabled { cursor: wait; opacity: 0.65; }
    .status { min-height: 24px; color: #59616b; }
    audio { width: 100%; height: 44px; }
    .hidden { display: none; }
  </style>
</head>
<body>
  <main>
    <h1>Text to Speech</h1>
    <p>Generate speech for the robot dog. The RPi plays the WAV through <code>voice_client.py</code>.</p>
    <form id="speech-form">
      <textarea id="prompt" maxlength="1000" required placeholder="Type something for the robot dog to say...">Hello, I am the robot dog.</textarea>
      <input id="token" type="password" placeholder="Robot token (optional)">
      <button id="generate" type="submit">Generate speech</button>
    </form>
    <div id="status" class="status" role="status"></div>
    <audio id="player" controls class="hidden"></audio>
  </main>
<script>
  const form = document.querySelector('#speech-form');
  const prompt = document.querySelector('#prompt');
  const token = document.querySelector('#token');
  const button = document.querySelector('#generate');
  const status = document.querySelector('#status');
  const player = document.querySelector('#player');

  form.addEventListener('submit', async (event) => {
    event.preventDefault();
    button.disabled = true;
    status.textContent = 'Generating speech...';
    player.classList.add('hidden');

    try {
      const headers = {'Content-Type': 'application/json'};
      if (token.value) headers['X-Robot-Token'] = token.value;
      const response = await fetch('/speak', {
        method: 'POST',
        headers,
        body: JSON.stringify({prompt: prompt.value})
      });
      const result = await response.json();
      if (!response.ok) throw new Error(result.detail || 'Speech generation failed');

      const bytes = Uint8Array.from(atob(result.audio_base64), char => char.charCodeAt(0));
      const url = URL.createObjectURL(new Blob([bytes], {type: 'audio/wav'}));
      player.src = url;
      player.classList.remove('hidden');
      status.textContent = 'Speech generated.';
      await player.play();
    } catch (error) {
      status.textContent = error.message;
    } finally {
      button.disabled = false;
    }
  });
</script>
</body>
</html>"""


if __name__ == "__main__":
    uvicorn.run("voice_server:app", host=HOST, port=PORT)
