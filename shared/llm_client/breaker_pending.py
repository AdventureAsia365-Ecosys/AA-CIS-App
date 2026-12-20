"""AA-1460 (C4.3 W52) — the breaker's outcomes that found their health row busy.

``breaker._LOCK_SQL`` locks a deployment's ``shared.llm_provider_health`` row with ``FOR UPDATE NOWAIT``. In W52 the
plain ``FOR UPDATE`` waited 281 ms on average and up to 6 s while many wave tasks recorded outcomes for one
deployment. Now a refused lock (SQLSTATE 55P03) is :class:`RowBusy`, not a DB failure (no back-off): the outcome is
applied to the in-process copy and queued here, per deployment and in order. The next transition of that deployment in
this process takes the queue (so two threads never write one outcome twice) and applies the queued outcomes before its
own in one locked transaction (:func:`compose`); a failed write puts them back in front. ``breaker._ensure_loaded``
flushes every queue before it reloads the snapshot (every ``READ_TTL_S``), so an outcome is written within seconds
even when the deployment gets no further call. A half-open probe claim is never queued: a busy row means another task
is changing it, so the call does not take the probe (exactly one probe across tasks stays true).

The caller (``breaker``) holds its own lock around every method here.
"""
from __future__ import annotations

from typing import Any, Callable, Optional

LOCK_NOT_AVAILABLE = "55P03"  # technical-constant: PostgreSQL SQLSTATE of a refused NOWAIT lock

Key = tuple[str, str]
Outcome = Callable[[Any], Optional[Any]]


class RowBusy(RuntimeError):
    """Another task holds the deployment's health row right now (``FOR UPDATE NOWAIT`` refused)."""


def lock_busy(exc: BaseException) -> bool:
    return getattr(exc, "sqlstate", None) == LOCK_NOT_AVAILABLE


def keep(cur: Any) -> None:
    """The no-op outcome a flush writes: only the queued outcomes change the row."""
    return None


def compose(queued: list[Outcome], fn: Outcome) -> tuple[Outcome, dict]:
    """``fn`` applied after the queued outcomes, as one transition. ``seen`` receives the row ``fn`` saw ("before")
    and ``fn``'s result ("after"); the composed function returns what to write (None = nothing changed)."""
    seen: dict = {}

    def composed(cur):
        h, changed = cur, False
        for f in queued:
            nxt = f(h)
            if nxt is not None:
                h, changed = nxt, True
        seen["before"], seen["after"] = h, fn(h)
        return seen["after"] if seen["after"] is not None else (h if changed else None)
    return composed, seen


class Pending:
    """Queued outcomes per deployment, in order."""

    def __init__(self) -> None:
        self._q: dict[Key, list[Outcome]] = {}

    def take(self, key: Key) -> list[Outcome]:
        return self._q.pop(key, [])

    def put_back(self, key: Key, queued: list[Outcome]) -> None:
        if queued:
            self._q[key] = queued + self._q.get(key, [])

    def add(self, key: Key, fn: Outcome) -> None:
        self._q.setdefault(key, []).append(fn)

    def keys(self) -> list[Key]:
        return [k for k, q in self._q.items() if q]

    def count(self, key: Key) -> int:
        return len(self._q.get(key, ()))

    def clear(self) -> None:
        self._q.clear()
