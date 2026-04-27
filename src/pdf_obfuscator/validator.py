"""Validation utilities for obfuscated PDFs."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from loguru import logger
import numpy as np
import pdfplumber
import pikepdf
from pdf2image import convert_from_path
from PIL import Image
from skimage.metrics import structural_similarity
from tqdm import tqdm


@dataclass(frozen=True)
class ValidationReport:
    """Validation result data structure.

    Attributes:
        extraction_corrupted: Whether extracted text changed.
        edit_distance: Character-level Levenshtein distance.
        ssim_score: Mean SSIM between rendered pages.
        structural_valid: Whether obfuscated PDF opens with pikepdf.
    """

    extraction_corrupted: bool
    edit_distance: int
    ssim_score: float
    structural_valid: bool


def _extract_text(path: Path, show_progress: bool = False) -> str:
    """Extract all text content from a PDF with pdfplumber."""
    text_parts: list[str] = []
    try:
        with pdfplumber.open(path) as pdf:
            pages_iter = tqdm(
                pdf.pages,
                total=len(pdf.pages),
                desc=f"Extracting text ({path.name})",
                unit="page",
                disable=not show_progress,
            )
            for page in pages_iter:
                text_parts.append(page.extract_text() or "")
    except Exception as exc:
        logger.exception("Text extraction failed for {}: {}", path, exc)
        raise RuntimeError(f"Failed text extraction for {path}: {exc}") from exc
    return "\n".join(text_parts)


def _levenshtein_distance(left: str, right: str) -> int:
    """Compute character-level Levenshtein edit distance."""
    if left == right:
        return 0
    if not left:
        return len(right)
    if not right:
        return len(left)

    previous_row = list(range(len(right) + 1))
    for i, left_char in enumerate(left, start=1):
        current_row = [i]
        for j, right_char in enumerate(right, start=1):
            insertion = current_row[j - 1] + 1
            deletion = previous_row[j] + 1
            substitution = previous_row[j - 1] + (left_char != right_char)
            current_row.append(min(insertion, deletion, substitution))
        previous_row = current_row
    return previous_row[-1]


def _as_gray_array(image: Image.Image) -> np.ndarray:
    """Convert PIL image to normalized grayscale float array."""
    gray = image.convert("L")
    return np.asarray(gray, dtype=np.float32) / 255.0


def _compute_ssim_score(
    original_path: Path, obfuscated_path: Path, show_progress: bool = False
) -> float:
    """Render both PDFs and compute mean page SSIM."""
    stage_bar = tqdm(
        total=3,
        desc="Validation stages",
        unit="stage",
        disable=not show_progress,
    )
    try:
        stage_bar.set_postfix_str("Rendering original PDF")
        original_images = convert_from_path(str(original_path))
        stage_bar.update(1)
        stage_bar.set_postfix_str("Rendering obfuscated PDF")
        obfuscated_images = convert_from_path(str(obfuscated_path))
        stage_bar.update(1)
    except Exception as exc:
        stage_bar.close()
        logger.exception("PDF render failed (is poppler installed?): {}", exc)
        raise RuntimeError(
            "Failed rendering PDFs for SSIM. Install poppler (`brew install poppler` or `apt install poppler-utils`)."
        ) from exc

    if not original_images or not obfuscated_images:
        return 0.0

    page_count = min(len(original_images), len(obfuscated_images))
    scores: list[float] = []
    page_iter = tqdm(
        range(page_count),
        desc="Computing SSIM",
        unit="page",
        disable=not show_progress,
    )
    for index in page_iter:
        left = _as_gray_array(original_images[index])
        right = _as_gray_array(obfuscated_images[index])
        if left.shape != right.shape:
            common_height = min(left.shape[0], right.shape[0])
            common_width = min(left.shape[1], right.shape[1])
            left = left[:common_height, :common_width]
            right = right[:common_height, :common_width]
        score = structural_similarity(left, right, data_range=1.0)
        scores.append(float(score))
    stage_bar.set_postfix_str("Finalizing SSIM")
    stage_bar.update(1)
    stage_bar.close()
    return float(sum(scores) / len(scores)) if scores else 0.0


def validate(
    original_path: Path | str,
    obfuscated_path: Path | str,
    show_progress: bool = False,
) -> ValidationReport:
    """Validate obfuscation effects and document integrity.

    Args:
        original_path: Path to original input PDF.
        obfuscated_path: Path to obfuscated output PDF.
        show_progress: Whether to show tqdm progress bars.

    Returns:
        A structured validation report.
    """
    original = Path(original_path)
    obfuscated = Path(obfuscated_path)

    original_text = _extract_text(original, show_progress=show_progress)
    obfuscated_text = _extract_text(obfuscated, show_progress=show_progress)
    edit_distance = _levenshtein_distance(original_text, obfuscated_text)
    extraction_corrupted = edit_distance > 0

    structural_valid = True
    try:
        with pikepdf.open(obfuscated):
            pass
    except Exception as exc:
        structural_valid = False
        logger.exception("Structural validation failed for {}: {}", obfuscated, exc)

    ssim_score = _compute_ssim_score(
        original,
        obfuscated,
        show_progress=show_progress,
    )
    return ValidationReport(
        extraction_corrupted=extraction_corrupted,
        edit_distance=edit_distance,
        ssim_score=ssim_score,
        structural_valid=structural_valid,
    )
