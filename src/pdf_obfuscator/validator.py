"""Validation utilities for obfuscated PDFs."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor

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
        ssim_floor: SSIM threshold used for gating.
        ssim_within_bound: Whether ssim_score >= ssim_floor.
        ocr_extraction_corrupted: Whether Tesseract OCR text changed (optional).
        ocr_edit_distance: Levenshtein on OCR strings (optional).
        reading_order_disrupted: Whether reading-order tau dropped vs original (optional).
        reading_order_kendall_tau: Mean Kendall tau on obfuscated pages (optional).
    """

    extraction_corrupted: bool
    edit_distance: int
    ssim_score: float
    structural_valid: bool
    ssim_floor: float = 0.95
    ssim_within_bound: bool = True
    ocr_extraction_corrupted: bool | None = None
    ocr_edit_distance: int | None = None
    reading_order_disrupted: bool | None = None
    reading_order_kendall_tau: float | None = None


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


def _kendall_tau_flow_vs_spatial(words: list[dict[str, object]]) -> float | None:
    """Kendall tau between extract_words order and (top, x0) spatial order."""
    n = len(words)
    if n < 2:
        return None
    spatial_order = sorted(range(n), key=lambda i: (float(words[i]["top"]), float(words[i]["x0"])))
    rank = [0] * n
    for pos, idx in enumerate(spatial_order):
        rank[idx] = pos
    concordant = 0
    discordant = 0
    for i in range(n):
        for j in range(i + 1, n):
            if rank[i] < rank[j]:
                concordant += 1
            elif rank[i] > rank[j]:
                discordant += 1
    denom = concordant + discordant
    if denom == 0:
        return 1.0
    return float((concordant - discordant) / denom)


def _mean_reading_order_tau(path: Path, show_progress: bool) -> float | None:
    """Mean per-page Kendall tau (flow vs spatial) across the document."""
    taus: list[float] = []
    with pdfplumber.open(path) as pdf:
        pages_iter = tqdm(
            pdf.pages,
            total=len(pdf.pages),
            desc=f"Reading order ({path.name})",
            unit="page",
            disable=not show_progress,
        )
        for page in pages_iter:
            words = page.extract_words() or []
            tau = _kendall_tau_flow_vs_spatial(words)
            if tau is not None:
                taus.append(tau)
    if not taus:
        return None
    return float(sum(taus) / len(taus))


def _extract_ocr_text(path: Path, show_progress: bool) -> str:
    """Concatenate Tesseract OCR text for all pages (requires tesseract binary)."""
    try:
        import pytesseract
    except ImportError as exc:  # pragma: no cover
        raise RuntimeError("pytesseract is required for OCR validation.") from exc

    parts: list[str] = []
    images = convert_from_path(str(path))
    page_iter = tqdm(
        range(len(images)),
        desc=f"OCR ({path.name})",
        unit="page",
        disable=not show_progress,
    )
    for i in page_iter:
        text = pytesseract.image_to_string(images[i]) or ""
        parts.append(text)
    return "\n".join(parts)


def _select_verify_pages(num_pages: int, n_samples: int) -> list[int]:
    """Choose representative page indices for faster verification."""
    if num_pages <= 0:
        return []
    if n_samples <= 0 or num_pages <= n_samples:
        return list(range(num_pages))
    if n_samples == 1:
        return [0]
    if n_samples == 2:
        return [0, num_pages - 1]

    indices = [0, num_pages - 1]
    interior = n_samples - 2
    step = max(1, (num_pages - 2) / max(interior, 1))
    for i in range(interior):
        idx = int(round(1 + i * step))
        idx = min(max(idx, 1), num_pages - 2)
        indices.append(idx)
    return sorted(set(indices))[:n_samples]


def _render_pages(
    path: Path, dpi: int, page_indices: list[int] | None, show_progress: bool, desc: str
) -> list[Image.Image]:
    """Render either all pages or an explicit subset."""
    if page_indices is None:
        return convert_from_path(str(path), dpi=dpi)

    out: list[Image.Image] = []
    page_iter = tqdm(
        page_indices,
        total=len(page_indices),
        desc=desc,
        unit="page",
        disable=not show_progress,
    )
    for idx in page_iter:
        imgs = convert_from_path(
            str(path),
            dpi=dpi,
            first_page=idx + 1,
            last_page=idx + 1,
        )
        if imgs:
            out.append(imgs[0])
    return out


