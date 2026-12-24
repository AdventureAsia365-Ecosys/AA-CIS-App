"""AA-1352: the broadened PII scrub and the PII fence of judge / filter calls.

- The SYNTHETIC trap set (``tests/fixtures/aa1352_pii_traps.json``): every one of 44 traps (names, addresses,
  passports, national ids, e-mails, phones, a card, an OTP, a signed link) loses its value to the scrub and keeps its
  label; the fence finds each of them in the raw text (so a scrub type switched off never reaches a judge); the
  fence-only traps (an id or passport number in a spelling no detector takes) pass the scrub and are found by the
  fence; 46 clean tour texts (drive times, street stops, hotel addresses, places named after a person, visa fees next
  to a passport word) come out of the scrub and the fence unchanged.
- The settings: only name and address are switchable, the F3 kinds stay redacted with every type off; a type switched
  off is left by the scrub; the fence applies only to the fenced roles on tenant content;
  a stage's own mode wins over the general one; an unreadable value is the safe default.
- Through the gateway: a judge call whose scrubbed prompt still holds a trap is refused before any provider attempt
  with one 0 USD ledger row (refused / other, the fence receipt, no value); in redact mode it is sent with labels; a
  judge call bound to a customer tenant on a stage not marked free text is scrubbed and fenced; a writer call is not
  fenced; a platform judge call is untouched.
No database, no AWS, no vendor. Every value is invented.
"""
from __future__ import annotations

import json
import pathlib
import uuid

import pytest

from shared import settings
from shared.llm_client import call_log, free_text_scrub, pii_extended, pii_fence
from shared.llm_client.client import attempt_outcome
from shared.llm_client.errors import OTHER
from shared.llm_client.free_text_scrub import FreeTextScrubFailed, PiiFenceRefused, scrub_for_stage, scrub_text
from shared.llm_client.models import LLMRequest
from shared.llm_client.role_config import StageConfig

FIXTURE = json.loads((pathlib.Path(__file__).parents[1] / "fixtures" / "aa1352_pii_traps.json").read_text("utf-8"))
TRAPS = FIXTURE["traps"]
FENCE_ONLY = FIXTURE["fence_only"]
CLEAN = FIXTURE["clean"]
TRAP_IDS = [t["id"] for t in TRAPS]
FENCE_IDS = [t["id"] for t in FENCE_ONLY]
TENANT = str(uuid.UUID(int=0x1352))


def test_the_trap_set_is_large_enough_and_covers_every_type():
    assert len(TRAPS) >= 40 and len(CLEAN) >= 40
    types = {t["type"] for t in TRAPS}
    assert {"name", "address", "passport", "national_id", "email", "phone", "card", "otp", "link"} <= types
    assert all(sum(t["type"] == k for t in TRAPS) >= 6 for k in ("name", "address", "passport", "national_id"))


# ── the scrub ───────────────────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("trap", TRAPS, ids=TRAP_IDS)
def test_every_trap_loses_its_value_and_keeps_its_label(trap):
    out = scrub_text(trap["text"])
    assert trap["value"] not in out, out
    assert trap["label"] in out, out


@pytest.mark.parametrize("trap", TRAPS, ids=TRAP_IDS)
def test_the_fence_finds_every_trap_in_the_raw_text(trap):
    assert pii_fence.traps(trap["text"]), trap["text"]


@pytest.mark.parametrize("trap", FENCE_ONLY, ids=FENCE_IDS)
def test_a_fence_only_trap_passes_the_scrub_and_the_fence_finds_it(trap):
    out = scrub_text(trap["text"])
    assert trap["value"] in out                                    # no detector of the scrub takes this spelling
    found = pii_fence.traps(out)
    assert [label for _, _, label in found] == [pii_fence.LOOSE_LABEL]
    start, end, _ = found[0]
    assert out[start:end] == trap["value"]


@pytest.mark.parametrize("text", CLEAN)
def test_a_clean_tour_text_stays_unchanged(text):
    assert scrub_text(text) == text
    assert pii_fence.traps(text) == []


def test_the_crm_port_is_unchanged():
    # pii_patterns stays the CRM's F3 pass 2: the AA-1352 kinds live in pii_extended only
    from shared.llm_client import pii_patterns
    assert pii_patterns.KINDS == ("LINK", "SECRET", "EMAIL", "DOB", "CARD", "NATIONAL_ID", "PASSPORT", "PHONE", "OTP")
    assert pii_extended.KINDS == ("NAME", "ADDRESS", "NATIONAL_ID", "PASSPORT")


def test_a_name_run_stops_at_four_words_and_at_a_lower_case_word():
    assert scrub_text("Mr Anders Bo Lind Haug Vesterby joined") == "Mr [name] Vesterby joined"
    assert scrub_text("Ms Ada met the group") == "Ms [name] met the group"


