from __future__ import annotations

import time
from typing import Any, Callable

WIDTH = 128
HEIGHT = 64
DC = 24
RST = 25

_INIT_COMMANDS = (
    0xAE,
    0x02,
    0x10,
    0x40,
    0x81,
    0xA0,
    0xC0,
    0xA6,
    0xA8,
    0x3F,
    0xD3,
    0x00,
    0xD5,
    0x80,
    0xD9,
    0xF1,
    0xDA,
    0x12,
    0xDB,
    0x40,
    0x20,
    0x02,
    0xA4,
    0xA6,
)


def image_to_pages(image: Any) -> bytes:
    if image.size != (WIDTH, HEIGHT):
        raise ValueError("图像必须是 128x64")
    pixels = image.convert("1").load()
    payload = bytearray(WIDTH * HEIGHT // 8)
    for y in range(HEIGHT):
        for x in range(WIDTH):
            if pixels[x, y] == 0:
                payload[x + (y // 8) * WIDTH] |= 1 << (y % 8)
    return bytes(payload)


class SH1106:
    def __init__(self, spi: Any, gpio: Any, sleep: Callable[[float], None] = time.sleep):
        self.spi = spi
        self.gpio = gpio
        self.sleep = sleep

    def _command(self, command: int) -> None:
        self.gpio.write(DC, 0)
        self.spi.xfer2([command])

    def _data(self, payload: bytes) -> None:
        self.gpio.write(DC, 1)
        self.spi.xfer2(list(payload))

    def initialize(self) -> None:
        self.gpio.setup_output(DC, 0)
        self.gpio.setup_output(RST, 1)
        self.gpio.write(RST, 1)
        self.sleep(0.1)
        self.gpio.write(RST, 0)
        self.sleep(0.1)
        self.gpio.write(RST, 1)
        self.sleep(0.1)
        for command in _INIT_COMMANDS:
            self._command(command)
        self.sleep(0.1)
        self._command(0xAF)

    def display(self, image: Any) -> None:
        payload = image_to_pages(image)
        for page in range(8):
            self._command(0xB0 + page)
            self._command(0x02)
            self._command(0x10)
            start = page * WIDTH
            self._data(payload[start : start + WIDTH])

    def close(self) -> None:
        self._command(0xAE)
