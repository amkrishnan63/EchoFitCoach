# pi/led/ws2812_ring.py
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Tuple

RGB = Tuple[int, int, int]


@dataclass
class WS2812Config:
    # Typical Raspberry Pi NeoPixel config:
    # - GPIO18 (PWM0) is the most common / recommended output pin.
    led_count: int = 16
    gpio_pin: int = 18
    freq_hz: int = 800_000
    dma: int = 10
    invert: bool = False
    brightness: int = 96  # 0..255
    channel: int = 0


class WS2812Ring:
    """
    Minimal WS2812/NeoPixel driver wrapper (optional dependency).

    Uses `rpi_ws281x` if installed. If not installed (or not on Pi hardware),
    this becomes a safe no-op so the rest of the app can still run.
    """

    def __init__(self, config: Optional[WS2812Config] = None):
        self.config = config or WS2812Config()
        self._strip = None
        self._enabled = False
        self._is_on = False

        try:
            from rpi_ws281x import PixelStrip, Color  # type: ignore
            self._PixelStrip = PixelStrip
            self._Color = Color
            self._enabled = True
        except Exception as e:
            print(f"[pi][led] rpi_ws281x not available -> LED disabled ({e})")
            self._enabled = False

        if self._enabled:
            try:
                self._strip = self._PixelStrip(
                    self.config.led_count,
                    self.config.gpio_pin,
                    self.config.freq_hz,
                    self.config.dma,
                    self.config.invert,
                    self.config.brightness,
                    self.config.channel,
                )
                self._strip.begin()
                self.off()
                print("[pi][led] WS2812Ring initialized.")
            except Exception as e:
                print(f"[pi][led] Failed to init LED strip -> disabled ({e})")
                self._strip = None
                self._enabled = False

    @property
    def enabled(self) -> bool:
        return bool(self._enabled and self._strip is not None)

    def _fill(self, rgb: RGB) -> None:
        if not self.enabled:
            return
        r, g, b = rgb
        c = self._Color(int(r) & 0xFF, int(g) & 0xFF, int(b) & 0xFF)
        for i in range(self.config.led_count):
            self._strip.setPixelColor(i, c)
        self._strip.show()

    def on(self, rgb: RGB = (255, 0, 0)) -> None:
        """Turn all LEDs on to a solid color (default red)."""
        self._fill(rgb)
        self._is_on = True

    def off(self) -> None:
        """Turn all LEDs off."""
        self._fill((0, 0, 0))
        self._is_on = False

    def set(self, on: bool, rgb: RGB = (255, 0, 0)) -> None:
        """Convenience: set on/off without re-sending if state unchanged."""
        if not self.enabled:
            return
        if on and not self._is_on:
            self.on(rgb)
        elif (not on) and self._is_on:
            self.off()

