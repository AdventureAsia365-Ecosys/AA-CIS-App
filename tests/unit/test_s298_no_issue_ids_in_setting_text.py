"""S298 guard (S297 UI evidence F2; memory rule: user-visible text never names an issue id): every text of a CIS setting
that Platform › Settings shows — label, description and the EN / VI guide — is free of issue ids.

shared/settings/compiled_defaults.json is generated from every migration's settings seed, guide and edit blocks
(scripts/settings/gen_compiled_defaults.py; the seed-parity test keeps it equal to the migrations), so a new seed or
edit that writes an issue id into the text fails here. Code comments, tests, PRs and migration headers keep their ids.
The plan feature catalogue (shared.entitlement_feature) is checked on the replayed schema by
tests/integration/test_s298_migration_499.py.
"""
import json
import re
from pathlib import Path

import pytest

COMPILED = Path(__file__).resolve().parents[2] / "shared" / "settings" / "compiled_defaults.json"
# An issue id of the team's tracker (AA-123), also glued to a word ("pre-AA-792"). Not "AA-CIS", "AA-Partner".
ISSUE_ID = re.compile(r"(?<![A-Za-z0-9])AA-\d+", re.IGNORECASE)


def _definitions() -> list[dict]:
    doc = json.loads(COMPILED.read_text(encoding="utf-8"))["definitions"]
    return doc if isinstance(doc, list) else [dict(v, key=k) for k, v in doc.items()]


def _texts(d: dict):
    yield "label", d.get("label") or ""
    yield "description", d.get("description") or ""
    for lang, part in (d.get("guide") or {}).items():
        for field, text in (part or {}).items():
            yield f"guide.{lang}.{field}", text if isinstance(text, str) else json.dumps(text, ensure_ascii=False)


def test_pattern_matches_ids_and_spares_repo_names():
    assert ISSUE_ID.search("Platform > Compliance (AA-1170): the check")
    assert ISSUE_ID.search("combined (the pre-AA-792 rule)")
    assert not ISSUE_ID.search("AA-CIS-Infra workflow compliance-aws, AA-Partner crm_entitlement_pull")


def test_compiled_defaults_hold_definitions():
    assert len(_definitions()) > 100


@pytest.mark.parametrize("field", ["label", "description", "guide"])
def test_no_issue_id_in_setting_text(field):
    hits = [f"{d['key']} {where}: {ISSUE_ID.search(text).group(0)}"
            for d in _definitions() for where, text in _texts(d)
            if where.split(".", 1)[0] == field and ISSUE_ID.search(text)]
    assert not hits, "user-visible setting text names an issue id (move it to a comment):\n" + "\n".join(hits)
