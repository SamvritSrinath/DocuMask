"""Typer CLI entrypoint for PDF obfuscation."""

from __future__ import annotations

from pathlib import Path
import os
import difflib
import time
from typing import Annotated

from loguru import logger
import pdfplumber
import pikepdf
from rich.console import Console
from rich.panel import Panel
import typer

from pdf_obfuscator.layout_attack import LayoutMode
from pdf_obfuscator.noise_patterns import NoisePattern
from pdf_obfuscator.obfuscator import (
    ObfuscationStrategy,
    obfuscate,
    resolve_obfuscation_strategies,
)
from pdf_obfuscator.ocr_attack import NoiseEmbedMode
from pdf_obfuscator.validator import ValidationReport, validate

app = typer.Typer(
    help="Lexicographic PDF obfuscator that mutates ToUnicode mappings, invisible text streams, layout artifacts, and OCR noise."
)
console = Console()


def _configure_logger(verbose: bool) -> None:
    """Configure loguru verbosity for CLI execution."""
    logger.remove()
    logger.add(
        sink=lambda message: console.print(str(message).rstrip()),
        level="DEBUG" if verbose else "INFO",
    )


def _extract_text(path: Path) -> str:
    """Extract text with pdfplumber for CLI verification diff display."""
    with pdfplumber.open(path) as pdf:
        return "\n".join(page.extract_text() or "" for page in pdf.pages)


def _print_validation(report: ValidationReport) -> None:
    """Render a validation report in terminal output."""
    lines = [
        f"structural_valid: {report.structural_valid}",
        f"extraction_corrupted: {report.extraction_corrupted}",
        f"edit_distance: {report.edit_distance}",
        f"ssim_score: {report.ssim_score:.4f}",
        f"ssim_floor: {report.ssim_floor:.4f}",
        f"ssim_within_bound: {report.ssim_within_bound}",
    ]
    if report.ocr_edit_distance is not None:
        lines.append(f"ocr_extraction_corrupted: {report.ocr_extraction_corrupted}")
        lines.append(f"ocr_edit_distance: {report.ocr_edit_distance}")
    if report.reading_order_kendall_tau is not None:
        lines.append(f"reading_order_kendall_tau: {report.reading_order_kendall_tau:.4f}")
    if report.reading_order_disrupted is not None:
        lines.append(f"reading_order_disrupted: {report.reading_order_disrupted}")
    console.print(Panel.fit("\n".join(lines), title="Validation Report"))


def _enforce_size_limit(path: Path, max_size_mb: float) -> None:
    """Raise if output file size exceeds the configured threshold."""
    size_bytes = os.path.getsize(path)
    size_mb = size_bytes / (1024 * 1024)
    if size_mb > max_size_mb:
        raise RuntimeError(
            f"Output PDF is {size_mb:.2f} MB, above --max-size-mb {max_size_mb:.2f} MB."
        )


