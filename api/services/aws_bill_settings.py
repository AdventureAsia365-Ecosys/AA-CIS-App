"""AA-1197 slice 1 (CIS 502) — the settings of the monthly AWS bills on Platform › Settings (area "spend").

``cis.spend.aws_bill_refresh_enabled``: whether the api's ops metrics sampler queues job kind ``aws_bill_refresh`` once
per UTC day (from the hour of ``cis.spend.ce_daily_refresh_hour_utc``, about 0.04 USD a run).
``cis.spend.aws_bill_close_day``: the day of the next month from which a month that Cost Explorer no longer marks
Estimated becomes final. ``cis.spend.aws_bill_accounts``: the logical accounts whose bill the job reads.
``cis.spend.aws_bill_weak_answer_drop_share``: the usage fall beyond which a refresh keeps the stored bill. The keys
equal the CIS 502 seed (tests/integration/test_aa1197_migration_502.py and the settings-lint reader check); the reader
(api/services/aws_bills.py) reads the values in force through ``shared.settings``.
"""
from __future__ import annotations

REFRESH_ENABLED = "cis.spend.aws_bill_refresh_enabled"
CLOSE_DAY = "cis.spend.aws_bill_close_day"
ACCOUNTS = "cis.spend.aws_bill_accounts"
WEAK_DROP_SHARE = "cis.spend.aws_bill_weak_answer_drop_share"

ALL = (REFRESH_ENABLED, CLOSE_DAY, ACCOUNTS, WEAK_DROP_SHARE)
