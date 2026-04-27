"""Tests for PDF obfuscator package."""

from __future__ import annotations

from pathlib import Path
import tempfile
import unittest

import pikepdf

from pdf_obfuscator.obfuscator import (
    ObfuscationStrategy,
    _rewrite_tounicode_cmap,
    obfuscate,
)
from pdf_obfuscator.validator import ValidationReport, validate


FIXTURE_PATH = Path(__file__).parent / "fixtures" / "sample.pdf"


class ObfuscatorTests(unittest.TestCase):
    """Core package tests."""

    def test_rewrite_tounicode_cmap_replaces_ascii_targets(self) -> None:
        """CMap rewrite should replace ASCII destination codepoints."""
        cmap = (
            b"/CIDInit /ProcSet findresource begin\n"
            b"1 begincodespacerange\n<00> <FF>\nendcodespacerange\n"
            b"2 beginbfchar\n<41> <0061>\n<42> <0031>\nendbfchar\nend\n"
        )
        rewritten = _rewrite_tounicode_cmap(cmap)
        self.assertIn(b"<0430>", rewritten)  # a -> Cyrillic a
        self.assertIn(b"<D835DFE3>", rewritten)  # 1 -> math sans digit one

    def test_obfuscate_returns_new_pdf_and_injects_payload(self) -> None:
        """Obfuscation should return clone and preserve readable structure."""
        with pikepdf.open(FIXTURE_PATH) as input_pdf:
            output_pdf = obfuscate(
                input_pdf,
                strategy=ObfuscationStrategy.INJECTION,
                payload="TokenProbe",
                include_default_glitch_tokens=False,
            )
            self.assertIsNot(input_pdf, output_pdf)

            page = output_pdf.pages[0]
            contents = page.obj["/Contents"].read_bytes()
            self.assertIn(b"TokenProbe", contents)
            self.assertIn(b" 0 Tf", contents)

    def test_validate_returns_report_shape(self) -> None:
        """Validation should return expected report fields."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            output_path = Path(tmp_dir) / "out.pdf"
            with pikepdf.open(FIXTURE_PATH) as input_pdf:
                obfuscated_pdf = obfuscate(
                    input_pdf,
                    strategy=ObfuscationStrategy.BOTH,
                    payload="ValidateProbe",
                    include_default_glitch_tokens=True,
                )
                obfuscated_pdf.save(output_path)

            report = validate(FIXTURE_PATH, output_path)
            self.assertIsInstance(report, ValidationReport)
            self.assertIsInstance(report.extraction_corrupted, bool)
            self.assertIsInstance(report.edit_distance, int)
            self.assertIsInstance(report.ssim_score, float)
            self.assertIsInstance(report.structural_valid, bool)


if __name__ == "__main__":
    unittest.main()
