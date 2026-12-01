#!/usr/bin/env python3
"""
GC9A01A 240x240 round display on a Raspberry Pi 4 using SPI0.

Wiring (BCM numbers):
    SCL -> GPIO11 (SPI0 SCLK)
    SDA -> GPIO10 (SPI0 MOSI)
    CS  -> GPIO8 (SPI0 CE0)
    DC  -> GPIO26
    RES -> GPIO13
    BLK -> GPIO12
    VCC -> 3.3 V, GND -> GND

Setup:
    1. Enable SPI in raspi-config or /boot/firmware/config.txt.
       /dev/spidev0.0 should exist.
    2. sudo apt install python3-spidev python3-gpiozero python3-lgpio \
                        python3-pil python3-numpy
    3. python3 gc9a01a_demo.py     (Ctrl+C to quit)
"""

import io
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import threading

import numpy as np
import spidev
from gpiozero import OutputDevice, PWMOutputDevice
from PIL import Image, ImageDraw

# ---------------------------------------------------------------- settings
PIN_DC = 26
PIN_RST = 13
PIN_BLK = 12

SPI_BUS = 0
SPI_DEVICE = 0
SPI_SPEED_HZ = 24_000_000  # lower to 10_000_000 if you see glitches

WIDTH = 240
HEIGHT = 240
ROTATION = 0        # 0, 90, 180 or 270
BRIGHTNESS = 1.0    # 0.0 - 1.0

# MADCTL values (0x08 = BGR order). If red and blue look swapped,
# change 0x08 to 0x00 in every entry.
MADCTL = {0: 0x48, 90: 0x28, 180: 0x88, 270: 0xE8}

# Standard GC9A01A init sequence: (command, [data bytes])
INIT_SEQUENCE = [
    (0xEF, []),
    (0xEB, [0x14]),
    (0xFE, []),
    (0xEF, []),
    (0xEB, [0x14]),
    (0x84, [0x40]),
    (0x85, [0xFF]),
    (0x86, [0xFF]),
    (0x87, [0xFF]),
    (0x88, [0x0A]),
    (0x89, [0x21]),
    (0x8A, [0x00]),
    (0x8B, [0x80]),
    (0x8C, [0x01]),
    (0x8D, [0x01]),
    (0x8E, [0xFF]),
    (0x8F, [0xFF]),
    (0xB6, [0x00, 0x00]),
    (0x3A, [0x05]),  # 16-bit RGB565
    (0x90, [0x08, 0x08, 0x08, 0x08]),
    (0xBD, [0x06]),
    (0xBC, [0x00]),
    (0xFF, [0x60, 0x01, 0x04]),
    (0xC3, [0x13]),
    (0xC4, [0x13]),
    (0xC9, [0x22]),
    (0xBE, [0x11]),
    (0xE1, [0x10, 0x0E]),
    (0xDF, [0x21, 0x0C, 0x02]),
    (0xF0, [0x45, 0x09, 0x08, 0x08, 0x26, 0x2A]),
    (0xF1, [0x43, 0x70, 0x72, 0x36, 0x37, 0x6F]),
    (0xF2, [0x45, 0x09, 0x08, 0x08, 0x26, 0x2A]),
    (0xF3, [0x43, 0x70, 0x72, 0x36, 0x37, 0x6F]),
    (0xED, [0x1B, 0x0B]),
    (0xAE, [0x77]),
    (0xCD, [0x63]),
    (0x70, [0x07, 0x07, 0x04, 0x0E, 0x0F, 0x09, 0x07, 0x08, 0x03]),
    (0xE8, [0x34]),
    (0x62, [0x18, 0x0D, 0x71, 0xED, 0x70, 0x70, 0x18, 0x0F, 0x71, 0xEF, 0x70, 0x70]),
    (0x63, [0x18, 0x11, 0x71, 0xF1, 0x70, 0x70, 0x18, 0x13, 0x71, 0xF3, 0x70, 0x70]),
    (0x64, [0x28, 0x29, 0xF1, 0x01, 0xF1, 0x00, 0x07]),
    (0x66, [0x3C, 0x00, 0xCD, 0x67, 0x45, 0x45, 0x10, 0x00, 0x00, 0x00]),
    (0x67, [0x00, 0x3C, 0x00, 0x00, 0x00, 0x01, 0x54, 0x10, 0x32, 0x98]),
    (0x74, [0x10, 0x85, 0x80, 0x00, 0x00, 0x4E, 0x00]),
    (0x98, [0x3E, 0x07]),
    (0x35, []),  # tearing effect line on
    (0x21, []),  # display inversion on (needed for correct colours on this panel)
]


