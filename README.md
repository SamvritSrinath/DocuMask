# pdf-obfuscator

Production-grade Python CLI for PDF obfuscation across **three parse paradigms** in one artifact: operator-stream text (`ToUnicode`, invisible streams), **layout segmentation** (thin rules and faux figure/table boxes), and **OCR pixels** (FFT-domain noise as an image overlay or full-page raster). The default profile is now surreptitious and Gemini-oriented: text-layer mutation + raster stroke-band perturbation, with layout artifacts disabled unless explicitly requested.

## Features

- **Vector 0 (text layer):** Rewrites `ToUnicode` CMap targets using Unicode homoglyph substitutions; injects invisible `BT...ET` blocks (`0 Tf`) with optional glitch-token payloads.
- **Vector 1 (layout):** Appends low-opacity vector rules and rectangles to confuse region / reading-order models while keeping human-readable layout.
- **Vector 2 (OCR):** Embeds handcrafted FFT-band/radial/checker/stroke noise as a translucent full-page image (`overlay`) or replaces the page with a noisy raster (`raster`). Raster mode now supports text-region-targeted perturbation for surreptitious attacks.
- Preserves structural validity by operating on cloned PDF objects and writing valid streams.
- Validates pdfplumber extraction, structural integrity, mean SSIM, optional Tesseract OCR distance, optional reading-order Kendall tau, and `ssim_within_bound` vs `--ssim-floor`.

## Requirements

- Python `>=3.11`
- `uv` for environment and dependency management
- **Poppler** (required by `pdf2image` for rendering / SSIM / OCR checks):
  - macOS: `brew install poppler`
  - Linux: `sudo apt install poppler-utils`
- **Tesseract** (optional; only when using `--ocr-check` with `--verify`):
  - macOS: `brew install tesseract`
  - Linux: `sudo apt install tesseract-ocr`

## Install

```bash
uv sync
```

## Strategies (parse-path targets)

| Strategy flag | Target |
| ------------- | ------ |
| `homoglyph` | Byte / `ToUnicode` extraction path |
| `injection` | Hidden operator-stream payloads |
| `both` | `homoglyph` + `injection` |
| `layout` | Layout segmentation and reading-order reconstruction |
| `noise` | OCR and rasterized pipelines |
| `all` | All of the above in one pass |

Compose by repeating `--strategy` (e.g. `--strategy homoglyph --strategy layout --strategy noise`). Default behavior is equivalent to `--strategy all --no-layout-noise` (text-layer + OCR, layout disabled).

## CLI Usage

```bash
uv run pdf-obfuscator obfuscate input.pdf output.pdf
```

### Options

- `--strategy` (repeatable): `homoglyph`, `injection`, `both`, `layout`, `noise`, `all`
- `--layout-mode` `separators` | `bbox-rects` | `both` (default: `both`)
- `--layout-density FLOAT` (default: `0.6`)
- `--layout-opacity FLOAT` (default: `0.05`)
- `--layout-noise / --no-layout-noise` (default: `--no-layout-noise`)
- `--noise-mode` `overlay` | `raster` (default: `raster`)
- `--noise-pattern` `fft-band` | `fft-radial` | `fft-checker` | `fft-stroke` (default: `fft-stroke`)
- `--noise-strength FLOAT` (default: `0.04`)
- `--noise-dpi INT` (default: `300`)
- `--noise-overlay-alpha FLOAT` (default: `0.08`)
- `--max-size-mb FLOAT` (default: `20`; command fails if output exceeds this)
- `--seed INT` (layout + noise RNG)
- `--glitch-tokens / --no-glitch-tokens`
- `--payload TEXT`
- `--verify` (structure + SSIM + pdfplumber text); add `--ocr-check` and/or `--layout-check` for extra signals
- `--ssim-floor FLOAT` (default: `0.95`; sets `ssim_within_bound` in the report)
- `--verify-dpi INT` (default: `150`; verification rendering DPI)
- `--verify-pages INT` (default: `5`; representative page sampling for verification)
- `--ocr-workers INT` (default: `4`; parallel OCR workers during verification)
- `--diff`, `--progress / --no-progress`, `--verbose`

### Examples

```bash
# Default: surreptitious profile (all minus layout)
uv run pdf-obfuscator obfuscate input.pdf output.pdf

# Full multi-vector document (includes layout artifacts)
uv run pdf-obfuscator obfuscate input.pdf output.pdf --strategy all --layout-noise --seed 42

# Recommended Gemini profile (stroke-band raster + strict SSIM reporting)
uv run pdf-obfuscator obfuscate input.pdf output.pdf \
  --strategy all --no-layout-noise \
  --noise-mode raster --noise-pattern fft-stroke \
  --noise-dpi 300 --noise-strength 0.04 \
  --verify --ocr-check --verify-dpi 150 --verify-pages 5 --ocr-workers 4 --ssim-floor 0.95

# Verify including OCR (requires tesseract) and reading-order tau
uv run pdf-obfuscator obfuscate input.pdf output.pdf --strategy all --verify --ocr-check --layout-check

# Raster noise ablation (replaces page content with an image)
uv run pdf-obfuscator obfuscate input.pdf output.pdf --strategy noise --noise-mode raster --noise-dpi 150
```

## Testing

```bash
uv run python -m unittest discover -s tests -p "test_*.py"
```

## Constraints

- Does not use PyPDF2 or reportlab.
- Does not alter page **dimensions** or the intended visible typography of authored content; vision strategies add **subtle** vector or raster layers that you should bound with `--verify` / `--ssim-floor`.
- Operator-stream and `ToUnicode` edits are confined to encoding / stream semantics; `noise` and `layout` deliberately touch paint operations for downstream-model effects.