def _extract_ocr_text_fast(
    path: Path,
    show_progress: bool,
    dpi: int,
    page_indices: list[int] | None,
    workers: int,
) -> str:
    """OCR text extraction with configurable DPI and page sampling."""
    try:
        import pytesseract
    except ImportError as exc:  # pragma: no cover
        raise RuntimeError("pytesseract is required for OCR validation.") from exc

    images = _render_pages(
        path,
        dpi=dpi,
        page_indices=page_indices,
        show_progress=show_progress,
        desc=f"Render OCR pages ({path.name})",
    )
    if not images:
        return ""

    page_iter = tqdm(
        images,
        total=len(images),
        desc=f"OCR ({path.name})",
        unit="page",
        disable=not show_progress,
    )
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        texts = list(pool.map(lambda im: pytesseract.image_to_string(im) or "", page_iter))
    return "\n".join(texts)


def _compute_ssim_score(
    original_path: Path,
    obfuscated_path: Path,
    show_progress: bool = False,
    *,
    dpi: int = 150,
    page_indices: list[int] | None = None,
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
        original_images = _render_pages(
            original_path,
            dpi=dpi,
            page_indices=page_indices,
            show_progress=show_progress,
            desc=f"Rendering original ({original_path.name})",
        )
        stage_bar.update(1)
        stage_bar.set_postfix_str("Rendering obfuscated PDF")
        obfuscated_images = _render_pages(
            obfuscated_path,
            dpi=dpi,
            page_indices=page_indices,
            show_progress=show_progress,
            desc=f"Rendering obfuscated ({obfuscated_path.name})",
        )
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
    *,
    ocr_check: bool = False,
    layout_check: bool = False,
    ssim_floor: float = 0.95,
    verify_dpi: int = 150,
    verify_pages: int | None = 5,
    ocr_workers: int = 4,
) -> ValidationReport:
    """Validate obfuscation effects and document integrity.

    Args:
        original_path: Path to original input PDF.
        obfuscated_path: Path to obfuscated output PDF.
        show_progress: Whether to show tqdm progress bars.
        ocr_check: Run Tesseract OCR on rendered pages (requires tesseract binary).
        layout_check: Compare reading-order Kendall tau vs original.
        ssim_floor: Minimum acceptable mean SSIM.

    Returns:
        A structured validation report.
    """
    original = Path(original_path)
    obfuscated = Path(obfuscated_path)
    verify_dpi = max(72, int(verify_dpi))

    with pikepdf.open(original) as src:
        page_count = len(src.pages)
    selected_pages: list[int] | None = None
    if verify_pages is not None and verify_pages > 0:
        selected_pages = _select_verify_pages(page_count, verify_pages)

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
        dpi=verify_dpi,
        page_indices=selected_pages,
    )
    ssim_within_bound = ssim_score >= float(ssim_floor)

    ocr_extraction_corrupted: bool | None = None
    ocr_edit_distance: int | None = None
    if ocr_check:
        try:
            ocr_orig = _extract_ocr_text_fast(
                original,
                show_progress=show_progress,
                dpi=verify_dpi,
                page_indices=selected_pages,
                workers=ocr_workers,
            )
            ocr_obf = _extract_ocr_text_fast(
                obfuscated,
                show_progress=show_progress,
                dpi=verify_dpi,
                page_indices=selected_pages,
                workers=ocr_workers,
            )
            ocr_edit_distance = _levenshtein_distance(ocr_orig, ocr_obf)
            ocr_extraction_corrupted = ocr_edit_distance > 0
        except Exception as exc:
            logger.exception("OCR validation failed: {}", exc)
            raise

    reading_order_disrupted: bool | None = None
    reading_order_kendall_tau: float | None = None
    if layout_check:
        tau_orig = _mean_reading_order_tau(original, show_progress=show_progress)
        tau_obf = _mean_reading_order_tau(obfuscated, show_progress=show_progress)
        reading_order_kendall_tau = tau_obf
        if tau_orig is not None and tau_obf is not None:
            reading_order_disrupted = (tau_orig - tau_obf) > 0.05
        elif tau_obf is not None:
            reading_order_disrupted = tau_obf < 0.85
        else:
            reading_order_disrupted = None

    return ValidationReport(
        extraction_corrupted=extraction_corrupted,
        edit_distance=edit_distance,
        ssim_score=ssim_score,
        structural_valid=structural_valid,
        ssim_floor=float(ssim_floor),
        ssim_within_bound=ssim_within_bound,
        ocr_extraction_corrupted=ocr_extraction_corrupted,
        ocr_edit_distance=ocr_edit_distance,
        reading_order_disrupted=reading_order_disrupted,
        reading_order_kendall_tau=reading_order_kendall_tau,
    )