@app.command("obfuscate")
def obfuscate_command(
    input_pdf: Path = typer.Argument(..., exists=True, dir_okay=False, help="Input PDF path."),
    output_pdf: Path = typer.Argument(..., dir_okay=False, help="Output PDF path."),
    strategy: Annotated[
        list[ObfuscationStrategy] | None,
        typer.Option(
            "--strategy",
            case_sensitive=False,
            help="Repeatable: homoglyph, injection, both, layout, noise, all.",
        ),
    ] = None,
    glitch_tokens: bool = typer.Option(
        True,
        "--glitch-tokens",
        help="Append default glitch tokens to invisible spans (pass false to disable).",
    ),
    payload: str = typer.Option(
        "",
        "--payload",
        help="Custom payload text to inject in invisible spans.",
    ),
    layout_mode: LayoutMode = typer.Option(
        LayoutMode.BOTH,
        "--layout-mode",
        case_sensitive=False,
        help="Vector 1: separators, bbox-rects, or both.",
    ),
    layout_density: float = typer.Option(
        0.6,
        "--layout-density",
        help="Scalar controlling layout artifact counts per page.",
    ),
    layout_opacity: float = typer.Option(
        0.05,
        "--layout-opacity",
        help="Alpha for layout vector strokes and fills.",
    ),
    layout_noise: bool = typer.Option(
        False,
        "--layout-noise/--no-layout-noise",
        help="Enable or disable layout artifacts when strategy includes all.",
    ),
    noise_mode: NoiseEmbedMode = typer.Option(
        NoiseEmbedMode.RASTER,
        "--noise-mode",
        case_sensitive=False,
        help="Vector 2: overlay (preserves vector text) or raster (full-page image).",
    ),
    noise_pattern: NoisePattern = typer.Option(
        NoisePattern.FFT_STROKE,
        "--noise-pattern",
        case_sensitive=False,
        help="Handcrafted FFT pattern: fft-band, fft-radial, fft-checker, fft-stroke.",
    ),
    noise_strength: float = typer.Option(
        0.04,
        "--noise-strength",
        help="Noise strength for generators / raster blend.",
    ),
    noise_dpi: int = typer.Option(
        300,
        "--noise-dpi",
        help="DPI for noise tiles and raster rendering.",
    ),
    noise_overlay_alpha: float = typer.Option(
        0.08,
        "--noise-overlay-alpha",
        help="Alpha for overlay noise XObject.",
    ),
    max_size_mb: float = typer.Option(
        20.0,
        "--max-size-mb",
        min=1.0,
        help="Fail if output PDF exceeds this size in MB.",
    ),
    seed: int | None = typer.Option(
        None,
        "--seed",
        help="RNG seed for layout and noise (reproducible runs).",
    ),
    verify: bool = typer.Option(
        False,
        "--verify",
        help="Validate structure and show text extraction diff after obfuscation.",
    ),
    ocr_check: bool = typer.Option(
        False,
        "--ocr-check",
        help="During verify, run Tesseract OCR on rendered pages (requires tesseract).",
    ),
    layout_check: bool = typer.Option(
        False,
        "--layout-check",
        help="During verify, compare reading-order Kendall tau vs original.",
    ),
    ssim_floor: float = typer.Option(
        0.95,
        "--ssim-floor",
        help="Minimum acceptable mean SSIM (reported as ssim_within_bound).",
    ),
    verify_dpi: int = typer.Option(
        150,
        "--verify-dpi",
        min=72,
        help="DPI used by verification render passes (SSIM/OCR).",
    ),
    verify_pages: int = typer.Option(
        5,
        "--verify-pages",
        min=1,
        help="Number of representative pages to verify.",
    ),
    ocr_workers: int = typer.Option(
        4,
        "--ocr-workers",
        min=1,
        help="Parallel workers for OCR verification.",
    ),
    diff: bool = typer.Option(
        False,
        "--diff",
        help="Print unified diff of extracted text before/after obfuscation.",
    ),
    progress: bool = typer.Option(
        True,
        "--progress/--no-progress",
        help="Show tqdm progress bars for verification stages.",
    ),
    verbose: bool = typer.Option(
        False,
        "--verbose",
        help="Enable per-page and per-font debug logging.",
    ),
) -> None:
    """Run the PDF obfuscation pipeline."""
    _configure_logger(verbose)

    chosen = list(strategy) if strategy else [ObfuscationStrategy.ALL]
    resolved = resolve_obfuscation_strategies(*chosen)
    if not layout_noise:
        resolved = frozenset(s for s in resolved if s != ObfuscationStrategy.LAYOUT)

    try:
        with pikepdf.open(input_pdf) as source_pdf:
            obfuscated_pdf = obfuscate(
                source_pdf,
                strategies=sorted(resolved, key=lambda s: s.value),
                payload=payload,
                include_default_glitch_tokens=glitch_tokens,
                verbose=verbose,
                layout_mode=layout_mode,
                layout_density=layout_density,
                layout_opacity=layout_opacity,
                noise_mode=noise_mode,
                noise_pattern=noise_pattern,
                noise_strength=noise_strength,
                noise_dpi=noise_dpi,
                noise_overlay_alpha=noise_overlay_alpha,
                seed=seed,
            )
            obfuscated_pdf.save(
                output_pdf,
                compress_streams=True,
                object_stream_mode=pikepdf.ObjectStreamMode.generate,
                recompress_flate=True,
            )
        _enforce_size_limit(output_pdf, max_size_mb)
        console.print(f"[green]Wrote obfuscated PDF:[/green] {output_pdf}")
    except Exception as exc:
        logger.exception("CLI obfuscation failed: {}", exc)
        raise typer.Exit(code=1) from exc

    if verify:
        try:
            verify_start = time.perf_counter()
            report = validate(
                input_pdf,
                output_pdf,
                show_progress=progress,
                ocr_check=ocr_check,
                layout_check=layout_check,
                ssim_floor=ssim_floor,
                verify_dpi=verify_dpi,
                verify_pages=verify_pages,
                ocr_workers=ocr_workers,
            )
            _print_validation(report)
            logger.info(
                "Verify timing: total_seconds={:.2f}, verify_dpi={}, verify_pages={}, ocr_workers={}",
                time.perf_counter() - verify_start,
                verify_dpi,
                verify_pages,
                ocr_workers,
            )
            if not report.ssim_within_bound:
                console.print(
                    f"[yellow]SSIM below floor ({report.ssim_score:.4f} < {report.ssim_floor:.4f}). "
                    "Output may violate surreptitiousness expectations.[/yellow]"
                )
        except Exception as exc:
            logger.exception("Verification failed: {}", exc)
            raise typer.Exit(code=1) from exc

    if diff or verify:
        try:
            original_text = _extract_text(input_pdf)
            obfuscated_text = _extract_text(output_pdf)
            diff_lines = difflib.unified_diff(
                original_text.splitlines(),
                obfuscated_text.splitlines(),
                fromfile=str(input_pdf),
                tofile=str(output_pdf),
                lineterm="",
            )
            diff_output = "\n".join(diff_lines) or "(No text diff detected)"
            console.print(Panel(diff_output, title="Extracted Text Diff"))
        except Exception as exc:
            logger.exception("Diff generation failed: {}", exc)
            raise typer.Exit(code=1) from exc


if __name__ == "__main__":
    app()