# ------------------------------------------------------------------ driver
class GC9A01A:
    def __init__(self):
        self.dc = OutputDevice(PIN_DC, initial_value=False)
        self.rst = OutputDevice(PIN_RST, initial_value=True)
        self.blk = PWMOutputDevice(PIN_BLK, initial_value=0, frequency=1000)

        self.spi = spidev.SpiDev()
        self.spi.open(SPI_BUS, SPI_DEVICE)
        self.spi.max_speed_hz = SPI_SPEED_HZ
        self.spi.mode = 0

        self._reset()
        self._init_panel()

    # -- low level
    def _command(self, cmd, data=()):
        self.dc.off()
        self.spi.writebytes([cmd])
        if data:
            self._write_data(bytes(data))

    def _write_data(self, data):
        self.dc.on()
        view = memoryview(data)
        for i in range(0, len(view), 4096):
            chunk = bytes(view[i:i + 4096])
            if hasattr(self.spi, "writebytes2"):
                self.spi.writebytes2(chunk)
            else:
                self.spi.writebytes(list(chunk))

    def _reset(self):
        self.rst.on()
        time.sleep(0.01)
        self.rst.off()
        time.sleep(0.01)
        self.rst.on()
        time.sleep(0.12)

    def _init_panel(self):
        for cmd, data in INIT_SEQUENCE:
            self._command(cmd, data)
        self._command(0x36, [MADCTL[ROTATION]])
        self._command(0x11)  # sleep out
        time.sleep(0.12)
        self._command(0x29)  # display on
        time.sleep(0.02)

    # -- public API
    def set_brightness(self, value):
        self.blk.value = max(0.0, min(1.0, value))

    def display(self, image):
        """Send a PIL image (resized to 240x240 if needed) to the screen."""
        if image.size != (WIDTH, HEIGHT):
            image = image.resize((WIDTH, HEIGHT))
        arr = np.asarray(image.convert("RGB"), dtype=np.uint16)
        rgb565 = (
            ((arr[..., 0] & 0xF8) << 8)
            | ((arr[..., 1] & 0xFC) << 3)
            | (arr[..., 2] >> 3)
        )
        data = rgb565.astype(">u2").tobytes()

        self._command(0x2A, [0, 0, (WIDTH - 1) >> 8, (WIDTH - 1) & 0xFF])
        self._command(0x2B, [0, 0, (HEIGHT - 1) >> 8, (HEIGHT - 1) & 0xFF])
        self._command(0x2C)
        self._write_data(data)

    def clear(self, colour=(0, 0, 0)):
        self.display(Image.new("RGB", (WIDTH, HEIGHT), colour))

    def close(self):
        self.set_brightness(0)
        self.spi.close()
        self.dc.close()
        self.rst.close()
        self.blk.close()


class AnimationPlayer:
    def __init__(self, display):
        self.display = display
        self.condition = threading.Condition()
        self.frames = ()
        self.generation = 0
        self.closed = False
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def replace(self, frames):
        frames = tuple(frames)
        if not frames:
            raise ValueError("Animation has no frames")
        with self.condition:
            self.frames = frames
            self.generation += 1
            self.condition.notify_all()

    def close(self):
        with self.condition:
            self.closed = True
            self.condition.notify_all()
        self.thread.join()

    def run(self):
        while True:
            with self.condition:
                self.condition.wait_for(lambda: self.closed or self.frames)
                if self.closed:
                    return
                frames = self.frames
                generation = self.generation
            for frame, duration in frames:
                with self.condition:
                    if self.closed:
                        return
                    if generation != self.generation:
                        break
                    started = time.monotonic()
                    try:
                        self.display.display(frame)
                    except Exception as exc:
                        print("Could not render display frame: {}".format(exc), flush=True)
                        self.frames = ()
                        break
                    remaining = max(0, duration - (time.monotonic() - started))
                    self.condition.wait_for(
                        lambda: self.closed or generation != self.generation,
                        timeout=remaining if len(frames) > 1 else None,
                    )


lcd = None
player = None

DISPLAY_LOCK = threading.Lock()

class DisplayHandler(BaseHTTPRequestHandler):
    def send_json(self, body):
        try:
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True

    def do_GET(self):
        if self.path == "/health":
            self.send_json(b'{"status":"ok"}')
            return
        self.send_error(404)

    def do_POST(self):
        if self.path != "/display":
            self.send_error(404)
            return

        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0:
            self.send_error(400, "Missing image body")
            return

        try:
            with DISPLAY_LOCK:
                with Image.open(io.BytesIO(self.rfile.read(length))) as image:
                    frames = []
                    for frame_index in range(getattr(image, "n_frames", 1)):
                        image.seek(frame_index)
                        duration = max(20, int(image.info.get("duration", 80))) / 1000.0
                        frames.append((circular_frame(image.convert("RGB")), duration))
                player.replace(frames)
        except Exception as exc:
            self.send_error(400, str(exc))
            return

        self.send_json(b'{"status":"displayed"}')

    def log_message(self, fmt, *args):
        print("%s - %s" % (self.address_string(), fmt % args))


def circular_frame(image):
    image = image.resize((WIDTH, HEIGHT), Image.Resampling.LANCZOS).convert("RGB")
    mask = Image.new("L", (WIDTH, HEIGHT), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, WIDTH - 1, HEIGHT - 1), fill=255)
    return Image.composite(image, Image.new("RGB", (WIDTH, HEIGHT), (0, 0, 0)), mask)


def main():
    global lcd, player
    lcd = GC9A01A()
    lcd.set_brightness(BRIGHTNESS)
    lcd.clear()
    player = AnimationPlayer(lcd)

    server = ThreadingHTTPServer(("0.0.0.0", 8090), DisplayHandler)
    print("Dogzilla eye display listening on port 8090", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        player.close()
        lcd.clear()
        lcd.close()


if __name__ == "__main__":
    main()