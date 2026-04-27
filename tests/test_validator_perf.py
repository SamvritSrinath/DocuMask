"""Tests for validator performance helpers."""

from __future__ import annotations

import unittest

from pdf_obfuscator.validator import _select_verify_pages


class ValidatorPerfTests(unittest.TestCase):
    """Verification sampling helper tests."""

    def test_select_verify_pages_small_doc(self) -> None:
        """Sampling should include all pages when doc is small."""
        self.assertEqual(_select_verify_pages(4, 5), [0, 1, 2, 3])

    def test_select_verify_pages_representative(self) -> None:
        """Sampling should include first and last pages."""
        pages = _select_verify_pages(26, 5)
        self.assertEqual(pages[0], 0)
        self.assertEqual(pages[-1], 25)
        self.assertEqual(len(pages), 5)


if __name__ == "__main__":
    unittest.main()
