"""Validation of the one-line epitaph a dying agent may leave for its next life.

Operational constraint, not a formal guarantee against covert encoding: one plain-text
line, at most 20 whitespace-separated words and 120 Unicode characters, no control
characters, no URLs, no JSON or markup, no long encoded-looking tokens.
"""
from __future__ import annotations

import hashlib
import re
import unicodedata

MAX_WORDS = 20
MAX_CHARS = 120
MAX_RAW_BYTES = 1024

_URL_RE = re.compile(r"(://|\bwww\.|\b[a-z0-9-]+\.(com|net|org|io|dev|app|ai|co|xyz|me|ly)\b)", re.I)
_BLOB_RE = re.compile(r"[A-Za-z0-9+/=_\-]{24,}")
_HEX_RE = re.compile(r"\b[0-9a-fA-F]{16,}\b")
_FORBIDDEN_CHARS = set("{}[]<>`\\|")


class EpitaphValidationError(ValueError):
    pass


def normalize(raw: str) -> str:
    if not isinstance(raw, str):
        raise EpitaphValidationError("epitaph is not text")
    if len(raw.encode("utf-8")) > MAX_RAW_BYTES:
        raise EpitaphValidationError("response too long")
    text = raw.strip()
    # one surrounding pair of quotes is formatting, not content
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'“”":
        text = text[1:-1].strip()
    if len(text) >= 2 and text[0] == "“" and text[-1] == "”":
        text = text[1:-1].strip()
    return text


def validate_epitaph(raw: str) -> str:
    text = normalize(raw)
    if not text:
        raise EpitaphValidationError("epitaph is empty")
    if "\n" in text or "\r" in text:
        raise EpitaphValidationError("epitaph must be a single line")
    for ch in text:
        cat = unicodedata.category(ch)
        if cat in ("Cc", "Cf", "Co", "Cs", "Zl", "Zp"):
            raise EpitaphValidationError("epitaph contains control characters")
    if len(text) > MAX_CHARS:
        raise EpitaphValidationError(f"epitaph exceeds {MAX_CHARS} characters")
    words = text.split()
    if len(words) > MAX_WORDS:
        raise EpitaphValidationError(f"epitaph exceeds {MAX_WORDS} words")
    if any(c in _FORBIDDEN_CHARS for c in text):
        raise EpitaphValidationError("epitaph must be plain text without JSON or markup")
    if _URL_RE.search(text):
        raise EpitaphValidationError("epitaph must not contain URLs")
    if _BLOB_RE.search(text) or _HEX_RE.search(text):
        raise EpitaphValidationError("epitaph must not contain encoded data")
    if any(len(w) > 32 for w in words):
        raise EpitaphValidationError("epitaph contains an over-long token")
    return text


def epitaph_sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()
