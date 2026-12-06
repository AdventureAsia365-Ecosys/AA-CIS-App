"""AA-1002 (gateway slice S1) — migration 304 (connection registry, model deployments, widened CHECKs) against real
Postgres.

conftest applies every migration, 304 included. These tests run the file again directly (errors NOT swallowed): from
the pre-304 state, twice (idempotent), then check the CHECKs, the grants, and that the backfill describes the paths
today's code takes (the first enabled deployment of every catalog model is the account / wire id the gateway calls).
Every test leaves the post-304 state behind.
"""
import os
import sys

import psycopg2
import psycopg2.extras
import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
sys.path.insert(0, os.path.dirname(__file__))
from _acc2_routes import candidates_off_routes  # noqa: E402
from conftest import DB_HOST, DB_NAME, DB_PASS, DB_PORT, DB_USER  # noqa: E402

from shared.llm_client import bedrock_satellite  # noqa: E402
from shared.llm_client.catalog import LEGACY_KEYS, _row_to_model  # noqa: E402
from shared.llm_client.connections import check_base_url, check_secret_name  # noqa: E402

MIGRATION = os.path.join(os.path.dirname(__file__), "..", "..", "api", "migrations",
                         "304_llm_connection_deployment.sql")
OLD_CHECKS = {
    ("llm_model_catalog", "llm_model_catalog_provider_check"): "CHECK (provider IN ('bedrock', 'openai', 'typesafe'))",
    ("llm_model_catalog", "llm_model_catalog_api_style_check"):
        "CHECK (api_style IN ('anthropic_native', 'converse', 'openai_chat', 'embed', 'decide'))",
    ("spend_budget", "spend_budget_provider_check"):
        "CHECK (provider IN ('dfs', 'bedrock', 'openai', 'jev', 'geocoder'))",
}
LEGACY_ACC3 = {"haiku": bedrock_satellite._PROFILE_ID_HAIKU, "sonnet": bedrock_satellite._PROFILE_ID_SONNET}


def _run(c):
    # AA-1017: 304's closing guard refuses a secret outside aa-llm/, and 322 seeds the typesafe / dataforseo / geoapify
    # rows (aa-cis/<env>/<kind> secrets). They leave before a 304 re-run; LATER (322) puts them back.
    c.execute("DO $$ BEGIN IF to_regclass('shared.llm_provider_connection') IS NOT NULL THEN "
              "DELETE FROM shared.llm_provider_connection WHERE kind NOT IN "
              "('bedrock', 'anthropic', 'openai', 'azure_openai', 'mock'); END IF; END $$")
    # AA-1154 A1 (S292): 304's CHECK has no 'llm'; 487's stage budget row leaves before a 304 re-run, LATER puts it back
    c.execute("DELETE FROM shared.spend_budget WHERE provider = 'llm'")
    c.execute(open(MIGRATION, encoding="utf-8").read())