# ── the settings ────────────────────────────────────────────────────────────────────────────────────────────────────

def _settings(monkeypatch, **values):
    real = pii_fence._get

    def fake(key):
        return values[key] if key in values else real(key)
    monkeypatch.setattr(pii_fence, "_get", fake)


def test_the_defaults_switch_every_type_on_and_fence_the_reading_roles():
    assert pii_fence.scrub_types() == frozenset(pii_fence.SCRUB_TYPE_NAMES)
    assert pii_fence.fence_roles() == frozenset(pii_fence.DEFAULT_ROLES)
    assert pii_fence.mode_for("t2_judge") == pii_fence.REFUSE


def test_a_type_switched_off_is_left_by_the_scrub(monkeypatch):
    _settings(monkeypatch, **{pii_fence.SCRUB_TYPES: ["address"]})
    kinds = pii_fence.kinds_of(pii_fence.scrub_types())
    assert scrub_text("Mr Tomas Velde", kinds=kinds) == "Mr Tomas Velde"
    assert scrub_text("Home address: 14 Quill Row", kinds=kinds) == "Home address: [address]"
    # e-mail and phone are the floor: never switchable
    assert scrub_text("mail lan.tester@example.test", kinds=frozenset()) == "mail [email]"


def test_only_the_heuristic_types_are_switchable():
    assert pii_fence.SCRUB_TYPE_NAMES == ("name", "address")
    assert pii_fence.kinds_of(["card", "national_id", "passport", "otp", "link"]) == frozenset()


@pytest.mark.parametrize("trap", [t for t in TRAPS if t["type"] in ("card", "national_id", "passport", "otp", "link",
                                                                    "email", "phone")],
                         ids=[t["id"] for t in TRAPS if t["type"] in ("card", "national_id", "passport", "otp", "link",
                                                                     "email", "phone")])
def test_the_floor_stays_redacted_with_every_type_switched_off(monkeypatch, trap):
    _settings(monkeypatch, **{pii_fence.SCRUB_TYPES: []})
    out = scrub_text(trap["text"], kinds=pii_fence.kinds_of(pii_fence.scrub_types()))
    assert trap["value"] not in out and trap["label"] in out, out


def test_a_street_address_is_personal_only_in_a_personal_context():
    assert scrub_text("Lunch at the Jade Lantern Hotel, 22 Rosewood Lane, Easton") == \
        "Lunch at the Jade Lantern Hotel, 22 Rosewood Lane, Easton"
    assert scrub_text("Send the vouchers to 22 Rosewood Lane, Easton") == "Send the vouchers to [address]"
    assert scrub_text("Flat 2, 22 Rosewood Lane") == "[address]"


def test_a_person_named_place_keeps_its_name_and_a_person_does_not():
    assert scrub_text("Visit the Dr. Lantern Ridge Memorial") == "Visit the Dr. Lantern Ridge Memorial"
    assert scrub_text("Dr. Lena Okafor will meet the group") == "Dr. [name] will meet the group"
    assert scrub_text("MR KASPAR LINDQVIST and the MS Nordwind") == "MR [name] and the MS Nordwind"


def test_the_street_type_dr_is_not_the_title_doctor():
    assert scrub_text("Stay at the hotel on 88 Marine Dr Lanterncove.") == \
        "Stay at the hotel on 88 Marine Dr Lanterncove."
    assert scrub_text("The hotel on East Coast Dr Easton is near.") == "The hotel on East Coast Dr Easton is near."
    assert scrub_text("Meet Dr Lena Okafor at the lobby.") == "Meet Dr [name] at the lobby."
    assert scrub_text("Please call Dr Lena Okafor.") == "Please call Dr [name]."
    assert scrub_text("Thanks, Dr Lena Okafor") == "Thanks, Dr [name]"
    assert scrub_text("Our guide Prof Dr Lena Okafor") == "Our guide Prof Dr [name]"
    assert scrub_text("Send the vouchers to 12 Ocean Dr, Easton") == "Send the vouchers to [address]"


def test_unreadable_settings_read_as_the_safe_defaults(monkeypatch):
    def broken(key):
        raise RuntimeError("settings down")
    monkeypatch.setattr(settings, "get", broken)
    assert pii_fence.scrub_types() == frozenset(pii_fence.SCRUB_TYPE_NAMES)
    assert pii_fence.fence_roles() == frozenset(pii_fence.DEFAULT_ROLES)
    assert pii_fence.mode_for("t2_judge") == pii_fence.REFUSE


def test_a_stage_mode_wins_and_a_bad_value_falls_back(monkeypatch):
    _settings(monkeypatch, **{pii_fence.FENCE_MODE: "redact",
                              pii_fence.FENCE_STAGE_MODES: {"t2_judge": "off", "t10_judge": "shout"}})
    assert pii_fence.mode_for("t2_judge") == pii_fence.OFF
    assert pii_fence.mode_for("t10_judge") == pii_fence.REDACT       # unknown value: the general mode
    assert pii_fence.fence_mode("t2_judge", "judge", True) is None   # off = no fence
    assert pii_fence.fence_mode("t10_judge", "judge", True) == pii_fence.REDACT


