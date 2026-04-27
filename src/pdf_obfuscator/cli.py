"""Typer CLI entrypoint for PDF obfuscation."""

from __future__ import annotations

from pathlib import Path
import difflib

from loguru import logger
import pdfplumber
import pikepdf
from rich.console import Console
from rich.panel import Panel
import typer

from pdf_obfuscator.obfuscator import ObfuscationStrategy, obfuscate
from pdf_obfuscator.validator import ValidationReport, validate

app = typer.Typer(
    help="Lexicographic PDF obfuscator that mutates ToUnicode mappings and invisible text streams."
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
    console.print(
        Panel.fit(
            "\n".join(
                [
                    f"structural_valid: {report.structural_valid}",
                    f"extraction_corrupted: {report.extraction_corrupted}",
                    f"edit_distance: {report.edit_distance}",
                    f"ssim_score: {report.ssim_score:.4f}",
                ]
            ),
            title="Validation Report",
        )
    )


@app.command("obfuscate")
def obfuscate_command(
    input_pdf: Path = typer.Argument(..., exists=True, dir_okay=False, help="Input PDF path."),
    output_pdf: Path = typer.Argument(..., dir_okay=False, help="Output PDF path."),
    strategy: ObfuscationStrategy = typer.Option(
        ObfuscationStrategy.BOTH,
        "--strategy",
        case_sensitive=False,
        help="Obfuscation strategy: homoglyph, injection, or both.",
    ),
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
    verify: bool = typer.Option(
        False,
        "--verify",
        help="Validate structure and show text extraction diff after obfuscation.",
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

    try:
        with pikepdf.open(input_pdf) as source_pdf:
            obfuscated_pdf = obfuscate(
                source_pdf,
                strategy=strategy,
                payload=payload,
                include_default_glitch_tokens=glitch_tokens,
                verbose=verbose,
            )
            obfuscated_pdf.save(output_pdf)
        console.print(f"[green]Wrote obfuscated PDF:[/green] {output_pdf}")
    except Exception as exc:
        logger.exception("CLI obfuscation failed: {}", exc)
        raise typer.Exit(code=1) from exc

    if verify:
        try:
            report = validate(input_pdf, output_pdf, show_progress=progress)
            _print_validation(report)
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