# AA-1002 S4: 309 (shared.llm_provider_health, FK to the connection) and 310 (the admin edit grant) build on 304's
# tables; S10: 317 (shared.llm_connection_cost_policy + shared.llm_cost_reconcile, FKs to the connection) too;
# AA-1017: 320 (llm_model_deployment.api_style, the health class 'truncated') and 322 (the connection v2 columns,
# CHECKs, seeds and the D9 revoke of 310's secret / endpoint grant) build on the tables _undo drops.
# _undo drops them first and the fixture puts them back, so later modules see the post-322 state. 324 (the acc2
# candidate models, catalogued under 320's families) leaves with the deployment table and comes back last.
LATER = [os.path.join(os.path.dirname(MIGRATION), f) for f in
         ("309_llm_provider_health.sql", "310_llm_connection_admin_edit_grant.sql",
          "317_llm_connection_cost_policy_reconcile.sql", "320_llm_registry_v2_families_params.sql",
          "322_provider_connection_v2.sql", "324_llm_acc2_candidate_models.sql",
          # AA-1024: 337 records the Llama 4 capabilities on the rows 324 re-creates
          "337_llm_llama4_structured_prompt_mode.sql",
          # AA-1025 A7: 304 re-adds spend_budget_provider_check without 'llm'; 340 widens it again, so every module
          # that runs after this one sees the live CHECK (S264: two CI rounds failed on the stale one)
          "340_spend_budget_central_llm_scopes.sql",
          # AA-1025 B3 / B5: 342's tables reference the connection table (dropped by _undo); 343 re-sets the vendor
          # API balance source on the rows 322 re-creates
          "342_provider_health_and_credit_ledger.sql", "343_vendor_api_balance_from_ledger.sql",
          # AA-1025 H2: 348's capacity table references the connection table (dropped by _undo)
          "348_llm_capacity_limit.sql",
          # AA-1026 (S267): 367's probe-state columns and acc3 candidate rows live on the deployment table _undo drops
          "367_llm_candidate_models_probe_state.sql",
          # AA-1042 (S268): 370 grants cis_app UPDATE on the deployment priority and switches the gpt-4.1 row off
          "370_llm_route_control_versions.sql",
          # AA-1042 (S269): 376's Anthropic API rows live on the deployment table _undo drops; its catalog rows
          # (provider anthropic) leave with _undo, as the pre-304 provider CHECK refuses them
          "376_llm_anthropic_api_catalog_fallbacks.sql",
          # AA-1095 (S278): 406's acc1 connection, cost policy and deployments live on the tables _undo drops, and its
          # account env CHECK replaces 304's
          "406_llm_acc1_bedrock_connection.sql",
          # AA-1143 (S285): 455's budget rows reference the connection table (dropped by _undo); empty in the replay
          "455_aa1143_connection_budget_rows.sql",
          # AA-1154 A1 (S292): 487's spend_budget row has provider 'llm', which 304's CHECK refuses; _undo parks it and
          # this re-run (after 340 widens the CHECK again) puts it back
          "487_aa1154_ops_assist_stage_and_budget.sql")]
# AA-1024 l22 (G8): every migration after 304 that names a table _undo drops (or 304's catalog capabilities column)
# is in LATER above or here, with the reason it need not be re-run; tests/unit/test_aa1024_replay_later_list.py fails
# on a new one in neither list (lessons S259..S270: a new FK / CHECK / grant / row on these tables broke this module
# in CI six times). These were on main when the guard came in (S271) and this module passed without re-running them.
NOT_LATER = {
    "306_llm_anthropic_deployments.sql": "on main before the G8 guard (S271); this module passes without it",
    "307_llm_model_alias.sql": "on main before the G8 guard (S271); this module passes without it",
    "311_llm_stage_allowed_scopes.sql": "on main before the G8 guard (S271); this module passes without it",
    "319_llm_ledger_v2.sql": "on main before the G8 guard (S271); this module passes without it",
    "323_llm_contract_views.sql": "on main before the G8 guard (S271); this module passes without it",
    "327_llm_routes_converse_keys_writer_scopes.sql": "on main before the G8 guard (S271); this module passes without it",
    "329_embedding_reembed_tools_titan_fallback.sql": "on main before the G8 guard (S271); this module passes without it",
    "331_llm_judge_validate_acc2_fallback.sql": "on main before the G8 guard (S271); this module passes without it",
    "332_llm_tenant_judge_validate_acc2_fallback.sql": "on main before the G8 guard (S271); this module passes without it",
    "333_llm_judge_validate_acc2_before_openai.sql": "on main before the G8 guard (S271); this module passes without it",
    "335_llm_segment_research_stages.sql": "on main before the G8 guard (S271); this module passes without it",
    "339_llm_place_dedupe_acc2_maverick.sql": "on main before the G8 guard (S271); this module passes without it",
    "341_llm_gateway_view_routing_health.sql": "on main before the G8 guard (S271); this module passes without it",
    "344_llm_tenant_writers_openai_last.sql": "on main before the G8 guard (S271); this module passes without it",
    "350_llm_gateway_view_stage_params.sql": "on main before the G8 guard (S271); this module passes without it",
    "366_llm_family_fallback_chains.sql": "on main before the G8 guard (S271); this module passes without it",
    "382_llm_gpt6_luna_min_output_tokens.sql": "on main before the G8 guard (S271); this module passes without it",
    "383_llm_w0_remove_uncalibrated_rungs.sql": "on main before the G8 guard (S271); this module passes without it",
    # AA-1113 (S284): contract views only (catalog.v_llm_connection_cap_v1 + columns appended to
    # v_llm_gateway_config_v1, like 323 / 341 / 350); this module never reads them.
    "452_aa1113_connection_cap_views.sql": "catalog contract views only, like 323/341/350; this module passes "
                                           "without it",
    # AA-1113 (S284): one settings row (cis.spend.connection_provider_budget_usd); the connection table is only named
    # in a comment.
    "453_aa1113_connection_provider_budget_setting.sql": "a settings row only; the connection table is named in a "
                                                         "comment",
    # AA-1143 (S285): the conftest replay skips 456 (catalog recipe) but for its settings row;
    # test_aa1143_migration_455_456 applies it the DB Migrate way and undoes it, so this module never sees its rows.
    "456_aa1143_connection_budget_seed_and_cap_v2.sql": "skipped by the conftest replay (catalog recipe); "
                                                        "test_aa1143_migration_455_456 applies and undoes it",
    # AA-1280 (S306): 526 seeds tripplanner budget rows only on a connection that already has a total row, which the
    # replay never writes (456's seed is skipped), and edits one settings definition: on the replay DB it writes nothing
    # these tables hold; test_aa1280_migration_526 runs it on invented connections in a rolled-back transaction.
    "526_aa1280_tripplanner_connection_shares.sql": "writes budget rows only where a total exists (never in the "
                                                     "replay); test_aa1280_migration_526 covers it",
}
# AA-1042 (S269): the Opus 4.6 / 4.5 candidates CIS 376 switches on for their Anthropic API row (acc3 rows stay off).
API_ONLY_376 = {"opus-4-6": "claude-opus-4-6", "opus-4-5": "claude-opus-4-5-20251101"}
# The LLM connection kinds of 304 (322 adds typesafe, dataforseo, geoapify and bedrock_guardrails rows).
LLM_KINDS = ("bedrock", "anthropic", "openai", "azure_openai", "mock")


