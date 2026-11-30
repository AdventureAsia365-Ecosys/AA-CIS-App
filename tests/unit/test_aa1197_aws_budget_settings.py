"""AA-1197 item 4 (CIS 506) — the AWS budget per account, the AWS budget per App and the AWS credits left are settings
(api/services/aws_budget_settings.py), no longer code constants or worker env vars. No DB: shared.settings serves the
compiled defaults, a test value replaces settings.get."""
from datetime import date

import pytest

from api.services import aws_budget_settings as abs_
from api.services import cost_ops, settings_registry
from shared import settings


def _with(monkeypatch, values):
    real = settings.get
    monkeypatch.setattr(settings, "get", lambda key, tenant_id=None: values[key] if key in values
                        else real(key, tenant_id))


def test_the_defaults_are_the_old_code_defaults():
    assert abs_.aws_budgets() == {"acc2": 300.0, "acc3": 100.0}
    assert abs_.app_budgets() == {"cis": 90.0, "tripplanner": 10.0, "booking": 25.0, "crm": 35.0, "identity": 10.0,
                                  "shared": 120.0}
    assert abs_.credits() == {}
    for key in abs_.ALL:
        d = settings.definition(key)
        assert (d.area, d.value_type, d.env_override, d.enforced) == ("spend", "json", None, True)
        assert abs_.value_problem(key, d.default_value) is None


def test_the_account_keys_are_the_bill_keys():
    from shared.aws_client.cost_explorer import BILL_ACCOUNTS

    assert all(BILL_ACCOUNTS[k] == v for k, v in abs_.ACCOUNT_KEYS.items())


def test_no_env_var_is_read_any_more(monkeypatch):
    """The env vars the settings replaced change nothing (they leave Terraform later)."""
    for name, value in (("COST_OPS_AWS_BUDGETS_USD", "acc2=1"), ("COST_OPS_APP_BUDGETS_USD", "cis=1"),
                        ("COST_OPS_CREDITS_USD", "acc3=1@2026-12-31")):
        monkeypatch.setenv(name, value)
    assert cost_ops.aws_budgets() == {"acc2": 300.0, "acc3": 100.0}
    assert cost_ops.app_budgets()["cis"] == 90.0
    assert cost_ops.credits() == {}
    for attr in ("AWS_MONTHLY_BUDGET_USD", "AWS_BUDGET_ENV", "APP_MONTHLY_BUDGET_USD", "APP_BUDGET_ENV",
                 "CREDITS_ENV"):
        assert not hasattr(cost_ops, attr), attr


def test_an_approved_value_is_read_and_a_bad_entry_skipped(monkeypatch):
    _with(monkeypatch, {
        abs_.AWS_BUDGETS: {"infra": 350, "llm_fallback": "x", "zz": 1},
        abs_.APP_BUDGETS: {"booking": 30.5, "untagged": 9, "crm": -1},
        abs_.CREDITS: {"llm_fallback": {"usd": 120, "expires_on": "2026-12-31"}, "infra": {"usd": 5},
                       "zz": {"usd": 1}},
    })
    assert cost_ops.aws_budgets() == {"acc2": 350.0}
    assert cost_ops.app_budgets() == {"booking": 30.5}
    assert cost_ops.credits() == {"acc3": {"remaining_usd": 120.0, "expires_on": date(2026, 12, 31)},
                                  "acc2": {"remaining_usd": 5.0, "expires_on": None}}


def test_a_value_that_is_not_an_object_gives_nothing(monkeypatch):
    _with(monkeypatch, {abs_.AWS_BUDGETS: [1, 2], abs_.APP_BUDGETS: "x", abs_.CREDITS: [1]})
    assert cost_ops.aws_budgets() == {} and cost_ops.app_budgets() == {} and cost_ops.credits() == {}


def test_a_settings_failure_serves_the_compiled_default(monkeypatch):
    def boom(key, tenant_id=None):
        raise RuntimeError("settings down")
    monkeypatch.setattr(settings, "get", boom)
    assert cost_ops.aws_budgets() == {"acc2": 300.0, "acc3": 100.0}
    assert cost_ops.app_budgets()["shared"] == 120.0
    assert cost_ops.credits() == {}


@pytest.mark.parametrize("key,value,problem", [
    (abs_.AWS_BUDGETS, {"infra": 300}, None),
    (abs_.AWS_BUDGETS, {"acc2": 300}, "account must be one of"),
    (abs_.AWS_BUDGETS, {"infra": True}, "must be a number"),
    (abs_.AWS_BUDGETS, {"infra": 100001}, "between 0 and 100000"),
    (abs_.AWS_BUDGETS, [300], "value must be an object"),
    (abs_.APP_BUDGETS, {"cis": 0, "new_app-2": 5}, None),
    (abs_.APP_BUDGETS, {"CIS": 5}, "app tag must be lower case"),
    (abs_.APP_BUDGETS, {"untagged": 5}, "not untagged"),
    (abs_.APP_BUDGETS, {f"app{i}": 1 for i in range(21)}, "at most 20 entries"),
    (abs_.CREDITS, {}, None),
    (abs_.CREDITS, {"llm_fallback": {"usd": 10, "expires_on": "2026-12-31"}}, None),
    (abs_.CREDITS, {"llm_fallback": {"usd": 10}}, None),
    (abs_.CREDITS, {"llm_fallback": 10}, '"llm_fallback" must be {"usd"'),
    (abs_.CREDITS, {"llm_fallback": {"usd": 10, "note": "x"}}, '"llm_fallback" must be {"usd"'),
    (abs_.CREDITS, {"llm_fallback": {"usd": -1}}, "between 0 and 100000"),
    (abs_.CREDITS, {"llm_fallback": {"usd": 1, "expires_on": "31/12/2026"}}, "must be a date YYYY-MM-DD"),
    (abs_.CREDITS, {"acc3": {"usd": 1}}, "account must be one of"),
    (abs_.CREDITS, "x", "value must be an object"),
])
def test_value_problem(key, value, problem):
    got = abs_.value_problem(key, value)
    assert (got is None) if problem is None else (problem in (got or "")), got


def test_the_registry_refuses_a_bad_shape():
    assert settings_registry.shape_problem(abs_.AWS_BUDGETS, {"acc2": 1}) is not None
    assert settings_registry.shape_problem(abs_.CREDITS, {"llm_fallback": {"usd": 1, "expires_on": "x"}}) is not None
    assert settings_registry.shape_problem(abs_.APP_BUDGETS, {"cis": 95}) is None
    assert abs_.value_problem("cis.spend.other", {"x": 1}) is None
