"""Tests for PDF obfuscator package."""

from __future__ import annotations

from pathlib import Path
import tempfile
import unittest

import pikepdf

import pdfplumber

from pdf_obfuscator.obfuscator import (
    ObfuscationStrategy,
    _rewrite_tounicode_cmap,
    obfuscate,
    resolve_obfuscation_strategies,
)
from pdf_obfuscator.validator import ValidationReport, validate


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
            self.assertIsInstance(report.ssim_floor, float)
            self.assertIsInstance(report.ssim_within_bound, bool)
            self.assertEqual(report.ssim_floor, 0.95)

    def test_resolve_all_expands_four_flags(self) -> None:
        """ALL strategy expands to homoglyph, injection, layout, noise."""
        r = resolve_obfuscation_strategies(ObfuscationStrategy.ALL)
        self.assertEqual(
            r,
            frozenset(
                {
                    ObfuscationStrategy.HOMOGLYPH,
                    ObfuscationStrategy.INJECTION,
                    ObfuscationStrategy.LAYOUT,
                    ObfuscationStrategy.NOISE,
                }
            ),
        )

    def test_obfuscate_all_strategies_adds_noise_image_and_changes_text(self) -> None:
        """Composition ALL yields image XObjects and different pdfplumber text."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            output_path = Path(tmp_dir) / "all.pdf"
            with pikepdf.open(FIXTURE_PATH) as input_pdf:
                out = obfuscate(
                    input_pdf,
                    strategies=[ObfuscationStrategy.ALL],
                    payload="Probe",
                    include_default_glitch_tokens=False,
                    seed=11,
                    noise_dpi=72,
                )
                out.save(output_path)
            with pikepdf.open(output_path) as pdf:
                self.assertGreater(_count_image_xobjects(pdf.pages[0]), 0)
            with pdfplumber.open(FIXTURE_PATH) as a, pdfplumber.open(output_path) as b:
                t0 = "\n".join(p.extract_text() or "" for p in a.pages)
                t1 = "\n".join(p.extract_text() or "" for p in b.pages)
            self.assertNotEqual(t0, t1)


if __name__ == "__main__":
    unittest.main()
