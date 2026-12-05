"""AA-1377 (S305; CIS 523) — the settings of the human-attest publish on Platform › Settings (area "content").

``cis.content.human_attest_publish`` (bool, platform, default on): a tour version a person edited goes live after the
structural checks of ``services/quality/review_days.py`` and the person's confirmation, with no AI re-validation and no
score floor (``services/quality/human_attest.py``, the one gate the Review Queue approve, the promote and a draft's
publish share). Off: a human-edited version needs a passing re-validation, as before.

``cis.content.human_attest_confirm_codes`` (list, platform, default all three): which findings the person publishing
may clear with a tick (:data:`CONFIRMABLE`, the setting's allowed values); a finding left out blocks the publish until
the text is fixed. Elephant riding is not on the list: the business owner's policy keeps such a tour as it is with a
person's confirmation, so it is always a tick. The keys equal the CIS 523 seed
(tests/unit/test_aa1377_human_attest_setting.py and the settings-lint reader check,
tests/unit/test_s279_settings_lint.py).
"""
from __future__ import annotations

HUMAN_ATTEST_PUBLISH = "cis.content.human_attest_publish"
HUMAN_ATTEST_CONFIRM_CODES = "cis.content.human_attest_confirm_codes"

# The setting's allowed values (lowercase finding codes of services/quality/review_days.py).
CONFIRMABLE = ("forbidden_word", "meal_claim_unbacked", "clock_time_unbacked")

ALL = (HUMAN_ATTEST_PUBLISH, HUMAN_ATTEST_CONFIRM_CODES)
