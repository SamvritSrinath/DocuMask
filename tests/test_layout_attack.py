"""Tests for layout (Vector 1) artifacts."""

from __future__ import annotations

from pathlib import Path
import unittest

import pikepdf

from pdf_obfuscator.layout_attack import LayoutMode, apply_layout_artifacts
from pdf_obfuscator.obfuscator import _iter_font_dicts
from pdf_obfuscator.page_stream import flatten_page_contents

FIXTURE_PATH = Path(__file__).parent / "fixtures" / "sample.pdf"


class LayoutAttackTests(unittest.TestCase):
    """Layout artifact stream tests."""

    def test_apply_layout_artifacts_expected_counts(self) -> None:
        """Fixed seed and density yield predictable re / stroke counts."""
        density = 0.6
        n_sep = max(1, int(round(10 * density)))
        n_rect = max(1, int(round(8 * density)))
        with pikepdf.open(FIXTURE_PATH) as pdf:
            base = flatten_page_contents(pdf.pages[0])
            apply_layout_artifacts(
                pdf, mode=LayoutMode.BOTH, density=density, opacity=0.05, seed=12345
            )
            full = pdf.pages[0].obj["/Contents"].read_bytes()
        artifact = full[len(base) :].decode("latin-1", errors="replace")
        self.assertEqual(artifact.count("re f"), n_rect)
        self.assertEqual(artifact.count("l S"), n_sep)

    def test_font_dicts_unchanged_after_layout(self) -> None:
        """Layout path must not mutate font dictionaries."""
        with pikepdf.open(FIXTURE_PATH) as pdf:
            before = {
                k: (f.get("/ToUnicode").read_bytes() if f.get("/ToUnicode") else None)
                for k, f in _iter_font_dicts(pdf.pages[0])
            }
            apply_layout_artifacts(pdf, mode=LayoutMode.BOTH, seed=1)
            after = {
                k: (f.get("/ToUnicode").read_bytes() if f.get("/ToUnicode") else None)
                for k, f in _iter_font_dicts(pdf.pages[0])
            }
        self.assertEqual(before, after)


if __name__ == "__main__":
    unittest.main()
