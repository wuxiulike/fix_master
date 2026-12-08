from unittest import TestCase

from sh1106 import DC, HEIGHT, RST, SH1106, WIDTH, image_to_pages


class FakePixels:
    def __init__(self, black):
        self.black = black

    def __getitem__(self, point):
        return 0 if point in self.black else 255


class FakeImage:
    def __init__(self, black=(), size=(128, 64)):
        self.black = set(black)
        self.size = size

    def convert(self, mode):
        if mode != "1":
            raise AssertionError(mode)
        return self

    def load(self):
        return FakePixels(self.black)


class FakeGPIO:
    def __init__(self):
        self.calls = []

    def setup_output(self, pin, initial):
        self.calls.append(("setup", pin, initial))

    def write(self, pin, value):
        self.calls.append(("write", pin, value))


class FakeSPI:
    def __init__(self):
        self.transfers = []

    def xfer2(self, values):
        self.transfers.append(bytes(values))


class SH1106Tests(TestCase):
    def test_image_to_pages_maps_corner_pixels(self):
        payload = image_to_pages(FakeImage({(0, 0), (127, 63)}))
        self.assertEqual(len(payload), WIDTH * HEIGHT // 8)
        self.assertEqual(payload[0], 0x01)
        self.assertEqual(payload[-1], 0x80)

    def test_initialize_claims_dc24_rst25_and_turns_panel_on(self):
        spi = FakeSPI()
        gpio = FakeGPIO()
        display = SH1106(spi, gpio, sleep=lambda _seconds: None)
        display.initialize()
        self.assertEqual(gpio.calls[:2], [("setup", DC, 0), ("setup", RST, 1)])
        self.assertEqual(gpio.calls[-1], ("write", DC, 0))
        self.assertEqual(spi.transfers[0], bytes([0xAE]))
        self.assertEqual(spi.transfers[-1], bytes([0xAF]))

    def test_display_writes_eight_pages_with_column_offset_two(self):
        spi = FakeSPI()
        display = SH1106(spi, FakeGPIO(), sleep=lambda _seconds: None)
        display.display(FakeImage())
        commands = [transfer for transfer in spi.transfers if len(transfer) == 1]
        for page in range(8):
            self.assertIn(bytes([0xB0 + page]), commands)
        self.assertEqual(sum(len(item) == 128 for item in spi.transfers), 8)

    def test_display_rejects_wrong_image_size(self):
        display = SH1106(FakeSPI(), FakeGPIO(), sleep=lambda _seconds: None)
        with self.assertRaisesRegex(ValueError, "128x64"):
            display.display(FakeImage(size=(10, 10)))

    def test_close_sends_display_off(self):
        spi = FakeSPI()
        SH1106(spi, FakeGPIO(), sleep=lambda _seconds: None).close()
        self.assertEqual(spi.transfers, [bytes([0xAE])])
