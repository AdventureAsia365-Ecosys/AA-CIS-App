"""AA-1480 slice 5b — services/photos/reject_tag.py without a database: the tag calls on one file, what the entry points
do when S3, CloudFront or the configuration is missing, and the last step of the photo_sync job. The SQL runs in
tests/integration/test_aa1480_reject_tag_pg.py. Invented names only.
"""
import asyncio
import re
import threading
import time
from pathlib import Path

import pytest
from botocore.exceptions import ClientError

from services.photos import reject_tag as RT
from services.photos.cdn_state import run_to_end

KEY = "photos/laos/zz-600.webp"
P1 = "11111111-1111-1111-1111-111111111111"
OURS = {"Key": RT.TAG_KEY, "Value": RT.TAG_VALUE}
OTHER = {"Key": "zz-other", "Value": "zz"}


def run(coro):
    return asyncio.run(coro)


class S3:
    def __init__(self, tags=(), error=None):
        self.tags, self.error, self.calls = list(tags), error, []

    def get_object_tagging(self, Bucket, Key):
        if self.error:
            raise ClientError({"Error": {"Code": self.error}}, "GetObjectTagging")
        return {"TagSet": list(self.tags)}

    def put_object_tagging(self, Bucket, Key, Tagging):
        self.calls.append("put")
        self.tags = Tagging["TagSet"]

    def delete_object_tagging(self, Bucket, Key):
        self.calls.append("delete")
        self.tags = []


@pytest.mark.parametrize("before, blocked, after, calls", [
    ([], True, [OURS], ["put"]),
    ([OURS], True, [OURS], []),
    ([OURS], False, [], ["delete"]),
    ([], False, [], []),
    ([OTHER], True, [OTHER, OURS], ["put"]),
    ([OTHER, OURS], False, [OTHER], ["put"]),
])
def test_one_file_gets_or_loses_only_our_tag(before, blocked, after, calls):
    s3 = S3(before)
    RT.set_tag(s3, "zz", KEY, blocked)
    assert (s3.tags, s3.calls) == (after, calls)


def test_a_missing_file_is_done_and_a_refusal_is_not():
    RT.set_tag(S3(error="NoSuchKey"), "zz", KEY, True)
    with pytest.raises(ClientError):
        RT.set_tag(S3(error="AccessDenied"), "zz", KEY, True)


class NoPool:
    def acquire(self):
        raise RuntimeError("database is gone")


def test_without_a_distribution_nothing_runs(monkeypatch):
    monkeypatch.delenv("PHOTO_CDN_DISTRIBUTION_ID", raising=False)
    assert run(RT.after_decision(NoPool(), [P1])) is None
    assert run(RT.reconcile(NoPool(), limit=5)) == {"skipped": "not_configured", "failed": 0}


def test_the_entry_points_never_raise(monkeypatch):
    monkeypatch.setenv("PHOTO_CDN_DISTRIBUTION_ID", "EZZ")
    many = [f"{n:08d}-1111-1111-1111-111111111111" for n in range(RT.MAX_CONSECUTIVE_ERRORS + 3)]
    out = run(RT.after_decision(NoPool(), many, s3=S3()))
    assert out["failed"] == RT.MAX_CONSECUTIVE_ERRORS and out["not_tried"] == 3      # stops when everything fails
    assert run(RT.reconcile(NoPool(), limit=5))["failed"] == 1


def test_the_tag_is_the_one_the_bucket_policy_denies():
    # AA-CIS-Infra tools/terraform/tests/test_aa1480_reject_tag.py pins the same two words
    assert (RT.TAG_KEY, RT.TAG_VALUE) == ("aa-photo-access", "rejected")


def test_no_s3_call_starts_after_the_budget():
    s3 = S3([OURS])
    with pytest.raises(TimeoutError):
        RT.set_tag(s3, "zz", KEY, False, until=0.0)
    assert s3.calls == [] and s3.tags == [OURS]
    # lock wait + budget + the last call stay well under the 60 s after which RDS ends an idle transaction
    config = RT._client().meta.config
    assert config.retries["total_max_attempts"] == 1
    assert int(RT.LOCK_WAIT.rstrip("s")) + RT.S3_BUDGET_S + config.connect_timeout + config.read_timeout <= 40


def test_a_cancelled_task_waits_for_its_thread():
    done, started = [], threading.Event()

    def work():
        started.set()
        time.sleep(0.2)
        done.append(1)

    async def main():
        task = asyncio.create_task(run_to_end(work))
        await asyncio.to_thread(started.wait, 5)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert done == [1]
    run(main())


WRITES = re.compile(r"(?:INSERT INTO|UPDATE)\s+shared\.place_photo\b.*?(?=\"\"\"|\"\n|\Z)", re.S)


def test_every_statement_that_changes_a_rejection_or_a_file_marks_the_photo():
    """The rule of services/photos/cdn_state.py: whoever writes 'rejected' / 'gone' or a file key also writes
    cdn_in_sync. A new statement that may leave or enter one of these states has to be added here with its mark."""
    root = Path(__file__).resolve().parents[2]
    marked, settles = set(), set()
    for path in (p for d in ("services", "api") for p in (root / d).rglob("*.py")):
        text = path.read_text(encoding="utf-8")
        for sql in WRITES.findall(text) if "shared.place_photo" in text else ():
            if "cdn_in_sync = true" in sql:
                settles.add(path.name)
            changes = re.search(r"s3_key_\w+ = [^=]|status = 'rejected',|status = \$4|ELSE 'gone' END", sql)
            if changes:
                assert "cdn_in_sync = " in sql, (path, sql)
                marked.add(path.name)
    assert marked == {"admin_photos.py", "place_decisions.py", "sync.py", "photo_medium_backfill_job.py"}
    assert settles == {"reject_tag.py"}
