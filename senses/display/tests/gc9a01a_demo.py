#!/usr/bin/env python3
"""
GC9A01A 240x240 round display on a Raspberry Pi 4 using SPI1.

Wiring (BCM numbers):
    SCL -> GPIO11 (SPI0 SCLK)
    SDA -> GPIO10 (SPI0 MOSI)
    CS  -> GPIO8  (SPI0 CE0, driven by the kernel)
    DC  -> GPIO26
    RES -> GPIO13
    BLK -> GPIO12
    VCC -> 3.3 V, GND -> GND

Setup:
    1. Add to /boot/firmware/config.txt and reboot:
           dtoverlay=spi1-1cs,cs0_pin=16
       /dev/spidev1.0 should now exist.
    2. sudo apt install python3-spidev python3-gpiozero python3-lgpio \
                        python3-pil python3-numpy
    3. python3 gc9a01a_demo.py     (Ctrl+C to quit)
"""

import math
import time

import numpy as np
import spidev
from gpiozero import OutputDevice, PWMOutputDevice
from PIL import Image, ImageDraw, ImageFont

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


# -------------------------------------------------------------------- demo
def load_font(size):
    for path in (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ):
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            pass
    return ImageFont.load_default()


def hand(draw, cx, cy, angle_deg, length, width, colour):
    a = math.radians(angle_deg - 90)
    draw.line(
        [(cx, cy), (cx + length * math.cos(a), cy + length * math.sin(a))],
        fill=colour,
        width=width,
    )


def clock_frame(font_big, font_small):
    img = Image.new("RGB", (WIDTH, HEIGHT), (0, 0, 0))
    d = ImageDraw.Draw(img)
    cx, cy = WIDTH // 2, HEIGHT // 2

    d.ellipse((2, 2, WIDTH - 3, HEIGHT - 3), outline=(0, 120, 255), width=3)

    for i in range(60):
        a = math.radians(i * 6 - 90)
        inner = 100 if i % 5 == 0 else 108
        d.line(
            [
                (cx + inner * math.cos(a), cy + inner * math.sin(a)),
                (cx + 114 * math.cos(a), cy + 114 * math.sin(a)),
            ],
            fill=(255, 255, 255) if i % 5 == 0 else (90, 90, 90),
            width=3 if i % 5 == 0 else 1,
        )

    now = time.localtime()
    sec = now.tm_sec
    minute = now.tm_min + sec / 60
    hour = (now.tm_hour % 12) + minute / 60

    d.text((cx, cy - 45), time.strftime("%H:%M", now), font=font_big,
           fill=(255, 255, 255), anchor="mm")
    d.text((cx, cy + 45), time.strftime("%a %d %b", now), font=font_small,
           fill=(180, 180, 180), anchor="mm")

    hand(d, cx, cy, hour * 30, 55, 5, (255, 255, 255))
    hand(d, cx, cy, minute * 6, 85, 3, (200, 200, 200))
    hand(d, cx, cy, sec * 6, 95, 1, (255, 60, 60))
    d.ellipse((cx - 5, cy - 5, cx + 5, cy + 5), fill=(255, 60, 60))
    return img


def main():
    lcd = GC9A01A()
    try:
        lcd.set_brightness(BRIGHTNESS)

        # Colour test: should show red, green, blue, white in that order.
        for colour in ((255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 255)):
            lcd.clear(colour)
            time.sleep(0.8)

        font_big = load_font(38)
        font_small = load_font(18)
        while True:
            lcd.display(clock_frame(font_big, font_small))
            time.sleep(0.05)
    except KeyboardInterrupt:
        pass
    finally:
        lcd.clear()
        lcd.close()


if __name__ == "__main__":
    main()