import asyncio
import base64
import io
import os
from pathlib import Path
from colorsys import hsv_to_rgb
from urllib.parse import quote

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse, Response
from PIL import Image, ImageDraw, ImageFilter

APP_SIZE = 240
PI_DISPLAY_URL = os.getenv("PI_DISPLAY_URL", "").rstrip("/")
DEFAULT_MODE = os.getenv("GENERATION_MODE", "remote").lower()
REMOTE_IMAGE_URL = os.getenv(
    "REMOTE_IMAGE_URL",
    "https://gen.pollinations.ai/image/{prompt}",
).rstrip("/")
REMOTE_API_KEY = os.getenv("REMOTE_API_KEY", os.getenv("POLLINATIONS_API_KEY", ""))
REMOTE_MODEL = os.getenv("REMOTE_MODEL", "flux")
REMOTE_TIMEOUT = float(os.getenv("REMOTE_TIMEOUT", "90"))


def find_wake_gif_path() -> Path:
    configured_path = os.getenv("WAKE_GIF_PATH")
    if configured_path:
        return Path(configured_path)

    app_dir = Path(__file__).resolve().parent
    roots = (app_dir, *app_dir.parents)
    candidates = [app_dir / "eyes" / "gif" / "eye_waiting.gif"]
    for root in roots:
        candidates.extend((
            root / "assets" / "eyes" / "gif" / "eye_waiting.gif",
            root / "assets" / "gif" / "eye_waiting.gif",
            root / "eyes_export" / "gif" / "eye_waiting.gif",
        ))
    return next((path for path in candidates if path.is_file()), candidates[0])


WAKE_GIF_PATH = find_wake_gif_path()
WAKE_ANIMATION_TASK = None
WAKE_ANIMATION_STOP = None
WAKE_ANIMATION_LOCK = asyncio.Lock()

app = FastAPI(title="Dogzilla Eye Model")


def circular_frame(image: Image.Image) -> Image.Image:
    image = image.convert("RGB")
    width, height = image.size
    side = min(width, height)
    left, top = (width - side) // 2, (height - side) // 2
    image = image.crop((left, top, left + side, top + side))
    image = image.resize((APP_SIZE, APP_SIZE), Image.Resampling.LANCZOS)
    mask = Image.new("L", (APP_SIZE, APP_SIZE), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, APP_SIZE - 1, APP_SIZE - 1), fill=255)
    return Image.composite(image, Image.new("RGB", (APP_SIZE, APP_SIZE), (0, 0, 0)), mask)


