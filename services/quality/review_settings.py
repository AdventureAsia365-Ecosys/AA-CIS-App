"""AA-1368 (S308; CIS 533) — the five platform settings of the Review Queue's reviewer and due date (Platform ›
Settings, area content; tech lead S279: a policy value is a setting, never a code literal).

    cis.content.review.due_days           a new assignment is due at the end (23:59:59 ICT) of the day this many days
                                          ahead
    cis.content.review.default_reviewer   business_owner (default) or platform_owner: who the daily pass and "Assign
                                          unassigned" pick when no reviewer is chosen
    cis.content.review.auto_assign        the daily pass assigns the unassigned pending rows to the default reviewer
    cis.content.review.reminders_enabled  the daily pass writes one bell row per reviewer with open rows
    cis.content.review.reminder_hour_ict  the ICT hour from which the daily pass is queued

The keys equal the CIS 533 seed (tests/integration/test_aa1368_migration_533.py and the settings-lint reader check, CIS
427: every enforced CIS key is named by code). :mod:`services.quality.review_assignment` reads them; this module only
names them, so the migration can ship before the code that uses it (MIG-4).
"""
from __future__ import annotations

DUE_DAYS = "cis.content.review.due_days"
DEFAULT_REVIEWER = "cis.content.review.default_reviewer"
AUTO_ASSIGN = "cis.content.review.auto_assign"
REMINDERS_ENABLED = "cis.content.review.reminders_enabled"
REMINDER_HOUR_ICT = "cis.content.review.reminder_hour_ict"
ALL = (DUE_DAYS, DEFAULT_REVIEWER, AUTO_ASSIGN, REMINDERS_ENABLED, REMINDER_HOUR_ICT)
# The CIS 533 seed rows (default, min, max), read only when a key is not compiled: never edit one without its migration.
SEED = {DUE_DAYS: (3, 1, 30), DEFAULT_REVIEWER: ("business_owner", None, None), AUTO_ASSIGN: (True, None, None),
        REMINDERS_ENABLED: (True, None, None), REMINDER_HOUR_ICT: (8, 0, 23)}
REVIEWER_CHOICES = ("business_owner", "platform_owner")
