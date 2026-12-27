"""AA-1311: every CIS staff permission has a plain label, in English and in Vietnamese (frontend/lib/permissionLabels.messages.ts).

The matrix on Platform > Roles & permissions shows a permission without a label as its code; this test is what makes a new
capability of api/core/staff_authz.py (built-in roles, custom roles of api/core/staff_roles.py, owners) come with words.
"""
from __future__ import annotations

import re
from pathlib import Path

from api.core import staff_authz, staff_roles

MESSAGES = Path(__file__).resolve().parents[2] / "frontend" / "lib" / "permissionLabels.messages.ts"
LINE = re.compile(r'^    "([a-z0-9_.]+)": "([^"]+)",$', re.M)


def _labels() -> tuple[dict[str, str], dict[str, str]]:
    block = MESSAGES.read_text(encoding="utf-8").split("export const PERMISSION_AREAS", 1)[0]
    english, vietnamese = block.split("\n  },\n  {\n", 1)
    return dict(LINE.findall(english)), dict(LINE.findall(vietnamese))


def test_every_permission_has_a_label_in_both_languages():
    shown = {c for role in staff_roles.cis_builtin_roles() for c in role["capabilities"]}
    wanted = shown | staff_roles.custom_allowed() | staff_authz.CAPABILITIES
    for lang, words in zip(("English", "Vietnamese"), _labels()):
        assert sorted(wanted - set(words)) == [], f"{lang}: permissions without a label in {MESSAGES.name}"
        assert sorted(set(words) - wanted) == [], f"{lang}: labels of permissions the API no longer has"


def test_a_label_is_words_not_a_code_or_an_issue():
    for words in _labels():
        assert len(set(words.values())) == len(words), "two permissions share a label"
        for code, label in words.items():
            assert label != code and not re.search(r"AA-\d|\w\.\w", label), code
