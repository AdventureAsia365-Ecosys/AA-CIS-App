"""AA-1428 (S314) — the tour sync check: does everything made from a live tour match the text the tour serves?

    defs.py       what a check is, and the SQL parts the checks share
    checks/       the checks, one entry each (text, places, photos, people)
    registry.py   every check in page order
    readers.py    which module reads tour data, and which check proves what it stores (CI guard)
    runner.py     runs them read only, each under its own timeout
    store.py      the stored runs and wave closes (CIS 552)
    schedule.py   when a run is due (nightly, after a change)
    gate.py       a rerun wave closes only on a passing run, or with an administrator's written reason

Docs: docs/context/tour-sync.md. A new derived dataset or a new reader of tour data needs an entry here.
"""
