"""Image proxy for a 240x240 round display (GC9A01-style).

Run:  POLLINATIONS_API_KEY=sk_... ROBOT_TOKEN=secret uvicorn server:app --host 0.0.0.0 --port 8000
Call: GET /image?prompt=cute+cartoon+dog&size=240&fmt=png
      Header: X-Robot-Token: secret   (or ?token=secret)

The response is ALWAYS exactly size x size, regardless of what the upstream returns.
"""
import hashlib
import io
import os
import struct
from pathlib import Path

import requests
from fastapi import FastAPI, Header, HTTPException, Query
from fastapi.responses import Response
from PIL import Image, ImageDraw

MAX_SIZE = 240            # display resolution: hard cap
MIN_SIZE = 16
MAX_PROMPT_LEN = 300
MAX_BYTES = 200_000       # reject/shrink anything bigger than this (png/jpeg)
UPSTREAM = "https://gen.pollinations.ai/image/"
CACHE_DIR = Path(os.environ.get("CACHE_DIR", "cache"))
CACHE_DIR.mkdir(exist_ok=True)

API_KEY = os.environ.get("POLLINATIONS_API_KEY", "")
ROBOT_TOKEN = os.environ.get("ROBOT_TOKEN", "")

app = FastAPI()


def fetch_upstream(prompt: str, size: int) -> bytes:
    """Ask Pollinations for an image. Size params are a hint; we resize anyway."""
    headers = {"Authorization": f"Bearer {API_KEY}"} if API_KEY else {}
    r = requests.get(
        UPSTREAM + requests.utils.quote(prompt, safe=""),
        params={"model": "flux", "width": size, "height": size},
        headers=headers,
        timeout=90,
    )
    r.raise_for_status()
    return r.content


def fit_square(img: Image.Image, size: int) -> Image.Image:
    """Center-crop to square, then resize to exactly size x size."""
    img = img.convert("RGB")
    w, h = img.size
    side = min(w, h)
    left, top = (w - side) // 2, (h - side) // 2
    img = img.crop((left, top, left + side, top + side))
    return img.resize((size, size), Image.LANCZOS)


def apply_circle(img: Image.Image) -> Image.Image:
    size = img.size[0]
    # Draw mask at 4x and downsample for smooth edges
    big = Image.new("L", (size * 4, size * 4), 0)
    ImageDraw.Draw(big).ellipse((0, 0, size * 4 - 1, size * 4 - 1), fill=255)
    mask = big.resize((size, size), Image.LANCZOS)
    out = Image.new("RGB", (size, size), (0, 0, 0))
    out.paste(img, (0, 0), mask)
    return out


def to_rgb565(img: Image.Image) -> bytes:
    """Raw big-endian RGB565, size*size*2 bytes (what GC9A01 drivers expect)."""
    px = img.convert("RGB").tobytes()
    out = bytearray()
    for i in range(0, len(px), 3):
        r, g, b = px[i], px[i + 1], px[i + 2]
        out += struct.pack(">H", ((r & 0xF8) << 8) | ((g & 0xFC) << 3) | (b >> 3))
    return bytes(out)


def encode(img: Image.Image, fmt: str) -> tuple[bytes, str]:
    if fmt == "rgb565":
        return to_rgb565(img), "application/octet-stream"
    buf = io.BytesIO()
    if fmt == "jpeg":
        for q in (85, 70, 55, 40):
            buf.seek(0), buf.truncate()
            img.save(buf, "JPEG", quality=q, optimize=True)
            if buf.tell() <= MAX_BYTES:
                break
        return buf.getvalue(), "image/jpeg"
    img.save(buf, "PNG", optimize=True)
    if buf.tell() > MAX_BYTES:  # fall back to palette PNG
        buf = io.BytesIO()
        img.quantize(colors=128).save(buf, "PNG", optimize=True)
    return buf.getvalue(), "image/png"


def render(prompt: str, size: int, fmt: str, circle: bool) -> tuple[bytes, str]:
    key = hashlib.sha256(f"{prompt}|{size}|{fmt}|{circle}".encode()).hexdigest()
    cached = CACHE_DIR / f"{key}.bin"
    ctype = {"png": "image/png", "jpeg": "image/jpeg", "rgb565": "application/octet-stream"}[fmt]
    if cached.exists():
        return cached.read_bytes(), ctype
    raw = fetch_upstream(prompt, size)
    img = fit_square(Image.open(io.BytesIO(raw)), size)
    if circle:
        img = apply_circle(img)
    data, ctype = encode(img, fmt)
    cached.write_bytes(data)
    return data, ctype


@app.get("/image")
def image(
    prompt: str = Query(..., min_length=1, max_length=MAX_PROMPT_LEN),
    size: int = Query(MAX_SIZE, ge=MIN_SIZE, le=MAX_SIZE),   # >240 -> 422 error
    fmt: str = Query("png", pattern="^(png|jpeg|rgb565)$"),
    circle: bool = True,
    token: str = "",
    x_robot_token: str = Header(""),
):
    if ROBOT_TOKEN and ROBOT_TOKEN not in (token, x_robot_token):
        raise HTTPException(401, "bad token")
    try:
        data, ctype = render(prompt, size, fmt, circle)
    except requests.RequestException as e:
        raise HTTPException(502, f"upstream error: {e}")
    except OSError:
        raise HTTPException(502, "upstream did not return a valid image")
    return Response(data, media_type=ctype, headers={"X-Image-Size": f"{size}x{size}"})