"""Phase-A handcrafted FFT noise tiles for OCR robustness attacks."""

from __future__ import annotations

from enum import Enum
from typing import Protocol, runtime_checkable

import numpy as np


@runtime_checkable
class NoiseGenerator(Protocol):
    """Pluggable noise generator (Phase B surrogate-gradient implementations slot in here)."""

    def generate(
        self,
        width: int,
        height: int,
        strength: float,
        rng: np.random.Generator,
        dpi: int = 200,
    ) -> np.ndarray:
        """Return uint8 grayscale array shape (height, width)."""
        ...


class NoisePattern(str, Enum):
    """Built-in handcrafted noise patterns."""

    FFT_BAND = "fft-band"
    FFT_RADIAL = "fft-radial"
    FFT_CHECKER = "fft-checker"
    FFT_STROKE = "fft-stroke"


def _normalize_to_uint8(tile: np.ndarray, strength: float) -> np.ndarray:
    """Scale floating tile to uint8 centered at 128."""
    if tile.size == 0:
        return tile.astype(np.uint8)
    t = tile.astype(np.float64)
    t -= float(np.mean(t))
    std = float(np.std(t)) or 1.0
    t = t / std * (127.5 * float(np.clip(strength, 0.0, 1.0)))
    t = np.clip(np.round(128.0 + t), 0.0, 255.0)
    return t.astype(np.uint8)


class FftBandNoise:
    """Mid/high-frequency energy with random phase; DC removed."""

    def generate(
        self,
        width: int,
        height: int,
        strength: float,
        rng: np.random.Generator,
        dpi: int = 200,
    ) -> np.ndarray:
        h, w = max(height, 1), max(width, 1)
        spec = np.zeros((h, w), dtype=np.complex128)
        cy, cx = h // 2, w // 2
        yy, xx = np.ogrid[:h, :w]
        dist = np.sqrt((yy - cy) ** 2 + (xx - cx) ** 2)
        r_lo = min(h, w) * 0.05
        r_hi = min(h, w) * 0.45
        ring = (dist >= r_lo) & (dist <= r_hi)
        phases = rng.uniform(0, 2 * np.pi, size=(h, w))
        spec[ring] = np.exp(1j * phases[ring]) * (rng.random(ring.sum()) * 0.5 + 0.5)
        tile = np.real(np.fft.ifft2(np.fft.ifftshift(spec)))
        return _normalize_to_uint8(tile, strength)


class FftRadialNoise:
    """Radial band emphasis in frequency domain."""

    def generate(
        self,
        width: int,
        height: int,
        strength: float,
        rng: np.random.Generator,
        dpi: int = 200,
    ) -> np.ndarray:
        h, w = max(height, 1), max(width, 1)
        spec = np.zeros((h, w), dtype=np.complex128)
        cy, cx = h / 2.0 - 0.5, w / 2.0 - 0.5
        yy, xx = np.indices((h, w))
        dist = np.sqrt((yy - cy) ** 2 + (xx - cx) ** 2)
        d_max = float(np.hypot(cy, cx)) or 1.0
        norm_d = dist / d_max
        band = (norm_d >= 0.15) & (norm_d <= 0.55)
        taper = np.sin((norm_d - 0.15) / 0.4 * np.pi) ** 2
        taper = np.where(band, taper, 0.0)
        phases = rng.uniform(0, 2 * np.pi, size=(h, w))
        amp = 0.3 + 0.7 * rng.random((h, w))
        spec = (taper * amp * np.exp(1j * phases)).astype(np.complex128)
        tile = np.real(np.fft.ifft2(np.fft.ifftshift(spec)))
        return _normalize_to_uint8(tile, strength)


