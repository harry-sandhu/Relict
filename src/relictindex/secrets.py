"""Helpers that keep secrets and sensitive files out of the index.

Two layers of defense:
1. ``is_sensitive_file`` -- filenames/extensions whose *content* is never
   read at all (.env, private keys, credential stores, ...).
2. ``redact`` -- a regex pass applied to any text that IS read, in case a
   secret-shaped value shows up somewhere unexpected (a comment, a shell
   script, a config file that isn't on the deny-list).
"""
from __future__ import annotations

import re

from . import config

_KEY_VALUE_SECRET_RE = re.compile(
    r"(?i)\b([\w.-]*(?:secret|password|passwd|token|api[_-]?key|access[_-]?key|private[_-]?key)[\w.-]*)"
    r"\s*[=:]\s*[\"']?([^\s\"'#,]{4,})[\"']?"
)
_BEARER_RE = re.compile(r"(?i)bearer\s+[A-Za-z0-9._\-]{8,}")
_AWS_KEY_RE = re.compile(r"\bAKIA[0-9A-Z]{16}\b")
_PEM_BLOCK_RE = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.S)


def is_sensitive_file(filename: str) -> bool:
    lower = filename.lower()
    if lower in config.SENSITIVE_FILENAME_PATTERNS:
        return True
    for pat in config.SENSITIVE_FILENAME_PATTERNS:
        if lower == pat or lower.startswith(pat + "."):
            return True
    for ext in config.SENSITIVE_EXTENSIONS:
        if lower.endswith(ext):
            return True
    return False


def redact(text: str) -> str:
    """Replace anything that looks like a secret with a fixed placeholder."""
    text = _PEM_BLOCK_RE.sub("[REDACTED_PRIVATE_KEY]", text)
    text = _AWS_KEY_RE.sub("[REDACTED_AWS_KEY]", text)
    text = _BEARER_RE.sub("Bearer [REDACTED]", text)
    text = _KEY_VALUE_SECRET_RE.sub(lambda m: f"{m.group(1)}=[REDACTED]", text)
    return text
