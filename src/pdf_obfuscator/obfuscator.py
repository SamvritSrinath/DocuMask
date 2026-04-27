"""Core PDF obfuscation logic."""

from __future__ import annotations

from enum import Enum
from io import BytesIO
import re
from typing import Iterable

import pikepdf
from loguru import logger

from pdf_obfuscator.layout_attack import LayoutMode, apply_layout_artifacts
from pdf_obfuscator.mappings import GLITCH_TOKENS, HOMOGLYPH_MAP
from pdf_obfuscator.noise_patterns import NoisePattern
from pdf_obfuscator.ocr_attack import NoiseEmbedMode, apply_ocr_noise
from pdf_obfuscator.page_stream import flatten_page_contents, set_page_contents


class ObfuscationStrategy(str, Enum):
    """Available obfuscation strategies."""

    HOMOGLYPH = "homoglyph"
    INJECTION = "injection"
    BOTH = "both"
    LAYOUT = "layout"
    NOISE = "noise"
    ALL = "all"


def resolve_obfuscation_strategies(
    *choices: ObfuscationStrategy,
) -> frozenset[ObfuscationStrategy]:
    """Expand BOTH/ALL aliases into concrete strategy flags."""
    out: set[ObfuscationStrategy] = set()
    for s in choices:
        if s == ObfuscationStrategy.ALL:
            out.update(
                {
                    ObfuscationStrategy.HOMOGLYPH,
                    ObfuscationStrategy.INJECTION,
                    ObfuscationStrategy.LAYOUT,
                    ObfuscationStrategy.NOISE,
                }
            )
        elif s == ObfuscationStrategy.BOTH:
            out.update(
                {ObfuscationStrategy.HOMOGLYPH, ObfuscationStrategy.INJECTION}
            )
        else:
            out.add(s)
    return frozenset(out)


def _clone_pdf(pdf: pikepdf.Pdf) -> pikepdf.Pdf:
    """Create a deep in-memory clone of a PDF object."""
    buffer = BytesIO()
    pdf.save(buffer)
    buffer.seek(0)
    return pikepdf.open(buffer)


def _replace_mapped_hex(hex_text: str) -> str:
    """Replace UTF-16BE-encoded ASCII letters/digits with homoglyphs."""
    if len(hex_text) % 2 != 0:
        return hex_text.upper()

    try:
        raw = bytes.fromhex(hex_text)
    except ValueError:
        return hex_text.upper()

    if len(raw) % 2 != 0:
        return hex_text.upper()

    try:
        decoded = raw.decode("utf-16-be")
    except UnicodeDecodeError:
        return hex_text.upper()

    remapped = "".join(HOMOGLYPH_MAP.get(char, char) for char in decoded)
    try:
        return remapped.encode("utf-16-be").hex().upper()
    except UnicodeEncodeError:
        return hex_text.upper()