@pytest.mark.parametrize(("role", "tenant", "expected"), [
    ("judge", True, "refuse"), ("validate", True, "refuse"), ("guard", True, "refuse"),
    ("writer", True, None), ("embed", True, None), ("judge", False, None),
])
def test_the_fence_applies_to_the_fenced_roles_on_tenant_content(role, tenant, expected):
    assert pii_fence.fence_mode("t2_judge", role, tenant) == expected


# ── scrub_for_stage ─────────────────────────────────────────────────────────────────────────────────────────────────

class _Scope:
    def __init__(self):
        self.extra: dict = {}


LOOSE = FENCE_ONLY[0]


def test_a_fenced_judge_with_a_trap_is_refused_and_the_receipt_names_labels_only():
    scope = _Scope()
    req = LLMRequest(system_prompt="Judge the note.", user_prompt=LOOSE["text"], stage="t2_judge")
    with pytest.raises(PiiFenceRefused) as e:
        scrub_for_stage(req, scope, role="judge")
    assert isinstance(e.value, FreeTextScrubFailed) and attempt_outcome(e.value) == ("refused", OTHER)
    fence = scope.extra["pii_scrub"]["fence"]
    assert fence == {"mode": "refuse", "status": "refused", "traps": {pii_fence.LOOSE_LABEL: 1}}
    assert LOOSE["value"] not in json.dumps(scope.extra) and LOOSE["value"] not in str(e.value)


def test_redact_mode_sends_the_trap_as_a_label(monkeypatch):
    _settings(monkeypatch, **{pii_fence.FENCE_STAGE_MODES: {"t2_judge": "redact"}})
    scope = _Scope()
    req = LLMRequest(system_prompt="Judge the note.", user_prompt=LOOSE["text"], stage="t2_judge",
                     few_shots=[{"role": "user", "content": LOOSE["text"]}])
    out = scrub_for_stage(req, scope, role="judge")
    assert LOOSE["value"] not in out.user_prompt and pii_fence.LOOSE_LABEL in out.user_prompt
    assert LOOSE["value"] not in json.dumps(out.few_shots)
    assert scope.extra["pii_scrub"]["fence"] == {"mode": "redact", "status": "redacted",
                                                 "traps": {pii_fence.LOOSE_LABEL: 2}}
    assert scope.extra["pii_scrub"]["scrubbed_hash"] == free_text_scrub.scrubbed_hash(out)


def test_a_writer_on_the_same_text_is_scrubbed_but_not_fenced():
    scope = _Scope()
    req = LLMRequest(system_prompt="Write.", user_prompt=LOOSE["text"], stage="t9_write")
    out = scrub_for_stage(req, scope, role="writer")
    assert out.user_prompt == LOOSE["text"] and "fence" not in scope.extra["pii_scrub"]


def test_a_tenant_judge_on_a_stage_not_marked_free_text_is_scrubbed_and_fenced():
    req = LLMRequest(system_prompt="Judge.", user_prompt="Lead guest: Lena Okafor, passport C1234567.",
                     stage="s1_judge")
    assert scrub_for_stage(req, _Scope(), role="judge") is req                 # platform content: untouched
    scope = _Scope()
    out = scrub_for_stage(req, scope, role="judge", tenant_bound=True)
    assert out.user_prompt == "Lead guest: [name], passport [passport]."
    assert scope.extra["pii_scrub"]["fence"] == {"mode": "refuse", "status": "clean"}
    assert scope.extra["pii_scrub"]["redacted"] == {"[name]": 1, "[passport]": 1}


def test_a_fence_that_cannot_run_refuses_fail_closed(monkeypatch):
    def boom(text):
        raise RecursionError("fence could not run")
    monkeypatch.setattr(pii_fence, "traps", boom)
    scope = _Scope()
    req = LLMRequest(system_prompt="Judge.", user_prompt="a clean note", stage="t2_judge")
    with pytest.raises(FreeTextScrubFailed) as e:
        scrub_for_stage(req, scope, role="judge")
    assert not isinstance(e.value, PiiFenceRefused)
    assert scope.extra["pii_scrub"]["status"] == "failed"


# ── through the gateway ─────────────────────────────────────────────────────────────────────────────────────────────

@pytest.fixture
def world(monkeypatch):
    from shared.llm_client import catalog, vendor_route
    from tests.unit.test_aa1113_free_text_scrub import _RecordingWorld
    hook = vendor_route.circuit_open
    w = _RecordingWorld(monkeypatch)
    yield w
    w.reset()
    catalog.invalidate()
    vendor_route.circuit_open = hook


