"""Tests for CLI default behavior and compatibility flags."""

from __future__ import annotations

from pathlib import Path
import tempfile
import unittest

import pikepdf
from typer.testing import CliRunner

from pdf_obfuscator.cli import app

FIXTURE_PATH = Path(__file__).parent / "fixtures" / "sample.pdf"


def _artifact_names(page: pikepdf.Page) -> tuple[list[str], list[str]]:
    resources = page.obj.get("/Resources", pikepdf.Dictionary())
    xobj = resources.get("/XObject", pikepdf.Dictionary())
    ext = resources.get("/ExtGState", pikepdf.Dictionary())
    xobj_names = [str(k) for k in xobj.keys()]
    ext_names = [str(k) for k in ext.keys()]
    return xobj_names, ext_names


class CliBehaviorTests(unittest.TestCase):
    """CLI behavior tests for new migration defaults."""

    def test_default_run_skips_layout_artifacts(self) -> None:
        """Default should use no-layout profile (all minus layout)."""
        runner = CliRunner()
        with tempfile.TemporaryDirectory() as tmp_dir:
            out = Path(tmp_dir) / "out.pdf"
            result = runner.invoke(
                app,
                [str(FIXTURE_PATH), str(out), "--seed", "3"],
            )
            self.assertEqual(result.exit_code, 0, msg=result.stdout)
            with pikepdf.open(out) as pdf:
                xobj_names, ext_names = _artifact_names(pdf.pages[0])
            self.assertTrue(any("DocMaskRasterIm" in n for n in xobj_names))
            self.assertFalse(any("DocMaskLayoutGS" in n for n in ext_names))

    def test_layout_noise_flag_reenables_layout_artifacts(self) -> None:
        """Explicit --layout-noise should preserve layout artifacts for ablations."""
        runner = CliRunner()
        with tempfile.TemporaryDirectory() as tmp_dir:
            out = Path(tmp_dir) / "layout.pdf"
            result = runner.invoke(
                app,
                [
                    str(FIXTURE_PATH),
                    str(out),
                    "--layout-noise",
                    "--seed",
                    "3",
                ],
            )
            self.assertEqual(result.exit_code, 0, msg=result.stdout)
            with pikepdf.open(out) as pdf:
                _, ext_names = _artifact_names(pdf.pages[0])
            self.assertTrue(any("DocMaskLayoutGS" in n for n in ext_names))


if __name__ == "__main__":
    unittest.main()