def _rewrite_bfchar_line(line: str) -> str:
    """Rewrite destination mapping values inside a bfchar line."""

    def _replace(match: re.Match[str]) -> str:
        source_hex = match.group(1)
        target_hex = match.group(2)
        return f"<{source_hex}> <{_replace_mapped_hex(target_hex)}>"

    return re.sub(r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>", _replace, line)


def _rewrite_bfrange_line(line: str) -> str:
    """Rewrite destination mapping values inside a bfrange line."""
    if "[" in line and "]" in line:
        return re.sub(
            r"<([0-9A-Fa-f]+)>",
            lambda m: f"<{_replace_mapped_hex(m.group(1))}>",
            line,
        )

    def _replace(match: re.Match[str]) -> str:
        start_hex = match.group(1)
        end_hex = match.group(2)
        target_hex = match.group(3)
        return f"<{start_hex}> <{end_hex}> <{_replace_mapped_hex(target_hex)}>"

    return re.sub(
        r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>",
        _replace,
        line,
    )


def _rewrite_tounicode_cmap(cmap_data: bytes) -> bytes:
    """Rewrite ToUnicode CMap bytes to use homoglyph codepoints."""
    text = cmap_data.decode("latin-1")
    output_lines: list[str] = []
    in_bfchar = False
    in_bfrange = False

    for line in text.splitlines():
        stripped = line.strip()
        if stripped.endswith("beginbfchar"):
            in_bfchar = True
            output_lines.append(line)
            continue
        if stripped.endswith("endbfchar"):
            in_bfchar = False
            output_lines.append(line)
            continue
        if stripped.endswith("beginbfrange"):
            in_bfrange = True
            output_lines.append(line)
            continue
        if stripped.endswith("endbfrange"):
            in_bfrange = False
            output_lines.append(line)
            continue

        if in_bfchar:
            output_lines.append(_rewrite_bfchar_line(line))
        elif in_bfrange:
            output_lines.append(_rewrite_bfrange_line(line))
        else:
            output_lines.append(line)

    return ("\n".join(output_lines) + "\n").encode("latin-1")


def _iter_font_dicts(page: pikepdf.Page) -> Iterable[tuple[str, pikepdf.Object]]:
    """Yield page font dictionary items."""
    resources = page.obj.get("/Resources", None)
    if resources is None:
        return []
    fonts = resources.get("/Font", None)
    if fonts is None:
        return []
    return list(fonts.items())


def _apply_homoglyph_strategy(pdf: pikepdf.Pdf, verbose: bool = False) -> None:
    """Rewrite ToUnicode CMap streams in all page font resources."""
    for page_index, page in enumerate(pdf.pages):
        for font_name, font_obj in _iter_font_dicts(page):
            try:
                tounicode = font_obj.get("/ToUnicode", None)
                _ = font_obj.get("/Encoding", None)
                _ = font_obj.get("/Differences", None)
                if tounicode is None:
                    continue
                raw_bytes = tounicode.read_bytes()
                rewritten = _rewrite_tounicode_cmap(raw_bytes)
                tounicode.write(rewritten)
                if verbose:
                    logger.debug(
                        "Rewrote ToUnicode CMap for page={}, font={}",
                        page_index,
                        font_name,
                    )
            except Exception as exc:  # pragma: no cover - defensive logging
                logger.exception(
                    "Failed ToUnicode rewrite on page {} font {}: {}",
                    page_index,
                    font_name,
                    exc,
                )
                raise


def _inject_zero_size_text(
    pdf: pikepdf.Pdf,
    payload: str,
    include_default_glitch_tokens: bool,
    verbose: bool = False,
) -> None:
    """Inject invisible BT...ET spans into each page content stream."""
    token_payload = payload
    if include_default_glitch_tokens:
        token_payload = f"{payload} {' '.join(GLITCH_TOKENS)}".strip()

    for page_index, page in enumerate(pdf.pages):
        try:
            font_entries = list(_iter_font_dicts(page))
            if not font_entries:
                if verbose:
                    logger.debug("Skipping page {} with no fonts", page_index)
                continue

            font_name = font_entries[0][0]
            base_stream = flatten_page_contents(page)
            escaped_payload = token_payload.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

            injection = (
                f"\nBT\n{font_name} 0 Tf\n0 0 Td\n({escaped_payload}) Tj\nET\n"
            ).encode("latin-1", errors="ignore")
            merged = base_stream + injection

            set_page_contents(pdf, page, merged)
            if verbose:
                logger.debug("Injected hidden span on page {}", page_index)
        except Exception as exc:  # pragma: no cover - defensive logging
            logger.exception("Failed injection on page {}: {}", page_index, exc)
            raise


def obfuscate(
    pdf: pikepdf.Pdf,
    strategies: Iterable[ObfuscationStrategy] | None = None,
    strategy: ObfuscationStrategy | None = None,
    payload: str = "",
    include_default_glitch_tokens: bool = True,
    verbose: bool = False,
    *,
    layout_mode: LayoutMode = LayoutMode.BOTH,
    layout_density: float = 0.6,
    layout_opacity: float = 0.05,
    noise_mode: NoiseEmbedMode = NoiseEmbedMode.RASTER,
    noise_pattern: NoisePattern | str = NoisePattern.FFT_STROKE,
    noise_strength: float = 0.04,
    noise_dpi: int = 300,
    noise_overlay_alpha: float = 0.08,
    seed: int | None = None,
) -> pikepdf.Pdf:
    """Obfuscate a PDF; compose homoglyph, injection, layout, and noise strategies.

    Args:
        pdf: Source PDF object.
        strategies: Explicit strategy set (repeatable in CLI). If None, see ``strategy``.
        strategy: Single strategy when ``strategies`` is None. Defaults to BOTH.
        payload: Optional custom payload for invisible injection.
        include_default_glitch_tokens: Whether to append default glitch tokens.
        verbose: Enable debug logging.
        layout_mode: Vector 1 sub-mode (separators, bbox-rects, both).
        layout_density: Scalar controlling artifact counts per page.
        layout_opacity: Stroke/fill alpha for layout artifacts.
        noise_mode: overlay (preserves vector text) or raster (full-page image).
        noise_pattern: Handcrafted FFT pattern key or enum.
        noise_strength: Noise amplitude for generators / raster blend.
        noise_dpi: Rasterization DPI for noise tiles and raster mode.
        noise_overlay_alpha: Alpha for overlay noise XObject.
        seed: RNG seed for layout and noise reproducibility.

    Returns:
        A new obfuscated PDF object cloned from the input.
    """
    if strategies is not None:
        resolved = resolve_obfuscation_strategies(*strategies)
    elif strategy is not None:
        resolved = resolve_obfuscation_strategies(strategy)
    else:
        resolved = resolve_obfuscation_strategies(ObfuscationStrategy.BOTH)

    try:
        result_pdf = _clone_pdf(pdf)
        if ObfuscationStrategy.HOMOGLYPH in resolved:
            _apply_homoglyph_strategy(result_pdf, verbose=verbose)
        if ObfuscationStrategy.INJECTION in resolved:
            _inject_zero_size_text(
                result_pdf,
                payload=payload,
                include_default_glitch_tokens=include_default_glitch_tokens,
                verbose=verbose,
            )
        if ObfuscationStrategy.LAYOUT in resolved:
            apply_layout_artifacts(
                result_pdf,
                mode=layout_mode,
                density=layout_density,
                opacity=layout_opacity,
                seed=seed,
                verbose=verbose,
            )
        if ObfuscationStrategy.NOISE in resolved:
            apply_ocr_noise(
                result_pdf,
                mode=noise_mode,
                pattern=noise_pattern,
                strength=noise_strength,
                seed=seed,
                dpi=noise_dpi,
                overlay_alpha=noise_overlay_alpha,
                verbose=verbose,
            )
        return result_pdf
    except Exception as exc:
        logger.exception("Obfuscation failed: {}", exc)
        raise RuntimeError(f"PDF obfuscation failed: {exc}") from exc
