"""Dependency-light tests for PDF text normalization and quality scoring."""

import sys
import unittest
from pathlib import Path


SCRIPT_DIR = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPT_DIR))

import pdf_text_extractor as extractor  # noqa: E402


class TextNormalizationTests(unittest.TestCase):
    def test_clean_text_removes_nulls_and_normalizes_spacing(self) -> None:
        self.assertEqual(extractor.clean_text("  hello\x00\t world  \n\n\n"), "hello world")

    def test_short_native_text_requires_review(self) -> None:
        usable, warnings = extractor.QualityAssessor(min_native_chars=10).assess_native("short")
        self.assertFalse(usable)
        self.assertIn("short_text_below_10_chars", warnings)

    def test_failed_page_has_zero_quality(self) -> None:
        result = extractor.QualityAssessor().assess_final("", "failed", "example failure")
        self.assertEqual(result["quality_score"], 0.0)
        self.assertEqual(result["confidence_flag"], "failed")


if __name__ == "__main__":
    unittest.main()