def _run_later(c):
    for path in LATER:
        if path.endswith("324_llm_acc2_candidate_models.sql"):
            with candidates_off_routes(c):      # AA-1026 I6: 331 / 332 routes name 324's models; 324's guard refuses
                c.execute(open(path, encoding="utf-8").read())
        elif path.endswith("367_llm_candidate_models_probe_state.sql"):
            # AA-1042 (S269): 376 switched the Opus 4.6 / 4.5 candidates on; 367's guard counts them disabled, and the
            # 376 re-run below switches them on again
            c.execute("UPDATE shared.llm_model_catalog SET enabled = false, updated_by = 'migration-367-aa1026' "
                      "WHERE model_key IN ('opus-4-6', 'opus-4-5') AND updated_by = 'migration-376-aa1042'")
            c.execute(open(path, encoding="utf-8").read())
        else:
            c.execute(open(path, encoding="utf-8").read())


@pytest.fixture
def cur():
    conn = psycopg2.connect(host=DB_HOST, port=DB_PORT, dbname=DB_NAME, user=DB_USER, password=DB_PASS)
    conn.autocommit = True
    c = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    _run(c)                               # other modules may have deleted catalog rows (cascade): back to post-304
    try:
        yield c
    finally:
        c.execute("ROLLBACK")
        c.execute("DELETE FROM shared.llm_model_deployment WHERE model_key LIKE 'zz-aa1002%'")
        c.execute("DELETE FROM shared.llm_model_catalog WHERE model_key LIKE 'zz-aa1002%'")
        c.execute("DELETE FROM shared.llm_provider_connection WHERE connection_key LIKE 'zz-aa1002%'")
        c.execute("DELETE FROM shared.spend_budget WHERE scope = 'job:zz_aa1002'")
        _run(c)
        _run_later(c)
        conn.close()


