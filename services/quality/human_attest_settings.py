"""AA-1377 (S305; CIS 523) — the switch of the human-attest publish on Platform › Settings (area "content").

``cis.content.human_attest_publish`` (bool, platform, default on): a tour version a person edited goes live after the
structural checks of ``services/quality/review_days.py`` and the person's confirmation, with no AI re-validation and no
score floor (``services/quality/human_attest.py``, the one gate the Review Queue approve, the promote and a draft's
publish share). Off: a human-edited version needs a passing re-validation, as before. The key equals the CIS 523
seed (tests/unit/test_aa1377_human_attest_setting.py and the settings-lint reader check,
tests/unit/test_s279_settings_lint.py).
"""
from __future__ import annotations

HUMAN_ATTEST_PUBLISH = "cis.content.human_attest_publish"

ALL = (HUMAN_ATTEST_PUBLISH,)