class FftCheckerNoise:
    """High-frequency checker patches at random tile positions."""

    def generate(
        self,
        width: int,
        height: int,
        strength: float,
        rng: np.random.Generator,
        dpi: int = 200,
    ) -> np.ndarray:
        h, w = max(height, 1), max(width, 1)
        tile = np.zeros((h, w), dtype=np.float64)
        period = max(2, min(h, w) // 48 + 2)
        n_patches = max(3, (h * w) // (period * period * 80))
        for _ in range(n_patches):
            ph = rng.integers(4, max(h // 4, 5))
            pw = rng.integers(4, max(w // 4, 5))
            y0 = rng.integers(0, max(1, h - ph))
            x0 = rng.integers(0, max(1, w - pw))
            yy, xx = np.mgrid[y0 : y0 + ph, x0 : x0 + pw]
            patch = np.where(((xx + yy) // period) % 2 == 0, 1.0, -1.0)
            tile[y0 : y0 + ph, x0 : x0 + pw] += patch * (0.15 + 0.25 * rng.random())
        return _normalize_to_uint8(tile, strength)


class FftStrokeNoise:
    """Narrow-band FFT noise tuned to typical text-stroke frequencies."""

    def generate(
        self,
        width: int,
        height: int,
        strength: float,
        rng: np.random.Generator,
        dpi: int = 200,
    ) -> np.ndarray:
        h, w = max(height, 1), max(width, 1)
        spec = np.zeros((h, w), dtype=np.complex128)
        cy, cx = h / 2.0 - 0.5, w / 2.0 - 0.5
        yy, xx = np.indices((h, w))
        dist = np.sqrt((yy - cy) ** 2 + (xx - cx) ** 2)
        d_max = float(np.hypot(cy, cx)) or 1.0
        norm_d = dist / d_max

        # At 300 DPI, common body-text stroke widths are ~2-4 px. We scale this
        # with DPI to keep a narrow frequency band around stroke-scale edges.
        scale = max(float(dpi), 1.0) / 300.0
        stroke_px_min = max(1.5, 2.0 * scale)
        stroke_px_max = max(stroke_px_min + 0.25, 4.0 * scale)
        # Approximate normalized radial frequency from spatial period (px).
        r_lo = np.clip(1.0 / stroke_px_max, 0.02, 0.45)
        r_hi = np.clip(1.0 / stroke_px_min, r_lo + 0.01, 0.70)
        band = (norm_d >= r_lo) & (norm_d <= r_hi)
        taper = np.sin(np.clip((norm_d - r_lo) / max(r_hi - r_lo, 1e-6), 0.0, 1.0) * np.pi) ** 2
        taper = np.where(band, taper, 0.0)

        phases = rng.uniform(0, 2 * np.pi, size=(h, w))
        amp = 0.4 + 0.6 * rng.random((h, w))
        spec = (taper * amp * np.exp(1j * phases)).astype(np.complex128)
        tile = np.real(np.fft.ifft2(np.fft.ifftshift(spec)))
        return _normalize_to_uint8(tile, strength)


def get_noise_generator(pattern: NoisePattern | str) -> NoiseGenerator:
    """Resolve pattern enum or string to generator instance."""
    if isinstance(pattern, NoisePattern):
        p = pattern
    else:
        key = pattern.lower().replace("_", "-")
        p = NoisePattern(key)
    if p is NoisePattern.FFT_BAND:
        return FftBandNoise()
    if p is NoisePattern.FFT_RADIAL:
        return FftRadialNoise()
    if p is NoisePattern.FFT_CHECKER:
        return FftCheckerNoise()
    if p is NoisePattern.FFT_STROKE:
        return FftStrokeNoise()
    raise ValueError(f"Unknown noise pattern: {p!r}")


def fft_dc_component(tile: np.ndarray) -> complex:
    """Complex DC bin of 2D FFT (for tests)."""
    spec = np.fft.fftshift(np.fft.fft2(tile.astype(np.float64)))
    cy, cx = tile.shape[0] // 2, tile.shape[1] // 2
    return complex(spec[cy, cx])
