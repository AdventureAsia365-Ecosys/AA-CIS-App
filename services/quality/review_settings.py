"""AA-1368 (S308; CIS 533) — the five platform settings of the Review Queue's reviewer and due date (Platform ›
Settings, area content; tech lead S279: a policy value is a setting, never a code literal).

    cis.content.review.due_days           a new assignment is due at the end (23:59:59 ICT) of the day this many days
                                          ahead
    cis.content.review.default_reviewer   business_owner (default) or platform_owner: who the daily pass and "Assign
                                          unassigned" pick when no reviewer is chosen
    cis.content.review.auto_assign        the daily pass assigns the unassigned pending rows to the default reviewer
    cis.content.review.reminders_enabled  the daily pass writes one bell row per reviewer with open rows
    cis.content.review.reminder_hour_ict  the ICT hour from which the daily pass is queued

AA-1409 (S311; CIS 536), outside :data:`ALL` (the CIS 533 five):

    cis.content.review.expire_live_days   after this many days the daily pass closes a pending row of an older version
                                          once a newer version of the tour is live (0 = off: a dry run that counts)

AA-1404 (S311 scope change; CIS 537), outside :data:`ALL`:

    cis.content.review.policy_assignee    content_writer (default) | platform_owner | none: who rewords the pending
                                          elephant-riding policy rows (services/quality/policy_reword.py)
    cis.content.review.policy_reword_hint {"en", "vi", ...}: the rewording hint that person reads (what a tour may
                                          offer with elephants instead of riding)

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

# AA-1409 (CIS 536): the expire step of the daily pass. Its own seed (default, min, max), read only when the key is not
# compiled: never edit it without its migration.
EXPIRE_LIVE_DAYS = "cis.content.review.expire_live_days"
EXPIRE_SEED = {EXPIRE_LIVE_DAYS: (0, 0, 90)}

# AA-1404 (CIS 537): who rewords the elephant-riding policy rows. content_writer = the active staff member holding the
# CIS role of the people-role preset CONTENT_PRESET (CIS 532). Its own seed, read only when the key is not compiled.
POLICY_ASSIGNEE = "cis.content.review.policy_assignee"
POLICY_ASSIGNEE_CHOICES = ("content_writer", "platform_owner", "none")
POLICY_SEED = {POLICY_ASSIGNEE: ("content_writer", None, None)}
CONTENT_PRESET = "content_b2b_desk"   # technical-constant: the preset code of CIS 532 the setting value names

# AA-1404 (CIS 537): the rewording hint of those rows, one line per language (English required, the fallback). Its own
# seed, served when the key is not compiled or its value breaks the shape: never edit it without its migration.
POLICY_REWORD_HINT = "cis.content.review.policy_reword_hint"
POLICY_HINT_SEED = {
    "en": ("Reword the highlighted words so the tour no longer offers riding an elephant, for example: watch, feed or "
           "bathe the elephants, or walk beside them. Keep the rest of the text as it is."),
    "vi": ("Viết lại các từ được đánh dấu để tour không còn cưỡi voi, ví dụ: ngắm voi, cho voi ăn, tắm cho voi hoặc đi "
           "bộ cạnh voi. Giữ nguyên phần còn lại của bài."),
}
