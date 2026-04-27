"""Core PDF obfuscation logic."""

from __future__ import annotations

from enum import Enum
from io import BytesIO
import re
from typing import Iterable

import pikepdf
from loguru import logger

from pdf_obfuscator.mappings import GLITCH_TOKENS, HOMOGLYPH_MAP


class ObfuscationStrategy(str, Enum):
    """Available obfuscation strategies."""

    HOMOGLYPH = "homoglyph"
    INJECTION = "injection"
    BOTH = "both"


def _clone_pdf(pdf: pikepdf.Pdf) -> pikepdf.Pdf:
    """Create a deep in-memory clone of a PDF object."""
    buffer = BytesIO()
    pdf.save(buffer)
    buffer.seek(0)
    return pikepdf.open(buffer)


def _char_to_utf16be_hex(character: str) -> str:
    """Encode a character to uppercase UTF-16BE hex bytes."""
    return character.encode("utf-16-be").hex().upper()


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
        # Decode as full UTF-16BE units so non-BMP pairs are preserved.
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
                # We replace stream bytes on the cloned document only.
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


def _flatten_page_contents(page: pikepdf.Page) -> bytes:
    """Flatten a page /Contents object (stream or array) into bytes."""
    contents = page.obj.get("/Contents", None)
    if contents is None:
        return b""
    if isinstance(contents, pikepdf.Array):
        chunks = []
        for part in contents:
            chunks.append(part.read_bytes())
        return b"\n".join(chunks)
    return contents.read_bytes()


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
            base_stream = _flatten_page_contents(page)
            escaped_payload = token_payload.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

            # The block uses 0 point text size so no visible glyphs are painted.
            injection = (
                f"\nBT\n{font_name} 0 Tf\n0 0 Td\n({escaped_payload}) Tj\nET\n"
            ).encode("latin-1", errors="ignore")
            merged = base_stream + injection

            page.obj["/Contents"] = pikepdf.Stream(pdf, merged)
            if verbose:
                logger.debug("Injected hidden span on page {}", page_index)
        except Exception as exc:  # pragma: no cover - defensive logging
            logger.exception("Failed injection on page {}: {}", page_index, exc)
            raise


def obfuscate(
    pdf: pikepdf.Pdf,
    strategy: ObfuscationStrategy = ObfuscationStrategy.BOTH,
    payload: str = "",
    include_default_glitch_tokens: bool = True,
    verbose: bool = False,
) -> pikepdf.Pdf:
    """Obfuscate a PDF while preserving visible layout.

    Args:
        pdf: Source PDF object.
        strategy: Which obfuscation strategy to apply.
        payload: Optional custom payload for invisible injection.
        include_default_glitch_tokens: Whether to append default glitch tokens.
        verbose: Enable debug logging.

    Returns:
        A new obfuscated PDF object cloned from the input.
    """
    try:
        result_pdf = _clone_pdf(pdf)
        if strategy in (ObfuscationStrategy.HOMOGLYPH, ObfuscationStrategy.BOTH):
            _apply_homoglyph_strategy(result_pdf, verbose=verbose)
        if strategy in (ObfuscationStrategy.INJECTION, ObfuscationStrategy.BOTH):
            _inject_zero_size_text(
                result_pdf,
                payload=payload,
                include_default_glitch_tokens=include_default_glitch_tokens,
                verbose=verbose,
            )
        return result_pdf
    except Exception as exc:
        logger.exception("Obfuscation failed: {}", exc)
        raise RuntimeError(f"PDF obfuscation failed: {exc}") from exc