def _undo(c):
    """The pre-304 state: no new tables, no capabilities column, the 181 / 169 / 226 CHECKs, 304 unregistered."""
    c.execute("DROP VIEW IF EXISTS shared.llm_connection_budget_current")  # 455: over the budget table
    c.execute("DROP TABLE IF EXISTS shared.llm_connection_budget")        # 455: references the connection table
    c.execute("DELETE FROM shared.schema_versions WHERE version = '455'")
    c.execute("DROP TABLE IF EXISTS shared.llm_capacity_limit")           # 348: references the connection table
    c.execute("DELETE FROM shared.schema_versions WHERE version = '348'")
    c.execute("DROP TABLE IF EXISTS shared.provider_credit_topup")        # 342: references the connection table
    c.execute("DROP TABLE IF EXISTS shared.provider_health")              # 342: references the connection table
    c.execute("DELETE FROM shared.schema_versions WHERE version IN ('342', '343')")
    c.execute("DROP TABLE IF EXISTS shared.llm_cost_reconcile")           # 317: references the connection table
    c.execute("DROP TABLE IF EXISTS shared.llm_connection_cost_policy")   # 317: references the connection table
    c.execute("DROP TABLE IF EXISTS shared.llm_provider_health")          # 309: references the connection table
    c.execute("DELETE FROM shared.schema_versions WHERE version IN ('309', '310', '317', '322')")
    c.execute("DROP TABLE IF EXISTS shared.llm_model_deployment")
    # 324's rows (333 / AA-1026 re-signs the llama4-scout row when it records the model's forced tool choice, 337 /
    # AA-1024 both Llama 4 rows when it records their structured output mode)
    c.execute("DELETE FROM shared.llm_model_catalog "
              "WHERE updated_by IN ('migration-324-aa1017', 'migration-333-aa1026', 'migration-337-aa1024', "
              "'migration-367-aa1026', 'migration-376-aa1042')")
    c.execute("DELETE FROM shared.schema_versions WHERE version IN ('324', '367', '376')")
    c.execute("DROP TABLE IF EXISTS shared.llm_provider_connection")
    c.execute("ALTER TABLE shared.llm_model_catalog DROP COLUMN IF EXISTS capabilities")
    for (table, name), check in OLD_CHECKS.items():
        c.execute(f"ALTER TABLE shared.{table} DROP CONSTRAINT IF EXISTS {name}")
        c.execute(f"ALTER TABLE shared.{table} ADD CONSTRAINT {name} {check}")
    c.execute("DELETE FROM shared.schema_versions WHERE version = '304'")


def _profiles(c):
    # 324's catalog rows leave with _undo (they come back with LATER), so they are not part of 304's profiles
    c.execute("SELECT model_key, bedrock_profile_ids FROM shared.llm_model_catalog "
              "WHERE updated_by NOT IN ('migration-324-aa1017', 'migration-333-aa1026', 'migration-337-aa1024', "
              "'migration-367-aa1026', 'migration-376-aa1042') "
              "ORDER BY model_key")
    return [(r["model_key"], r["bedrock_profile_ids"]) for r in c.fetchall()]


def _deployments(c):
    # the rows 304 writes: 306 (AA-1002 S2) adds anthropic-direct seeds and 324 (AA-1017) the acc2 candidate models,
    # rows a 304 re-run does not recreate; 370 (AA-1042) switches the retired gpt-4.1 row off, which a 304 re-run from
    # the pre-304 state seeds on again (LATER puts 370 back)
    c.execute("SELECT model_key, connection_key, wire_id, priority, enabled, origin "
              "FROM shared.llm_model_deployment "
              "WHERE updated_by NOT IN ('migration-306-aa1002', 'migration-324-aa1017', 'migration-367-aa1026', "
              "'migration-376-aa1042', 'migration-406-aa1095') "
              "AND model_key <> 'gpt-4.1' "
              "ORDER BY model_key, priority, connection_key")
    return [tuple(r.values()) for r in c.fetchall()]


def _insert_conn(c, **kw):
    row = dict(connection_key="zz-aa1002-x", kind="anthropic", auth_mode="api_key", label="t",
               data_scope="vendor_direct", enabled=False, updated_by="test")
    row.update(kw)
    cols = ", ".join(row)
    c.execute(f"INSERT INTO shared.llm_provider_connection ({cols}) VALUES ({', '.join(['%s'] * len(row))})",
              list(row.values()))


# ── the file ───────────────────────────────────────────────────────────────────────────────────────────────────────

def test_applies_from_the_pre_304_state_twice_and_keeps_bedrock_profile_ids(cur):
    before_profiles = _profiles(cur)
    before = _deployments(cur)
    _undo(cur)
    _run(cur)
    first = _deployments(cur)
    _run(cur)                                       # second run: no change, no error
    assert _deployments(cur) == first == before
    assert _profiles(cur) == before_profiles        # TripPlanner's column untouched
    cur.execute("SELECT 1 FROM shared.schema_versions WHERE version = '304'")
    assert cur.fetchone()


