"""Top-level package for pdf_obfuscator."""

from pdf_obfuscator.obfuscator import (
    ObfuscationStrategy,
    obfuscate,
    resolve_obfuscation_strategies,
)
from pdf_obfuscator.validator import ValidationReport, validate

__all__ = [
    "ObfuscationStrategy",
    "ValidationReport",
    "obfuscate",
    "resolve_obfuscation_strategies",
    "validate",
]
