-- Migration 537: AA-1404 (S311, scope change of the tech lead, owner agenda item 1) — the setting
-- cis.content.review.policy_assignee: who rewords the Review Queue rows the elephant-riding detector holds.
--
-- Why. The elephant-riding hold is not a business-owner decision: the content writer adjusts a few words so the tour
-- fits the animal-interaction policy, then the tour follows the normal review and publish. The AA-1404 code PR routes
-- the pending policy rows to one person (the daily review_assignment_tick pass), moves the rows the pass gave the
-- business owner before to that person once (audited, actor system:auto_assign, reason policy_reword; a hand
-- assignment is never moved), and clears the policy marker when a saved draft of the row's version no longer offers
-- riding. Who gets the rows is policy (tech lead S279: an administrator-edited setting, audited), never a code literal.
--
-- What:
--   1. One row in shared.setting_definition (seed block below, read by scripts/settings/gen_compiled_defaults.py into
--      shared/settings/compiled_defaults.json in this PR), app cis, area content, scope platform, single approval (no
--      money involved), no evidence, no env override, enforced (services/quality/review_settings.py names the key):
--        cis.content.review.policy_assignee   enum content_writer (default) | platform_owner | none
--      content_writer = the active staff member holding the CIS role of the "Content + B2B desk" people-role preset
--      (content_b2b_desk, CIS 532); none, or nobody fitting = the rows stay unassigned and are only counted.
--      Plain label and EN + VI operator guide (CIS 416 rule).
--   2. A post-check, and register 537.
--
-- Behaviour on apply. None for running code: nothing on main reads the key until the AA-1404 code PR ships. No data
-- changes. DM-6.1: no personal data. DM-7.1: no new table.
--
-- Class: CONTRACT (root ADR 0017 decision 3; no migrate directive line): a config row INSERTed into an existing table.
-- Applied on Dev by Infra Migration Apply when every job table is idle (root ADR 0017a). MIG-4: this migration-only PR
-- (with CIS 536 of AA-1409, one batch, and the key in services/quality/review_settings.py), then the code PR.
--
-- Number. 537 = CIS main max (535) + 2 on 11/12/2026 (536 is the AA-1409 file of the same PR). If the owner main max
-- differs at merge, renumber both: git grep '537_' and "'537'" (this file, compiled_defaults.json's _generated line,
-- docs/implementation-notes/AA-1404*.md, tests/integration/test_aa1404_migration_537.py).
--
-- Locks. One INSERT ... ON CONFLICT of one row (the definition guard trigger allows the file's role, cis_owner).
-- lock_timeout 5s. Idempotent, one transaction, self-registering.
--
-- Rollback (a NEW forward migration, after the code PR is reverted): DELETE the key's value rows, then the key.

BEGIN;
SET LOCAL lock_timeout = '5s';

DO $$
BEGIN
    IF to_regclass('shared.setting_definition') IS NULL THEN
        RAISE EXCEPTION 'migration 537: shared.setting_definition missing (apply 407 first)';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM information_schema.columns
                    WHERE table_schema = 'shared' AND table_name = 'setting_definition' AND column_name = 'guide') THEN
        RAISE EXCEPTION 'migration 537: shared.setting_definition.guide missing (apply 416 first)';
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
{"key": "cis.content.review.policy_assignee", "app": "cis", "area": "content", "label": "Review Queue: who rewords elephant-riding tours", "description": "Who gets the pending Review Queue rows held by the elephant-riding detector, to reword the highlighted passage so the tour no longer offers riding an elephant; after the rewording the row follows the normal approve and publish. content_writer = the active staff member holding the CIS role of the people-role preset Content + B2B desk (content_b2b_desk; the oldest account when several); platform_owner = the oldest active platform owner; none = nobody. When the chosen person is missing, inactive or cannot review (no review.act), the rows stay unassigned and are only counted. The daily review assignment pass (job review_assignment_tick) gives new rows to this person, due cis.content.review.due_days later, and moves the rows it assigned before to someone else (an assignment a person made is never moved). These rows never count in the reviewer reminder. Read by services/quality/policy_reword.py.", "value_type": "enum", "unit": null, "min_value": null, "max_value": null, "allowed_values": ["content_writer", "platform_owner", "none"], "default_value": "content_writer", "scope_kind": "platform", "impact": "medium", "approval": "single", "evidence_required": false, "env_override": null, "cache_s": 60, "enforced": true, "guide": {"en": {"what": "The person who rewords tours that offer riding an elephant, so they fit the animal-interaction policy. The Review Queue gives these tours to this person once a day, and their Today page lists them as tours to reword.", "raise": "content_writer: the content writer (the staff member with the Content + B2B desk role set) rewords them, as the tech lead decided.", "lower": "platform_owner: the tech lead gets them, for example while nobody holds the content writer role; none: nobody gets them and they are only counted.", "when": "Switch away from content_writer only while nobody can write content; switch back when someone holds the role again.", "example": "With the default content_writer, a tour held for elephant riding on Tuesday is on the content writer's Today list on Wednesday morning, due a few days later."}, "vi": {"what": "Người viết lại các tour có hoạt động cưỡi voi để tour phù hợp chính sách về tương tác với động vật. Review Queue giao các tour này cho người đó mỗi ngày một lần, và trang Today của họ liệt kê chúng là tour cần viết lại.", "raise": "content_writer: người viết nội dung (nhân viên có bộ vai trò Content + B2B desk) viết lại các tour này, đúng như trưởng nhóm kỹ thuật đã quyết định.", "lower": "platform_owner: trưởng nhóm kỹ thuật nhận các tour này, ví dụ khi không ai giữ vai trò người viết nội dung; none: không ai nhận và chúng chỉ được đếm.", "when": "Chỉ đổi khỏi content_writer khi không ai viết nội dung được; đổi lại khi đã có người giữ vai trò đó.", "example": "Với mặc định content_writer, một tour bị giữ vì cưỡi voi vào thứ Ba sẽ nằm trong danh sách Today của người viết nội dung vào sáng thứ Tư, với hạn vài ngày sau."}}}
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
                    WHERE key IN ('cis.content.review.policy_assignee')
                      AND approval = 'single' AND enforced AND value_type = 'enum'
                      AND allowed_values = '["content_writer", "platform_owner", "none"]'::jsonb
                      AND default_value = '"content_writer"'::jsonb AND shared.setting_guide_complete(guide)) THEN
        RAISE EXCEPTION 'migration 537: the policy assignee setting is not the row of this file';
    END IF;
END $$;

INSERT INTO shared.schema_versions (version, applied_at, description)
VALUES ('537', now(), 'AA-1404: setting cis.content.review.policy_assignee (who rewords elephant-riding tours)')
ON CONFLICT (version) DO NOTHING;

COMMIT;
