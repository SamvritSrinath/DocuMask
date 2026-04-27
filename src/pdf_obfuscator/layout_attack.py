"""Vector 1: layout-segmentation confusion via low-opacity vector artifacts."""

from __future__ import annotations

import random
from enum import Enum

import pikepdf
from loguru import logger

from pdf_obfuscator.page_stream import flatten_page_contents, set_page_contents


class LayoutMode(str, Enum):
    """Layout artifact sub-modes (Typer-friendly str enum)."""

    SEPARATORS = "separators"
    BBOX_RECTS = "bbox-rects"
    BOTH = "both"

_ASPECT_RATIOS: tuple[tuple[float, float], ...] = (
    (0.45, 0.32),
    (0.55, 0.28),
    (0.38, 0.42),
    (0.62, 0.35),
    (0.5, 0.25),
)


def _ensure_resources(page: pikepdf.Page) -> pikepdf.Dictionary:
    if page.obj.get("/Resources", None) is None:
        page.obj[pikepdf.Name("/Resources")] = pikepdf.Dictionary()
    res = page.obj["/Resources"]
    if not isinstance(res, pikepdf.Dictionary):
        page.obj[pikepdf.Name("/Resources")] = pikepdf.Dictionary()
        res = page.obj["/Resources"]
    return res


def _register_extgstate(
    pdf: pikepdf.Pdf,
    resources: pikepdf.Dictionary,
    gs_name: str,
    opacity: float,
) -> None:
    ext = resources.get("/ExtGState", None)
    if ext is None or not isinstance(ext, pikepdf.Dictionary):
        ext = pikepdf.Dictionary()
        resources[pikepdf.Name("/ExtGState")] = ext
    gs = pikepdf.Dictionary(
        Type=pikepdf.Name("/ExtGState"),
        CA=float(opacity),
        ca=float(opacity),
    )
    ext[pikepdf.Name(f"/{gs_name}")] = pdf.make_indirect(gs)


def _build_layout_stream(
    page_index: int,
    width: float,
    height: float,
    x0: float,
    y0: float,
    mode: LayoutMode,
    density: float,
    rng: random.Random,
) -> bytes:
    """Build PDF content bytes for layout artifacts (user space = page coords)."""
    lines: list[str] = []
    gs_name = f"DocMaskLayoutGS{page_index}"
    lines.append("q")
    lines.append(f"/{gs_name} gs")
    lines.append("0.2 w")
    lines.append("0 G")

    margin_x = max(width * 0.02, 2.0)
    margin_y = max(height * 0.02, 2.0)
    inner_w = width - 2 * margin_x
    inner_h = height - 2 * margin_y

    if mode in (LayoutMode.SEPARATORS, LayoutMode.BOTH):
        n_sep = max(1, int(round(10 * density)))
        for _ in range(n_sep):
            y = y0 + margin_y + rng.random() * inner_h
            lines.append(f"{x0 + margin_x:.4f} {y:.4f} m")
            lines.append(f"{x0 + width - margin_x:.4f} {y:.4f} l S")

    if mode in (LayoutMode.BBOX_RECTS, LayoutMode.BOTH):
        n_rect = max(1, int(round(8 * density)))
        for _ in range(n_rect):
            rw, rh = rng.choice(_ASPECT_RATIOS)
            box_w = min(inner_w, inner_w * rw * (0.6 + 0.8 * rng.random()))
            box_h = min(inner_h, inner_h * rh * (0.6 + 0.8 * rng.random()))
            bx = x0 + margin_x + rng.random() * max(inner_w - box_w, 0.01)
            by = y0 + margin_y + rng.random() * max(inner_h - box_h, 0.01)
            lines.append("0 g")
            lines.append(f"{bx:.4f} {by:.4f} {box_w:.4f} {box_h:.4f} re f")

    lines.append("Q")
    return ("\n".join(lines) + "\n").encode("ascii", errors="replace")


def apply_layout_artifacts(
    pdf: pikepdf.Pdf,
    mode: LayoutMode = LayoutMode.BOTH,
    density: float = 0.6,
    opacity: float = 0.05,
    seed: int | None = None,
    verbose: bool = False,
) -> None:
    """Append thin rules and faux figure/table rectangles to each page content."""
    base_seed = seed if seed is not None else 0
    for page_index, page in enumerate(pdf.pages):
        try:
            mb = page.mediabox
            x0 = float(mb[0])
            y0 = float(mb[1])
            x1 = float(mb[2])
            y1 = float(mb[3])
            width = max(x1 - x0, 1.0)
            height = max(y1 - y0, 1.0)

            resources = _ensure_resources(page)
            gs_name = f"DocMaskLayoutGS{page_index}"
            _register_extgstate(pdf, resources, gs_name, opacity)

            rng = random.Random(base_seed + page_index * 7919)
            artifact = _build_layout_stream(
                page_index, width, height, x0, y0, mode, density, rng
            )
            base = flatten_page_contents(page)
            set_page_contents(pdf, page, base + artifact)
            if verbose:
                logger.debug("Applied layout artifacts on page {}", page_index)
        except Exception as exc:  # pragma: no cover - defensive
            logger.exception("Layout artifacts failed on page {}: {}", page_index, exc)
            raise
