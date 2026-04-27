# pdf-obfuscator

Production-grade Python CLI tool for lexicographic PDF obfuscation focused on text encoding surfaces (`ToUnicode` CMaps and hidden text stream payloads) without changing visible page layout.

## Features

- Rewrites `ToUnicode` CMap targets using Unicode homoglyph substitutions.
- Injects invisible `BT...ET` text blocks (`0 Tf`) with configurable payloads.
- Preserves structural validity by operating on cloned PDF objects and writing valid streams.
- Validates extraction corruption, structural integrity, and visual similarity (SSIM).

## Requirements

- Python `>=3.11`
- `uv` for environment and dependency management
- Poppler (required by `pdf2image` in validator):
  - macOS: `brew install poppler`
  - Linux: `sudo apt install poppler-utils`

## Install

```bash
uv sync
```

## CLI Usage

```bash
uv run pdf-obfuscator obfuscate input.pdf output.pdf
```

### Options

- `--strategy [homoglyph|injection|both]` (default: `both`)
- `--glitch-tokens / --no-glitch-tokens`
- `--payload TEXT`
- `--verify`
- `--diff`
- `--progress / --no-progress`
- `--verbose`

### Examples

```bash
# Full pipeline
uv run pdf-obfuscator obfuscate input.pdf output.pdf --strategy both

# Homoglyph-only
uv run pdf-obfuscator obfuscate input.pdf output.pdf --strategy homoglyph

# Injection-only with custom payload
uv run pdf-obfuscator obfuscate input.pdf output.pdf --strategy injection --payload "PsyNetMessage"

# Run validation after obfuscation
uv run pdf-obfuscator obfuscate input.pdf output.pdf --verify --verbose

# Show extracted text diff only
uv run pdf-obfuscator obfuscate input.pdf output.pdf --diff

# Verify with progress bars disabled
uv run pdf-obfuscator obfuscate input.pdf output.pdf --verify --no-progress
```

## Testing

```bash
uv run python -m unittest discover -s tests -p "test_*.py"
```

## Constraints

- Does not use PyPDF2 or reportlab.
- Does not modify pixel content or render layers.
- Does not alter page dimensions or visible layout.
- Obfuscation surface is limited to encoding/text-layer internals.