def fallback_image(prompt: str) -> Image.Image:
    words = prompt.lower()
    seed = sum((index + 1) * ord(char) for index, char in enumerate(words))

    if any(word in words for word in ("angry", "red", "fire", "danger", "energy")):
        iris, glow, pupil = (232, 42, 28), (255, 150, 75), (35, 8, 12)
    elif any(word in words for word in ("calm", "blue", "water", "sleep", "peace")):
        iris, glow, pupil = (55, 145, 230), (120, 225, 255), (8, 20, 55)
    elif any(word in words for word in ("happy", "yellow", "sun", "joy", "gold")):
        iris, glow, pupil = (230, 178, 38), (255, 238, 145), (55, 38, 8)
    elif any(word in words for word in ("purple", "neon", "future", "space")):
        iris, glow, pupil = (160, 74, 220), (220, 130, 255), (18, 8, 48)
    elif any(word in words for word in ("green", "nature", "forest", "alive")):
        iris, glow, pupil = (58, 170, 105), (145, 245, 175), (8, 38, 24)
    else:
        hue = (seed % 360) / 360
        r, g, b = [int(value * 255) for value in hsv_to_rgb(hue, 0.68, 0.92)]
        iris, glow, pupil = (r, g, b), tuple(min(255, value + 70) for value in (r, g, b)), (12, 12, 28)

    background = tuple(max(4, value // 5) for value in iris)
    image = Image.new("RGB", (APP_SIZE, APP_SIZE), background)
    draw = ImageDraw.Draw(image)

    cx = 120 + ((seed % 13) - 6)
    cy = 120 + (((seed // 13) % 13) - 6)
    draw.ellipse((18, 36, 222, 204), fill=(8, 12, 20), outline=glow, width=3)
    draw.ellipse((38, 56, 202, 184), fill=(238, 224, 195), outline=(255, 255, 255), width=2)

    draw.ellipse((cx - 69, cy - 69, cx + 69, cy + 69), fill=iris, outline=glow, width=3)
    for ring in range(60, 20, -8):
        shade = tuple(max(0, min(255, value + ((ring % 16) - 8))) for value in iris)
        draw.ellipse((cx - ring, cy - ring, cx + ring, cy + ring), outline=shade, width=2)

    pupil_radius = 26 + (seed % 7)
    draw.ellipse(
        (cx - pupil_radius, cy - pupil_radius, cx + pupil_radius, cy + pupil_radius),
        fill=pupil,
    )

    highlight_x = cx - 31 + (seed % 9)
    highlight_y = cy - 34 + ((seed // 9) % 9)
    draw.ellipse((highlight_x - 11, highlight_y - 11,
                  highlight_x + 11, highlight_y + 11), fill=(255, 255, 255))
    draw.ellipse((highlight_x - 5, highlight_y - 5,
                  highlight_x + 5, highlight_y + 5), fill=glow)

    return image.filter(ImageFilter.GaussianBlur(radius=0.35))


async def remote_image(prompt: str, config: dict) -> Image.Image:
    raw_url = str(config.get("remote_image_url") or REMOTE_IMAGE_URL).strip()
    remote_url = raw_url.rstrip("/")
    api_key = str(config.get("remote_api_key") or REMOTE_API_KEY).strip()
    model = str(config.get("remote_model") or REMOTE_MODEL).strip()

    if remote_url and "://" not in remote_url:
        remote_url = f"https://{remote_url}"

    if not remote_url:
        raise HTTPException(
            status_code=503,
            detail="Remote mode needs REMOTE_IMAGE_URL",
        )

    payload = {
        "prompt": prompt,
        "width": APP_SIZE,
        "height": APP_SIZE,
        "circular": True,
    }
    if model:
        payload["model"] = model

    headers = {"Accept": "image/png, application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    try:
        timeout = float(config.get("remote_timeout") or REMOTE_TIMEOUT)
        async with httpx.AsyncClient(timeout=timeout) as client:
            last_error = None
            for attempt in range(2):
                try:
                    if "{prompt}" in remote_url:
                        request_url = remote_url.format(prompt=quote(prompt, safe=""))
                        response = await client.get(
                            request_url,
                            params={
                                "model": model or "flux",
                                "width": APP_SIZE,
                                "height": APP_SIZE,
                            },
                            headers=headers,
                        )
                    else:
                        response = await client.post(remote_url, json=payload, headers=headers)
                    response.raise_for_status()
                    last_error = None
                    break
                except httpx.HTTPStatusError as exc:
                    last_error = exc
                    if exc.response.status_code not in (502, 503, 504) or attempt == 1:
                        raise
                    await asyncio.sleep(1)
            if last_error is not None:
                raise last_error

            content_type = response.headers.get("Content-Type", "").lower()
            if "image" in content_type:
                image = Image.open(io.BytesIO(response.content))
            else:
                data = response.json()
                result = data.get("data", [{}])[0] if isinstance(data, dict) else {}
                encoded = (
                    data.get("image")
                    or data.get("b64_json")
                    or (result.get("b64_json") if isinstance(result, dict) else None)
                )
                if encoded:
                    if encoded.startswith("data:image/"):
                        encoded = encoded.split(",", 1)[-1]
                    image = Image.open(io.BytesIO(base64.b64decode(encoded)))
                elif isinstance(result, dict) and result.get("url"):
                    downloaded = await client.get(result["url"])
                    downloaded.raise_for_status()
                    image = Image.open(io.BytesIO(downloaded.content))
                else:
                    raise HTTPException(
                        status_code=502,
                        detail="Remote model returned no image",
                    )
            return image.convert("RGB")
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Remote image request failed: {exc}",
        ) from exc


async def generate_image(prompt: str, mode: str, config: dict) -> Image.Image:
    if mode == "remote":
        return await remote_image(prompt, config)
    return fallback_image(prompt)


@app.get("/", response_class=HTMLResponse)
def index():
    return """<!doctype html>
<html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>Dogzilla Eye</title>
<style>
:root{font-family:Georgia,serif;color:#eee;background:#111}body{margin:0;min-height:100vh;display:grid;place-items:center}main{width:min(680px,calc(100vw - 32px));display:grid;grid-template-columns:240px 1fr;gap:24px;align-items:center}#eye{width:240px;height:240px;border-radius:50%;background:#222;border:8px solid #aaa;object-fit:cover}form{display:grid;gap:12px}textarea{height:120px;padding:14px;font:18px Georgia;border:1px solid #777;background:#1b1b1b;color:#fff}input{box-sizing:border-box;width:100%;padding:10px;font:14px Georgia;border:1px solid #777;background:#1b1b1b;color:#fff}input[type=radio]{width:auto}#remote-fields{display:grid;gap:12px}.hidden{display:none!important}button{height:46px;border:0;background:#efefef;color:#111;font-weight:bold;cursor:pointer}#status{min-height:24px;color:#bbb}@media(max-width:600px){main{grid-template-columns:1fr;justify-items:center}textarea{width:calc(100vw - 64px)}}
</style></head><body><main><img id="eye" alt="Generated eye"><form><div><label><input type="radio" name="mode" value="local"> Local</label> <label><input type="radio" name="mode" value="remote" checked> Remote</label></div><textarea id="prompt" placeholder="Describe the eye...">A calm blue ocean eye with soft waves</textarea><input id="pi-url" placeholder="Pi display URL: http://192.168.1.248:8090"><div id="remote-fields"><input id="remote-url" placeholder="Remote image API URL"><input id="remote-model" placeholder="Remote model name (optional)"><input id="remote-key" type="password" placeholder="Remote API key (optional)"><input id="remote-timeout" type="number" value="90" placeholder="Remote timeout seconds"></div><button>Generate and display</button><div id="status"></div></form></main>
<script>
const form=document.querySelector('form'), prompt=document.querySelector('#prompt'), eye=document.querySelector('#eye'), status=document.querySelector('#status');
function setMode(){const local=document.querySelector('input[name=mode]:checked').value==='local';const fields=document.querySelector('#remote-fields');fields.classList.toggle('hidden',local);fields.querySelectorAll('input').forEach(input=>{input.disabled=local});}document.querySelectorAll('input[name=mode]').forEach(input=>input.addEventListener('change',setMode));setMode();
async function generate(){status.textContent='Generating...';const config={prompt:prompt.value,mode:document.querySelector('input[name=mode]:checked').value,pi_display_url:document.querySelector('#pi-url').value,remote_image_url:document.querySelector('#remote-url').value,remote_api_key:document.querySelector('#remote-key').value,remote_model:document.querySelector('#remote-model').value,remote_timeout:document.querySelector('#remote-timeout').value};const response=await fetch('/generate',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(config)});if(!response.ok){status.textContent=(await response.json()).detail||await response.text();return}const blob=await response.blob();eye.src=URL.createObjectURL(blob);status.textContent=response.headers.get('X-Dogzilla-Display')||'Generated';}
form.addEventListener('submit',event=>{event.preventDefault();generate()});
</script></body></html>"""


@app.post("/generate")
async def generate(payload: dict):
    prompt = str(payload.get("prompt", "")).strip()
    if not prompt:
        raise HTTPException(status_code=400, detail="Prompt is required")

    mode = str(payload.get("mode", DEFAULT_MODE)).lower()
    if mode not in ("local", "remote"):
        raise HTTPException(status_code=400, detail="Mode must be local or remote")

    generated_mode = mode
    try:
        image = circular_frame(await generate_image(prompt, mode, payload))
    except HTTPException as exc:
        if mode != "remote":
            raise
        print(f"Remote generation failed; using local fallback: {exc.detail}")
        image = circular_frame(fallback_image(prompt))
        generated_mode = "remote-fallback-local"
    output = io.BytesIO()
    image.save(output, format="PNG")
    png = output.getvalue()

    display_status = "Generated; display target not configured"
    display_url = str(payload.get("pi_display_url") or PI_DISPLAY_URL).rstrip("/")
    if display_url:
        try:
            async with httpx.AsyncClient(timeout=20.0) as client:
                response = await client.post(
                    f"{display_url}/display",
                    content=png,
                    headers={"Content-Type": "image/png"},
                )
                response.raise_for_status()
                display_status = "Sent to the dogzilla eye"
        except Exception as exc:
            display_status = f"Display unavailable: {exc}"
            print(f"Could not push to Pi display: {exc}")

    return Response(content=png, media_type="image/png", headers={
        "Content-Disposition": 'inline; filename="eye.png"',
        "X-Dogzilla-Display": display_status,
        "X-Dogzilla-Mode": generated_mode,
    })


@app.get("/health")
def health():
    return {
        "status": "ok",
        "default_mode": DEFAULT_MODE,
        "remote_configured": bool(REMOTE_IMAGE_URL),
        "pi": PI_DISPLAY_URL or None,
    }


def load_gif_frames(gif_path: Path) -> list[tuple[bytes, float]]:
    frames = []
    with Image.open(gif_path) as animation:
        for frame_index in range(getattr(animation, "n_frames", 1)):
            animation.seek(frame_index)
            duration = max(20, int(animation.info.get("duration", 80))) / 1000.0
            frame = circular_frame(animation.convert("RGB"))
            output = io.BytesIO()
            frame.save(output, format="PNG")
            frames.append((output.getvalue(), duration))
    return frames


async def play_wake_animation(
    frames: list[tuple[bytes, float]], display_url: str, stop: asyncio.Event
) -> None:
    async with httpx.AsyncClient(timeout=10.0) as client:
        while not stop.is_set():
            for frame_data, duration in frames:
                if stop.is_set():
                    return
                response = await client.post(
                    f"{display_url.rstrip('/')}/display",
                    content=frame_data,
                    headers={"Content-Type": "image/png"},
                )
                response.raise_for_status()
                try:
                    await asyncio.wait_for(stop.wait(), timeout=duration)
                except asyncio.TimeoutError:
                    pass


@app.post("/wake")
async def wake():
    global WAKE_ANIMATION_TASK, WAKE_ANIMATION_STOP

    if not PI_DISPLAY_URL:
        raise HTTPException(status_code=503, detail="PI_DISPLAY_URL is not configured")
    if not WAKE_GIF_PATH.is_file():
        raise HTTPException(status_code=503, detail=f"Wake GIF not found: {WAKE_GIF_PATH}")

    try:
        async with WAKE_ANIMATION_LOCK:
            if WAKE_ANIMATION_TASK is None or WAKE_ANIMATION_TASK.done():
                frames = load_gif_frames(WAKE_GIF_PATH)
                if not frames:
                    raise HTTPException(status_code=503, detail="Wake GIF has no frames")
                WAKE_ANIMATION_STOP = asyncio.Event()
                WAKE_ANIMATION_TASK = asyncio.create_task(
                    play_wake_animation(frames, PI_DISPLAY_URL, WAKE_ANIMATION_STOP)
                )
    except Exception as exc:
        if isinstance(exc, HTTPException):
            raise
        raise HTTPException(status_code=502, detail=f"Could not display wake animation: {exc}") from exc

    return {"status": "wake_animation_started"}


@app.post("/idle")
async def idle():
    global WAKE_ANIMATION_TASK, WAKE_ANIMATION_STOP

    async with WAKE_ANIMATION_LOCK:
        task = WAKE_ANIMATION_TASK
        if WAKE_ANIMATION_STOP is not None:
            WAKE_ANIMATION_STOP.set()
        try:
            if task is not None:
                await asyncio.shield(task)
        except httpx.HTTPError as exc:
            print(f"Wake display request failed: {exc}", flush=True)
        finally:
            WAKE_ANIMATION_TASK = None
            WAKE_ANIMATION_STOP = None

    return {"status": "wake_animation_stopped"}
