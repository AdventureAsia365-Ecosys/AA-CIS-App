"""An observation-only meter of the billed calls made inside a ``with meter_calls()`` block, for a caller that must know
what a step cost when the step's own function does not say.

AA-1049 W3 (T2 train): the rows a caller writes through ``call_log.record_call_sync`` / ``record_unusable_sync``, so a
per-version budget can count a step that reports neither its attempts nor its cost (T3's meta regenerate: up to 3
t2_flag_fix calls). One entry = one call of the step.

AA-1428 (S314): ``gateway=True`` also counts the billed attempts only the gateway sees and logs itself: a reply cut at
its token ceiling before the one retry, and a billed reply that was unusable. A money limit needs them; a caller that
counts its own calls must not (one call can be two entries), so the default leaves them out.

Unset, it does nothing; set, it only appends (stage, cost_usd): the rows written are unchanged. It is a contextvar, like
``call_log.bind_job``: asyncio.to_thread copies the context. A shadow call runs on a plain thread and is never metered.
"""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from typing import Iterator, Optional

_call_meter: ContextVar[Optional[tuple[list, bool]]] = ContextVar("llm_call_log_meter", default=None)


@contextmanager
def meter_calls(*, gateway: bool = False) -> Iterator[list]:
    """Yield a list that receives (stage, cost_usd) for every billed call recorded in this context."""
    sink: list = []
    token = _call_meter.set((sink, gateway))
    try:
        yield sink
    finally:
        _call_meter.reset(token)


def meter(stage, cost_usd, *, gateway: bool = False) -> None:
    """One billed call; ``gateway``: the row is the gateway's own."""
    sink, with_gateway = _call_meter.get() or (None, False)
    if sink is None or (gateway and not with_gateway):
        return
    try:
        sink.append((str(stage), float(cost_usd or 0.0)))
    except (TypeError, ValueError):
        sink.append((str(stage), 0.0))