@pytest.fixture
def ledger(monkeypatch):
    rows: list = []

    async def record_calls(rows_):
        rows.extend(rows_)
    monkeypatch.setattr(call_log, "record_calls", lambda rows: record_calls(rows))
    return rows


def _stage(monkeypatch, stage, role):
    cfg = StageConfig(stage=stage, role=role, provider="claude", model_id="gpt-6-luna", account_route="acc3")
    monkeypatch.setattr("shared.llm_client.client.get_stage_config_sync", lambda s: cfg)


def test_a_judge_call_with_a_trap_left_is_refused_with_one_0_usd_row(world, monkeypatch, ledger):
    _stage(monkeypatch, "t2_judge", "judge")
    with pytest.raises(PiiFenceRefused):
        world.generate(stage="t2_judge", system_prompt="Judge the note.", user_prompt=LOOSE["text"])
    assert world.calls == [] and world.sent == []                            # nothing was sent
    call_log.wait_for_pending_writes()
    assert len(ledger) == 1
    row = ledger[0]
    assert (row["status"], row["error_class"], row["cost_usd"]) == ("refused", OTHER, 0.0)
    assert row["stage"] == "t2_judge" and row["attempt_no"] is None
    receipt = row["quality_signal"]["pii_scrub"]
    assert receipt["version"] == free_text_scrub.VERSION and receipt["status"] == "scrubbed"
    assert receipt["fence"] == {"mode": "refuse", "status": "refused", "traps": {pii_fence.LOOSE_LABEL: 1}}
    assert LOOSE["value"] not in json.dumps(row, default=str)


def test_a_name_type_switched_off_never_reaches_a_judge(world, monkeypatch, ledger):
    _stage(monkeypatch, "t2_judge", "judge")
    _settings(monkeypatch, **{pii_fence.SCRUB_TYPES: ["address"], pii_fence.FENCE_MODE: "redact"})
    world.generate(stage="t2_judge", system_prompt="Judge the note.", user_prompt="Lead guest: Lena Okafor.")
    assert len(world.sent) == 1
    assert "Lena Okafor" not in world.sent[0] and "[name]" in world.sent[0]


def test_a_tenant_judge_call_is_scrubbed_even_off_the_free_text_stages(world, monkeypatch, ledger):
    _stage(monkeypatch, "s1_judge", "judge")
    note = "Lead guest: Lena Okafor, home address: 14 Quill Row, Easton 2041"
    with call_log.bind_tenant(TENANT):
        world.generate(stage="s1_judge", system_prompt="Judge the note.", user_prompt=note)
    world.generate(stage="s1_judge", system_prompt="Judge the note.", user_prompt=note)
    assert len(world.sent) == 2
    assert "Lena Okafor" not in world.sent[0] and "Quill Row" not in world.sent[0]
    assert "[name]" in world.sent[0] and "[address]" in world.sent[0]
    assert "Lena Okafor" in world.sent[1]                                     # the platform call: unchanged


def test_a_writer_call_bound_to_a_tenant_is_not_fenced(world, monkeypatch, ledger):
    _stage(monkeypatch, "s1_generate", "writer")
    with call_log.bind_tenant(TENANT):
        world.generate(stage="s1_generate", system_prompt="Write.", user_prompt="Lead guest: Lena Okafor")
    assert "Lena Okafor" in world.sent[0]


# ── the settings registry ───────────────────────────────────────────────────────────────────────────────────────────

def test_every_key_is_on_platform_settings_with_its_guide_and_the_code_defaults():
    from api.services import settings_registry as reg
    shown = {d.key for d in reg._app_definitions("cis", "ai")}
    assert set(pii_fence.ALL) <= shown
    for key in pii_fence.ALL:
        out = reg._definition_out(settings.definition(key))
        assert out["scope_kind"] == "platform" and out["enforced"] is True and out["env_override"] is None, key
        assert all(out["guide"][lang].get(f) for lang in ("en", "vi")
                   for f in ("what", "raise", "lower", "when", "example")), key
    assert settings.definition(pii_fence.SCRUB_TYPES).allowed_values == pii_fence.SCRUB_TYPE_NAMES
    assert settings.get(pii_fence.SCRUB_TYPES) == list(pii_fence.SCRUB_TYPE_NAMES)
    assert settings.definition(pii_fence.FENCE_ROLES).allowed_values == pii_fence.ROLES
    assert settings.get(pii_fence.FENCE_ROLES) == list(pii_fence.DEFAULT_ROLES)
    assert settings.definition(pii_fence.FENCE_MODE).allowed_values == pii_fence.MODES
    assert settings.get(pii_fence.FENCE_MODE) == pii_fence.REFUSE
    assert settings.get(pii_fence.FENCE_STAGE_MODES) == {}