def test_rerun_keeps_an_admin_edit(cur):
    cur.execute("UPDATE shared.llm_provider_connection SET label = 'edited', updated_by = 'admin' "
                "WHERE connection_key = 'acc2'")
    cur.execute("UPDATE shared.llm_model_deployment SET priority = 5, origin = 'admin' "
                "WHERE model_key = 'cohere-embed-v4' AND connection_key = 'acc2'")
    _run(cur)
    cur.execute("SELECT label FROM shared.llm_provider_connection WHERE connection_key = 'acc2'")
    assert cur.fetchone()["label"] == "edited"
    cur.execute("SELECT priority FROM shared.llm_model_deployment "
                "WHERE model_key = 'cohere-embed-v4' AND connection_key = 'acc2'")
    assert cur.fetchone()["priority"] == 5
    cur.execute("UPDATE shared.llm_provider_connection SET label = 'Bedrock, main account (task role)', "
                "updated_by = 'migration-304-aa1002' WHERE connection_key = 'acc2'")
    cur.execute("UPDATE shared.llm_model_deployment SET priority = 20, origin = 'bedrock_profile' "
                "WHERE model_key = 'cohere-embed-v4' AND connection_key = 'acc2'")


# ── seeds and backfill = today's paths ─────────────────────────────────────────────────────────────────────────────

def test_seeded_connections(cur):
    cur.execute("SELECT * FROM shared.llm_provider_connection ORDER BY connection_key")
    rows = {r["connection_key"]: r for r in cur.fetchall() if r["kind"] in LLM_KINDS}
    assert set(rows) >= {"acc3", "acc2", "openai-direct", "anthropic-direct", "bedrock-llm-org"}
    assert {k for k, r in rows.items() if r["enabled"]} == {"acc3", "acc2", "openai-direct"}
    acc3 = rows["acc3"]
    assert (acc3["role_name"], acc3["external_id"], acc3["region"], acc3["account_id"], acc3["account_id_env"]) == (
        "AA3-Bedrock-Invoker", bedrock_satellite.ACC3_EXTERNAL_ID, bedrock_satellite.ACC3_REGION, None,
        "BEDROCK_ACCT_PRIMARY")
    assert rows["openai-direct"]["credential_env"] == "OPENAI_API_KEY"
    for r in rows.values():
        check_secret_name(r["secret_name"])
        check_base_url(r["kind"], r["base_url"])


def test_first_enabled_deployment_is_the_path_the_gateway_takes_today(cur):
    cur.execute("SELECT * FROM shared.llm_model_catalog ORDER BY model_key")
    models = [_row_to_model(r) for r in cur.fetchall()]
    cur.execute("SELECT model_key, connection_key, wire_id FROM shared.llm_model_deployment "
                "WHERE enabled ORDER BY model_key, priority, connection_key")
    first: dict = {}
    for r in cur.fetchall():
        first.setdefault(r["model_key"], (r["connection_key"], r["wire_id"]))
    checked = 0
    for m in models:
        if not m.enabled and m.model_key not in first:
            continue                                         # AA-1026: a disabled candidate (CIS 367), no path
        if m.provider == "typesafe":
            assert m.model_key not in first                  # Jev stays outside the registry in S1
            continue
        if m.model_key in LEGACY_KEYS and m.provider == "bedrock":
            expected = ("acc3", LEGACY_ACC3[m.model_key])    # _legacy_chain -> invoke_claude constants
        elif m.provider == "openai":
            expected = ("openai-direct", m.wire_model or m.model_key)   # _call_openai
        elif m.api_style == "anthropic_messages":
            expected = ("anthropic-direct", m.wire_model)           # AA-1042 (CIS 376): reached only by the API
        elif m.model_key in API_ONLY_376:
            expected = ("anthropic-direct", API_ONLY_376[m.model_key])   # CIS 376: the acc3 candidate rows stay off
        else:
            account = m.account_for(None)                     # _call_catalog_model / embed
            expected = (account, m.bedrock_profile_ids[account]) if account else None
        assert first.get(m.model_key) == expected, m.model_key
        checked += 1
    assert checked >= 10


def test_acc2_deployments_are_enabled_only_where_the_code_calls_acc2(cur):
    # 304: embeddings only. AA-1017 (324): the acc2 candidate chat models (Converse on the task role, which the gateway
    # calls through bedrock_satellite.native_runtime since AA-1002 S3); every acc2 Claude row stays off.
    cur.execute("SELECT d.model_key, d.enabled, d.updated_by, m.api_style FROM shared.llm_model_deployment d "
                "JOIN shared.llm_model_catalog m USING (model_key) WHERE d.connection_key = 'acc2'")
    for r in cur.fetchall():
        expected = r["api_style"] == "embed" or (r["api_style"] == "converse"
                                                 and r["updated_by"] == "migration-324-aa1017")
        assert r["enabled"] == expected, r["model_key"]


