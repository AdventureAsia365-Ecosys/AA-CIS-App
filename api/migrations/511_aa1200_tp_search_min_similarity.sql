-- Migration 511: AA-1200 (S300, UI/UX audit M12a / TripPlanner F2) — the minimum match score of the TripPlanner planner
-- search, in the platform settings registry (CIS 407; tech lead S279: a policy value is a setting on Platform > Settings,
-- never a code literal or an env var alone).
--
-- Why. The planner search (/plan) is semantic: it embeds the visitor's words and ranks places by cosine distance, so it
-- always returns the nearest places, even for random letters ("zzqxw" showed "60 places match"). TripPlanner
-- (backend/browse/search.py) now drops places whose best similarity (1 - distance) is below this floor and shows a real
-- empty state when none is left.
--
-- What:
--   1. One row in shared.setting_definition (seed block below, read by scripts/settings/gen_compiled_defaults.py into
--      shared/settings/compiled_defaults.json in this PR), app tripplanner, area search, scope platform, impact low,
--      single approval, no evidence, no env override, enforced (read by AA-TripPlanner-Web through
--      catalog.v_app_settings_v1, CIS 415; its code default equals this seed, backend/tests/test_s279_settings.py):
--        tripplanner.search.min_similarity   numeric score, 0..0.9, default 0.35 (0 = no floor)
--      The seed row carries its plain label and its EN + VI operator guide (CIS 416 rule).
--      Default from a Dev measurement on 01/12/2026 (Cohere Embed v4, the search_query input type, nearest places of
--      geo.tour_place): 3 random-letter queries scored at most 0.278 (top 1); 5 real queries ("elephant sanctuary",
--      "sunrise trek", "street food", "temples", "kayaking") scored 0.437-0.494 (top 1) and 0.376-0.438 (top 10).
--      0.35 sits between the two with a margin on both sides.
--   2. Register 511.
--
-- Behaviour on apply. None for running code: no value row is seeded; TripPlanner serves its code default (0.35) until
-- the view lists the key, then the default here until an administrator changes it.
--
-- Class: CONTRACT (root ADR 0017 decision 3; no migrate directive line): a config row INSERTed into an existing table.
-- MIG-4: a migration-only PR, applied on Dev by Infra Migration Apply when the job tables are idle (ADR 0017a), then
-- the TripPlanner code PR (no readiness raise: the reader falls back to its code default). DM-6.1: no personal data.
-- DM-7.1: no new table.
--
-- Number. 511 = CIS main max (509) + 2 on 01/12/2026 (510 is AA-921's open PR). If the owner main max + 1 differs at
-- merge, renumber: git grep '511_' and "'511'" (this file, tests/integration/test_aa1200_migration_511.py,
-- tests/integration/test_aa1096_migration_414.py, tests/integration/test_aa1096_migration_415.py,
-- tests/unit/test_aa1096_tp_settings_seed.py and compiled_defaults.json; AA-TripPlanner-Web names CIS 511 in
-- backend/config.py, backend/shared/settings.py and backend/tests/test_s279_settings.py).
--
-- Locks. One INSERT of one row (the definition guard trigger allows the file's role, cis_owner). lock_timeout 5s.
--
-- Rollback (a new forward migration, after the TripPlanner code PR is reverted): DELETE the key's value rows first,
-- then the key.

BEGIN;
SET LOCAL lock_timeout = '5s';

-- settings-seed:begin (scripts/settings/gen_compiled_defaults.py reads the JSON array of the dollar-quoted seed)
INSERT INTO shared.setting_definition
    (key, app, area, label, description, value_type, unit, min_value, max_value, allowed_values, default_value,
     scope_kind, impact, approval, evidence_required, env_override, cache_s, enforced, guide)
SELECT s.key, s.app, s.area, s.label, s.description, s.value_type, s.unit, s.min_value, s.max_value, s.allowed_values,
       s.default_value, s.scope_kind, s.impact, s.approval, s.evidence_required, s.env_override, s.cache_s, s.enforced,
       s.guide
  FROM jsonb_to_recordset($seed$
[
{"key": "tripplanner.search.min_similarity", "app": "tripplanner", "area": "search", "label": "TripPlanner: minimum match score for planner search", "description": "The planner search on /plan ranks places by how close their text is to the visitor's words (semantic search, cosine similarity from 0 to 1). A place whose best score is below this value is not shown; when no place reaches it the planner says that nothing matched, keeps the words in the box and offers other searches, instead of showing the nearest but unrelated places. 0 shows every nearest place (no floor). Read by AA-TripPlanner-Web backend/browse/search.py through catalog.v_app_settings_v1.", "value_type": "numeric", "unit": "score", "min_value": 0, "max_value": 0.9, "allowed_values": null, "default_value": 0.35, "scope_kind": "platform", "impact": "low", "approval": "single", "evidence_required": false, "env_override": null, "cache_s": 30, "enforced": true, "guide": {"en": {"what": "How close a place must be to the visitor's search words before the planner shows it. Scores run from 0 (unrelated) to 1 (the same meaning); real searches such as \"street food\" usually score clearly higher than random letters.", "raise": "Higher: fewer, closer results, but a real search with unusual words can end in \"nothing matched\".", "lower": "Lower: more searches show places, but random or unrelated words show unrelated places again (0 turns the floor off).", "when": "Raise it if visitors see unrelated places for nonsense or very specific words; lower it if real searches end in \"nothing matched\" (the search_no_match log lines list them).", "example": "With the default 0.35: \"zzqxw\" scores at most 0.28 anywhere, so the planner shows the empty state; \"street food\" scores above it in several places, so they show, best first."}, "vi": {"what": "Mức gần nhau tối thiểu giữa một địa điểm và từ khoá khách gõ để địa điểm đó hiện trong kết quả tìm kiếm của planner. Điểm chạy từ 0 (không liên quan) tới 1 (cùng nghĩa); tìm kiếm thật như \"street food\" thường có điểm cao hơn rõ so với chuỗi chữ ngẫu nhiên.", "raise": "Cao hơn: ít kết quả hơn và sát hơn, nhưng một tìm kiếm thật dùng từ lạ có thể ra \"không có kết quả\".", "lower": "Thấp hơn: nhiều tìm kiếm có kết quả hơn, nhưng chuỗi ngẫu nhiên hoặc từ không liên quan lại hiện các địa điểm không liên quan (0 là tắt ngưỡng).", "when": "Tăng nếu khách thấy địa điểm không liên quan khi gõ chuỗi vô nghĩa hoặc từ quá cụ thể; giảm nếu tìm kiếm thật ra \"không có kết quả\" (các dòng log search_no_match liệt kê chúng).", "example": "Với mặc định 0.35: \"zzqxw\" chỉ đạt tối đa 0.28 ở mọi nơi nên planner hiện trạng thái không có kết quả; \"street food\" vượt ngưỡng ở nhiều nơi nên các nơi đó hiện ra, nơi khớp nhất trước."}}}
]
$seed$::jsonb) AS s (key text, app text, area text, label text, description text, value_type text, unit text,
                      min_value numeric, max_value numeric, allowed_values jsonb, default_value jsonb, scope_kind text,
                      impact text, approval text, evidence_required boolean, env_override text, cache_s integer,
                      enforced boolean, guide jsonb)
ON CONFLICT (key) DO NOTHING;
-- settings-seed:end

INSERT INTO shared.schema_versions (version, applied_at, description)
VALUES ('511', now(), 'AA-1200: TripPlanner planner search minimum match score (tripplanner.search.min_similarity)')
ON CONFLICT (version) DO NOTHING;

COMMIT;
