-- Migration NEXT_cis: AA-1468 (S320) — the three policy values of the cheap publish gate in the platform settings
-- registry (CIS 407; tech lead S279: a threshold, limit, cap or policy value is a setting on Platform › Settings, never
-- a code literal or an env var alone).
--
-- Why. No gate could hold an auto-published S1 tour: the judge is off and the day oracle has run in shadow unread. The
-- gate (code in the same PR) holds every pilot agency tour and a stratified sample of each auto-published wave in the
-- Review Queue (Ready to approve tab), and lets a day-oracle code enforce only on the tech lead's labelled precision
-- (decision D6 b).
--
-- What:
--   1. Three rows in shared.setting_definition (seed block below, read by scripts/settings/gen_compiled_defaults.py into
--      shared/settings/compiled_defaults.json in this PR), app cis, scope platform, single approval, no evidence, no
--      env override, enforced (services/quality/publish_gate_settings.py names the keys):
--        cis.content.s1.auto_publish_sample_pct          pct 0-100, default 5   share of each auto-published wave
--                                                       held for a person (stratified by country)
--        cis.quality.day_oracle_enforce_precision_floor  numeric 0.5-1, default 0.7  tech-lead precision a day-oracle
--                                                       code needs to enforce (D6 b)
--        cis.quality.day_oracle_enforce_min_labels       int 10-500, default 30  tech-lead labels before it counts
--      Each seed row carries its plain label and its EN + VI operator guide (CIS 416 rule).
--   2. A post-check of the three rows, and register NEXT_cis.
--
-- Behaviour on apply. None for running code: the reader serves publish_gate_settings.SEED until the rows are compiled,
-- and the compiled defaults ship in this PR. No data changes. DM-6.1: no personal data. DM-7.1: no new table.
--
-- Class: CONTRACT (root ADR 0017 decision 3; no migrate directive line): config rows INSERTed into an existing table
-- and a DO post-check. A settings seed ships with the code that reads it (the Settings Lint fails an enforced key no
-- code reads), the CIS 559 precedent. Applied on Dev by Infra Migration Apply when every job table is idle (root ADR
-- 0017a).
--
-- Number. Assigned at ship by tools/github/mig_number.py (root).
--
-- Locks. One INSERT ... ON CONFLICT of three rows (the definition guard trigger allows the file's role, cis_owner).
-- lock_timeout 5s. Idempotent, one transaction, self-registering.
--
-- Rollback (a NEW forward migration, after the readers are reverted): remove the three keys' value rows, then the keys.

BEGIN;
SET LOCAL lock_timeout = '5s';

DO $$
BEGIN
    IF to_regclass('shared.setting_definition') IS NULL THEN
        RAISE EXCEPTION 'migration NEXT_cis: shared.setting_definition missing (apply 407 first)';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM information_schema.columns
                    WHERE table_schema = 'shared' AND table_name = 'setting_definition' AND column_name = 'guide') THEN
        RAISE EXCEPTION 'migration NEXT_cis: shared.setting_definition.guide missing (apply 416 first)';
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
{"key": "cis.content.s1.auto_publish_sample_pct", "app": "cis", "area": "content", "label": "Tour rewrites: share of each automatic wave a person reads first (%)", "description": "The share of the tours of each automatically published tour rewrite wave that wait in the Review Queue (Ready to approve tab) for a person instead of going live. Drawn per country from the open rerun wave that lists the tour: in each country the rounded-up share of its tours, so at least one tour per country while the share is above 0; a run outside any open wave is drawn alone at the same share. Every tour of the pilot agency waits whatever this value. 0 = no sample. Read by services/quality/publish_sample.py when a tour rewrite passed every check.", "value_type": "pct", "unit": "%", "min_value": 0, "max_value": 100, "allowed_values": null, "default_value": 5, "scope_kind": "platform", "impact": "medium", "approval": "single", "evidence_required": false, "env_override": null, "cache_s": 60, "enforced": true, "guide": {"en": {"what": "How many of the tours an automatic rewrite wave would publish wait for a person to read and approve them first.", "raise": "Higher: more tours of each wave are read before they go live, so more faults are caught early, but the reviewers get more work and those tours go live later.", "lower": "Lower: fewer tours wait and waves go live faster, but a fault the checks miss is found only after go-live.", "when": "Raise it for a wave after a writer or check change, or when faults were found after go-live; lower it once samples keep coming back clean.", "example": "With the default of 5 %, a wave of 40 tours in two countries (30 and 10 tours) holds 2 tours of the first country and 1 of the second."}, "vi": {"what": "Trong các tour một đợt viết lại tự động sẽ đăng, bao nhiêu tour phải chờ một người đọc và duyệt trước.", "raise": "Cao hơn: nhiều tour của mỗi đợt được đọc trước khi lên trang nên bắt lỗi sớm hơn, nhưng người duyệt nhiều việc hơn và các tour đó lên trang muộn hơn.", "lower": "Thấp hơn: ít tour phải chờ, đợt lên trang nhanh hơn, nhưng lỗi các bước kiểm bỏ sót chỉ được phát hiện sau khi lên trang.", "when": "Tăng cho một đợt sau khi đổi bộ viết hoặc bước kiểm, hoặc khi phát hiện lỗi sau khi lên trang; giảm khi các mẫu liên tục sạch.", "example": "Với mặc định 5 %, một đợt 40 tour ở hai nước (30 và 10 tour) giữ lại 2 tour của nước thứ nhất và 1 tour của nước thứ hai."}}},
{"key": "cis.quality.day_oracle_enforce_precision_floor", "app": "cis", "area": "quality", "label": "Day check: precision a code needs before it blocks a tour", "description": "A day-check code (services/quality/day_oracle.py) set to enforce blocks a tour and starts a paid rewrite only when, on the samples the tech lead labelled, at least this share of its hits were right (decision D6 b). Agent pre-labels never count. Counts are in services/quality/day_oracle_precision.json; read by services/quality/day_oracle_gate.py.", "value_type": "numeric", "unit": null, "min_value": 0.5, "max_value": 1, "allowed_values": null, "default_value": 0.7, "scope_kind": "platform", "impact": "medium", "approval": "single", "evidence_required": false, "env_override": null, "cache_s": 60, "enforced": true, "guide": {"en": {"what": "How often a day-check code must be right, on the tours the tech lead checked by hand, before it may block a tour.", "raise": "Higher: only very reliable codes block tours, so fewer good tours are held and fewer paid rewrites run, but more real day faults go live.", "lower": "Lower: more codes may block tours and catch more faults, but more good tours are held and rewritten at a cost.", "when": "Keep the default; raise it if blocked tours often turn out fine, lower it only with the business owner when day faults reach customers.", "example": "With the default of 0.7, a code right on 21 of 30 labelled tours may block; right on 20 of 30 it stays a report only."}, "vi": {"what": "Một mã kiểm ngày phải đúng thường xuyên tới mức nào, trên các tour tech lead đã kiểm tay, thì mới được chặn tour.", "raise": "Cao hơn: chỉ mã rất đáng tin mới chặn tour, ít tour tốt bị giữ và ít lần viết lại tốn tiền hơn, nhưng nhiều lỗi ngày thật lên trang hơn.", "lower": "Thấp hơn: nhiều mã được chặn tour và bắt nhiều lỗi hơn, nhưng nhiều tour tốt bị giữ và bị viết lại tốn tiền.", "when": "Giữ mặc định; tăng nếu tour bị chặn thường hóa ra vẫn tốt, chỉ giảm cùng chủ doanh nghiệp khi lỗi ngày tới tay khách.", "example": "Với mặc định 0.7, một mã đúng 21 trên 30 tour đã gán nhãn thì được chặn; đúng 20 trên 30 thì chỉ báo cáo."}}},
{"key": "cis.quality.day_oracle_enforce_min_labels", "app": "cis", "area": "quality", "label": "Day check: tours the tech lead must label before a code may block", "description": "How many of a day-check code's sample hits the tech lead must label before its precision counts (decision D6 b); below it the code stays a report only, whatever its precision. Agent pre-labels never count. Counts are in services/quality/day_oracle_precision.json; read by services/quality/day_oracle_gate.py.", "value_type": "int", "unit": "labels", "min_value": 10, "max_value": 500, "allowed_values": null, "default_value": 30, "scope_kind": "platform", "impact": "low", "approval": "single", "evidence_required": false, "env_override": null, "cache_s": 60, "enforced": true, "guide": {"en": {"what": "How many hand-checked tours a day-check code needs before its precision is trusted.", "raise": "Higher: a code's precision rests on more tours and is steadier, but the tech lead labels more before any code can block.", "lower": "Lower: a code can block after fewer labels, but its precision may be luck.", "when": "Keep the default; lower it only for a code that fires so rarely it can never reach the count.", "example": "With the default of 30, a code with 25 labelled tours stays a report only, even if all 25 were right."}, "vi": {"what": "Một mã kiểm ngày cần bao nhiêu tour đã kiểm tay thì độ chính xác của nó mới được tin.", "raise": "Cao hơn: độ chính xác dựa trên nhiều tour hơn nên ổn định hơn, nhưng tech lead phải gán nhãn nhiều hơn trước khi mã nào được chặn.", "lower": "Thấp hơn: mã được chặn sau ít nhãn hơn, nhưng độ chính xác có thể do may.", "when": "Giữ mặc định; chỉ giảm cho mã hiếm khi bắn tới mức không bao giờ đủ số.", "example": "Với mặc định 30, một mã có 25 tour đã gán nhãn vẫn chỉ báo cáo, kể cả khi cả 25 đều đúng."}}}
]
$seed$::jsonb) AS s (key text, app text, area text, label text, description text, value_type text, unit text,
                      min_value numeric, max_value numeric, allowed_values jsonb, default_value jsonb, scope_kind text,
                      impact text, approval text, evidence_required boolean, env_override text, cache_s integer,
                      enforced boolean, guide jsonb)
ON CONFLICT (key) DO NOTHING;
-- settings-seed:end

DO $$
BEGIN
    IF (SELECT count(*) FROM shared.setting_definition
         WHERE key IN ('cis.content.s1.auto_publish_sample_pct',
                       'cis.quality.day_oracle_enforce_precision_floor',
                       'cis.quality.day_oracle_enforce_min_labels')
           AND app = 'cis' AND approval = 'single' AND enforced
           AND shared.setting_guide_complete(guide)) <> 3 THEN
        RAISE EXCEPTION 'migration NEXT_cis: the three cheap publish gate settings are not the rows of this file';
    END IF;
END $$;

INSERT INTO shared.schema_versions (version, applied_at, description)
VALUES ('NEXT_cis', now(), 'AA-1468: three settings of the cheap publish gate (cis.content.s1.auto_publish_sample_pct, '
                           'cis.quality.day_oracle_enforce_precision_floor, cis.quality.day_oracle_enforce_min_labels)')
ON CONFLICT (version) DO NOTHING;

COMMIT;
