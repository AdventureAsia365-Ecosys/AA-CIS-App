-- Migration 548: AA-1415 (S314) — the one policy value of the Sheet reconcile page, seeded in the platform settings
-- registry (CIS 407; tech lead S279: every threshold is a setting on Platform › Settings, never a code literal).
--
-- Why. The reconcile of the content team's tour sheets with the CIS tours was an offline command whose two score limits
-- were command options; it is now an admin page (AA Catalogue › Sheet reconcile). The score that makes a pair sure is
-- the sheet backfill's own gate (cis.content.sheet_backfill.min_match_score, CIS 546). The lowest score at which two
-- tours are the same tour had no setting: this is it.
--
-- What:
--   1. One row in shared.setting_definition (seed block below, read by scripts/settings/gen_compiled_defaults.py into
--      shared/settings/compiled_defaults.json in this PR), app cis, area content, scope platform, single approval, no
--      evidence, no env override, enforced (services/ingestion/policy.py names the key):
--        cis.content.sheet_reconcile.min_score   numeric 0.5-1, default 0.75 (the value of every reconcile so far)
--      with its plain label and its EN + VI operator guide (CIS 416 rule).
--   2. A post-check of the row, and register 548.
--
-- Behaviour on apply. None for running code: the reader ships with this file and serves the compiled default (0.75)
-- until the row exists. No data changes. DM-6.1: no personal data. DM-7.1: no new table.
--
-- Class: CONTRACT (root ADR 0017 decision 3; no migrate directive line): a config row INSERTed into an existing table
-- and a DO post-check. Applied on Dev by Infra Migration Apply when every job table is idle (root ADR 0017a). Shipped
-- WITH its reader (CIS 542 / 546 pattern of a settings seed: the Settings Lint reads a seeded key without its reader as
-- a dead setting), so no readiness raise to 548.
--
-- Number. 548 on 16/12/2026: CIS main max is 546, 547 is taken by another lane of this session. If the owner main max +
-- 1 differs at merge, renumber with tools/github/mig_number.py (this file, compiled_defaults.json's _generated line,
-- services/ingestion/policy.py, docs/implementation-notes/AA-1415.md, tests/integration/test_aa1415_migration_548.py).
--
-- Locks. One INSERT ... ON CONFLICT of one row (the definition guard trigger allows the file's role, cis_owner).
-- lock_timeout 5s. Idempotent, one transaction, self-registering.
--
-- Rollback (a NEW forward migration, after the reader is reverted): remove the key's value rows, then the key.

BEGIN;
SET LOCAL lock_timeout = '5s';

DO $$
BEGIN
    IF to_regclass('shared.setting_definition') IS NULL THEN
        RAISE EXCEPTION 'migration 548: shared.setting_definition missing (apply 407 first)';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM information_schema.columns
                    WHERE table_schema = 'shared' AND table_name = 'setting_definition' AND column_name = 'guide') THEN
        RAISE EXCEPTION 'migration 548: shared.setting_definition.guide missing (apply 416 first)';
    END IF;
END $$;

-- settings-seed:begin (scripts/settings/gen_compiled_defaults.py reads the JSON array of the dollar-quoted seed)
INSERT INTO shared.setting_definition
    (key, app, area, label, description, value_type, unit, min_value, max_value, allowed_values, default_value,
     scope_kind, impact, approval, evidence_required, env_override, cache_s, enforced, guide)
SELECT s.key, s.app, s.area, s.label, s.description, s.value_type, s.unit, s.min_value, s.max_value, s.allowed_values,
       s.default_value, s.scope_kind, s.impact, s.approval, s.evidence_required, s.env_override, s.cache_s, s.enforced,
       s.guide
  FROM jsonb_to_recordset($seed$
[
{"key": "cis.content.sheet_reconcile.min_score", "app": "cis", "area": "content", "label": "Sheet reconcile: same tour from this score", "description": "The lowest match score (0.5 to 1) at which the Sheet reconcile page reads a tour of the content team's sheets and a CIS tour as the same tour. The score is 80% the title, 15% the day count and 5% the country. Below it the sheet tour is listed as missing in CIS, with the closest CIS tour next to it. A pair between this score and the sheet backfill's match score is listed as a low-confidence match. The page only reads: no tour changes with this value. Read by api/services/sheet_reconcile_view.py through services/ingestion/policy.py.", "value_type": "numeric", "unit": "score", "min_value": 0.5, "max_value": 1, "allowed_values": null, "default_value": 0.75, "scope_kind": "platform", "impact": "low", "approval": "single", "evidence_required": false, "env_override": null, "cache_s": 60, "enforced": true, "guide": {"en": {"what": "How alike a sheet tour and a CIS tour must be for the Sheet reconcile page to count them as one tour.", "raise": "Fewer pairs count as the same tour; more sheet tours are listed as missing, some of them only because their title is written differently.", "lower": "Looser pairs count as the same tour; a tour that is really missing can be hidden behind another tour with a similar title.", "when": "Raise it when the page matches two different tours; lower it when tours you can see in CIS are listed as missing.", "example": "With the default of 0.75, a title that only drops its last words still matches when the day count is the same, while two different walks in one region do not."}, "vi": {"what": "Tour trong sheet và tour CIS phải giống nhau đến mức nào thì trang Đối chiếu sheet coi là một tour.", "raise": "Ít cặp được coi là cùng tour hơn; nhiều tour sheet hiện là còn thiếu, có tour chỉ vì tên viết khác.", "lower": "Cặp giống lỏng hơn cũng được coi là cùng tour; tour thật sự thiếu có thể bị che bởi một tour khác có tên gần giống.", "when": "Tăng khi trang ghép hai tour khác nhau; giảm khi tour đang có trong CIS lại hiện là còn thiếu.", "example": "Với mặc định 0,75, tên chỉ bị cắt mấy chữ cuối vẫn khớp khi số ngày giống nhau, còn hai chuyến đi bộ khác nhau trong cùng vùng thì không."}}}
]
$seed$::jsonb) AS s (key text, app text, area text, label text, description text, value_type text, unit text,
                      min_value numeric, max_value numeric, allowed_values jsonb, default_value jsonb, scope_kind text,
                      impact text, approval text, evidence_required boolean, env_override text, cache_s integer,
                      enforced boolean, guide jsonb)
ON CONFLICT (key) DO NOTHING;
-- settings-seed:end

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM shared.setting_definition
                    WHERE key = 'cis.content.sheet_reconcile.min_score'
                      AND app = 'cis' AND area = 'content' AND approval = 'single' AND enforced
                      AND shared.setting_guide_complete(guide)) THEN
        RAISE EXCEPTION 'migration 548: the sheet reconcile setting is not the row of this file';
    END IF;
END $$;

INSERT INTO shared.schema_versions (version, applied_at, description)
VALUES ('548', now(), 'AA-1415: the sheet reconcile match score setting (cis.content.sheet_reconcile.min_score)')
ON CONFLICT (version) DO NOTHING;

COMMIT;
