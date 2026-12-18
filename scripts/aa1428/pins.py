"""AA-1428 — the pin of a DRY RUN: the number of rows it showed and a hash of them. An APPLY names it, so it can only
write what a person has read."""
from __future__ import annotations

import hashlib
from typing import Iterable


def pin_of(lines: Iterable[str]) -> str:
    rows = list(lines)
    return f"{len(rows)}:{hashlib.sha256(chr(10).join(rows).encode()).hexdigest()[:16]}"


__all__ = ["pin_of"]
