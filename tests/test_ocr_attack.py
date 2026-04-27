"""Tests for OCR noise (Vector 2) embedding."""

from __future__ import annotations

from pathlib import Path
import unittest

import numpy as np
import pikepdf

from pdf_obfuscator.noise_patterns import FftBandNoise, NoisePattern, get_noise_generator
from pdf_obfuscator.ocr_attack import NoiseEmbedMode, _text_region_mask, apply_ocr_noise

FIXTURE_PATH = Path(__file__).parent / "fixtures" / "sample.pdf"


def _count_image_xobjects(page: pikepdf.Page) -> int:
    resources = page.obj.get("/Resources", None)
    if resources is None:
        return 0
    xo = resources.get("/XObject", None)
    if xo is None:
        return 0
    n = 0
    for _key, val in xo.items():
        try:
            if val.get("/Subtype") == pikepdf.Name("/Image"):
                n += 1
        except (AttributeError, KeyError):
            continue
    return n


class OcrAttackTests(unittest.TestCase):
    """OCR overlay / noise generator tests."""

    def test_overlay_adds_one_image_per_page(self) -> None:
        """Overlay mode registers exactly one new image XObject per page."""
        with pikepdf.open(FIXTURE_PATH) as pdf:
            before = [_count_image_xobjects(p) for p in pdf.pages]
            apply_ocr_noise(
                pdf,
                mode=NoiseEmbedMode.OVERLAY,
                pattern=NoisePattern.FFT_BAND,
                strength=0.08,
                seed=99,
                dpi=72,
            )
            after = [_count_image_xobjects(p) for p in pdf.pages]
        for b, a in zip(before, after, strict=True):
            self.assertEqual(a, b + 1)

    def test_overlay_preserves_bt_et_from_original_stream(self) -> None:
        """Original marking operators remain in flattened content."""
        with pikepdf.open(FIXTURE_PATH) as pdf:
            original = pdf.pages[0].obj["/Contents"].read_bytes()
            self.assertIn(b"BT", original)
            apply_ocr_noise(
                pdf,
                mode=NoiseEmbedMode.OVERLAY,
                pattern=NoisePattern.FFT_BAND,
                seed=1,
                dpi=72,
            )
            merged = pdf.pages[0].obj["/Contents"].read_bytes()
        self.assertIn(b"BT", merged)

    def test_fft_band_noise_near_zero_spectral_dc(self) -> None:
        """Centered FFT-band tile has negligible DC in the frequency domain."""
        gen = get_noise_generator(NoisePattern.FFT_BAND)
        rng = np.random.default_rng(0)
        tile = gen.generate(64, 48, 0.1, rng).astype(np.float64)
        tile = tile - float(np.mean(tile))
        spec = np.fft.fft2(tile)
        dc = float(np.abs(spec[0, 0]))
        self.assertLess(dc, 1e-6)

    def test_fft_band_class_dc_after_centering(self) -> None:
        """FftBandNoise output is centered before uint8 quantization."""
        gen = FftBandNoise()
        rng = np.random.default_rng(42)
        raw = gen.generate(32, 32, 0.2, rng).astype(np.float64)
        self.assertLess(abs(float(np.mean(raw)) - 128.0), 2.0)

    def test_fft_stroke_generator_is_resolvable_and_centered(self) -> None:
        """fft-stroke is available and remains centered around mid-gray."""
        gen = get_noise_generator(NoisePattern.FFT_STROKE)
        rng = np.random.default_rng(7)
        tile = gen.generate(64, 64, 0.05, rng, dpi=300).astype(np.float64)
        self.assertEqual(tile.shape, (64, 64))
        self.assertLess(abs(float(np.mean(tile)) - 128.0), 2.0)

    def test_text_region_mask_targets_dark_components(self) -> None:
        """Mask should include dark text-like strokes and exclude plain background."""
        img = np.full((120, 220), 255, dtype=np.float32)
        img[30:34, 24:96] = 18
        img[70:74, 30:140] = 24
        mask = _text_region_mask(img, dpi=300)
        self.assertGreater(mask[30:34, 24:96].mean(), 0.5)
        self.assertLess(mask[:12, :12].mean(), 0.05)


if __name__ == "__main__":
    unittest.main()
