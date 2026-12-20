"""Cheap, dependency-free token estimates for memora responses.

The heuristic is ``ceil(len(text.encode("utf-8")) / 4)``: roughly four UTF-8
bytes per token. It matches ``ceil(chars / 4)`` for ASCII and gives non-ASCII
text (Hebrew, emoji, CJK, ...) proportionally more weight because it occupies
more bytes.

This is a budget signal, not a tokenizer. For English prose it is usually
within about 25-30% of a BPE tokenizer's count; for non-Latin scripts and
emoji the error is larger (commonly within about 40-50%, and an unusual run of
symbols or emoji can be off by more). Empty text is zero tokens.
"""
from __future__ import annotations


def estimate_tokens(text: str | None) -> int:
    """Return an estimated token count for ``text`` (see module docstring)."""
    if not text:
        return 0
    return (len(text.encode("utf-8")) + 3) // 4