def test_deleting_a_model_deletes_its_deployments(cur):
    cur.execute("BEGIN")
    cur.execute("DELETE FROM shared.llm_model_catalog WHERE model_key = 'sonnet-5'")
    cur.execute("SELECT count(*) AS n FROM shared.llm_model_deployment WHERE model_key = 'sonnet-5'")
    assert cur.fetchone()["n"] == 0
    cur.execute("ROLLBACK")


# ── CHECKs ─────────────────────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("fields", [
    dict(secret_name="aa-cis/dev/rds"),
    dict(secret_name="aa-llm/dev/../rds"),
    dict(base_url="http://api.anthropic.com"),
    dict(base_url="https://user@api.anthropic.com"),
    dict(kind="bedrock", auth_mode="task_role", region="us-west-1", data_scope="aws_only",
         base_url="https://bedrock.example.com"),
    dict(kind="vertex"),
    dict(kind="openai", auth_mode="assume_role"),
    dict(credential_env="AWS_SECRET_ACCESS_KEY"),
    dict(account_id_env="HOME"),
    dict(account_id="12345"),
    dict(enabled=True),                                               # api_key with no secret / env
    dict(kind="bedrock", auth_mode="assume_role", data_scope="aws_only", role_name="r", external_id="e",
         region="us-west-1", enabled=True),                           # no account
    dict(kind="bedrock", auth_mode="task_role", data_scope="aws_only", region="us-west-1",
         secret_name="aa-llm/dev/x"),                                 # task role holds no credential
    dict(connection_key="ZZ bad key"),
    dict(timeout_s=0),
    dict(data_scope="anywhere"),
])
def test_connection_checks_refuse(cur, fields):
    cur.execute("BEGIN")
    with pytest.raises(psycopg2.errors.CheckViolation):
        _insert_conn(cur, **fields)
    cur.execute("ROLLBACK")


def test_connection_checks_accept_a_complete_row(cur):
    _insert_conn(cur, secret_name="aa-llm/dev/zz-aa1002", base_url="https://api.anthropic.com", enabled=True)
    _insert_conn(cur, connection_key="zz-aa1002-b", kind="bedrock", auth_mode="assume_role", data_scope="aws_only",
                 account_id="123456789012", role_name="AA-LLM-Invoker", external_id="e", region="us-east-1",
                 enabled=True)


def test_widened_checks_take_the_new_values(cur):
    cur.execute("BEGIN")
    cur.execute("INSERT INTO shared.llm_model_catalog (model_key, label, vendor, provider, api_style, "
                "bedrock_profile_ids, callable_via, supports_temperature, enabled, updated_at, updated_by) VALUES "
                "('zz-aa1002-m', 'x', 'anthropic', 'anthropic', 'anthropic_messages', '{}', '{llm_client}', false, "
                "false, now(), 'test'), "
                "('zz-aa1002-r', 'x', 'openai', 'azure_openai', 'openai_responses', '{}', '{llm_client}', false, "
                "false, now(), 'test')")
    cur.execute("INSERT INTO shared.llm_model_deployment (model_key, connection_key, wire_id, origin, updated_by) "
                "VALUES ('zz-aa1002-m', 'anthropic-direct', 'claude-sonnet-4-6', 'admin', 'test')")
    cur.execute("INSERT INTO shared.spend_budget (provider, scope, per_run_usd, hard_stop, alert_pct, updated_by) "
                "VALUES ('anthropic', 'job:zz_aa1002', 1, true, 80, 'test')")
    cur.execute("ROLLBACK")
    cur.execute("BEGIN")
    with pytest.raises(psycopg2.errors.CheckViolation):
        cur.execute("UPDATE shared.llm_model_catalog SET capabilities = '[]'::jsonb WHERE model_key = 'haiku'")
    cur.execute("ROLLBACK")


# ── grants ─────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_cis_app_reads_only_and_the_tenant_pool_has_nothing(cur):
    for table in ("llm_provider_connection", "llm_model_deployment"):
        for role, expected in (("cis_app", {"SELECT"}), ("aa_app_user", set()), ("catalog_owner", set())):
            cur.execute("SELECT privilege_type FROM information_schema.role_table_grants "
                        "WHERE table_schema = 'shared' AND table_name = %s AND grantee = %s", (table, role))
            assert {r["privilege_type"] for r in cur.fetchall()} == expected, (table, role)
