-- Migration 545: AA-1415 phase 2 (S313; tech lead 15/12/2026 "the data is there, we have not loaded it into the system
-- yet") — the Upload keeps where each tour came from in the sheet and the cells it did not map, and four policy values
-- of the multi-tab Upload and of the sheet backfill in the platform settings registry.
--
-- Why. The root audit docs/audits/2026-12-15-S313-aa1415-sheets-reconcile/ (section 4) read the 53 tabs of the 27
-- supplier sheet files against the Upload code: only the first tab of a file was read, a column the static map did not
-- know was dropped with one log line, and the parsed row (raw_data), the region / trip type / SEO columns and the tab
-- and rows a tour came from had no column to land in. The code PR reads every tab, finds the header row in the first
-- rows, lists the columns it will not import, merges every column of a block tour's continuation rows and stores the
-- source cells; the sheet backfill fills only the empty source fields of tours already in CIS from the reconciled
-- sheets, with one history row and one audit row per tour.
--
-- What:
--   1. silver_aa_internal.raw_tours, four nullable columns (no default, no backfill):
--        raw_data         jsonb object: the source cells of the tour as the Upload read them (the cells of every row of
--                         the tour, the columns it did not map, region / trip type / SEO columns, how the inclusions &
--                         exclusions cell was split). Supplier text only; contact-like columns are left out by the
--                         parser. NULL for a tour uploaded before the code PR.
--        source_tab       the tab (sheet) of the uploaded workbook the tour came from (1..100 characters).
--        source_row_from  first row of the tour in that tab (1-based, the header row counted as in the sheet).
--        source_row_to    last row of the tour (a block tour spans several rows); >= source_row_from.
--      Three CHECK constraints keep the shapes (added with the columns, so no existing row is scanned for a violation).
--   2. Four rows in shared.setting_definition (seed block below, read by scripts/settings/gen_compiled_defaults.py into
--      shared/settings/compiled_defaults.json in this PR), app cis, area content, scope platform, single approval, no
--      evidence, no env override, enforced (services/ingestion/policy.py names the keys):
--        cis.content.upload.header_scan_rows        int 1-50, default 10 (rows at the top of a tab searched for the
--                                                   header row; before, only rows 1 and 2)
--        cis.content.upload.llm_column_map_min_pct  pct 0-100, default 30 (below this share of a tour tab's columns
--                                                   matching the known names, the column mapper asks the LLM; the
--                                                   0.3 the code had)
--        cis.content.sheet_backfill.min_match_score numeric 0.5-1, default 0.95 (the reconcile score a sheet tour and a
--                                                   CIS tour need before the backfill fills empty fields; the "high"
--                                                   score of tools/content/sheets_reconcile.py)
--        cis.content.sheet_backfill.max_items       int 1-1000, default 200 (the most tours one backfill request may
--                                                   carry; a larger body is refused with 422 before any read or
--                                                   write, so one call never locks the whole catalogue; 473 matched
--                                                   tours in all, at most 125 in one country)
--      Each seed row carries its plain label and its EN + VI operator guide (CIS 416 rule).
--   3. A post-check of the columns and the rows, and register 545.
--
-- Behaviour on apply. None for running code until the code PR ships: nothing on main reads or writes the new columns,
-- the settings have no value row (the readers serve the compiled defaults). No data changes.
--
-- PII (DM-6.1). raw_data and source_tab hold supplier sheet text (tour names, places, prices, itineraries), the same
-- content as the src_* columns; no traveller data. DM-7.1: no new table (the columns follow raw_tours' retention).
--
-- Class: CONTRACT (root ADR 0017 decision 3; no migrate directive line): columns and constraints added to an existing
-- table, config rows INSERTed and a DO post-check. MIG-4: this migration-only PR, applied on Dev by Infra Migration
-- Apply when every job table is idle (root ADR 0017a), then the code PR (readiness requires 545: both INSERTs into
-- raw_tours name the new columns).
--
-- Number. 545 on 15/12/2026: CIS main max is 544 (AA-1413). If the owner main max + 1 differs at merge, renumber with
-- tools/github/mig_number.py (this file, compiled_defaults.json's _generated line, tests/integration/
-- test_aa1415_migration_545.py, docs/implementation-notes/AA-1415.md, services/ingestion/policy.py; in the code PR
-- api/core/readiness.py).
--
-- Preflight (read-only; expected: table 1, new columns 0, settings rows 0):
--   SELECT to_regclass('silver_aa_internal.raw_tours') IS NOT NULL AS table_present,
--          (SELECT count(*) FROM information_schema.columns WHERE table_schema = 'silver_aa_internal'
--              AND table_name = 'raw_tours' AND column_name IN ('raw_data', 'source_tab', 'source_row_from',
--              'source_row_to')) AS present,
--          (SELECT count(*) FROM shared.setting_definition WHERE key LIKE 'cis.content.upload.%'
--              OR key LIKE 'cis.content.sheet_backfill.%') AS settings_rows;
--
-- Runner. No SET ROLE: DB Migrate runs cis/ files as cis_owner, the owner of silver_aa_internal.raw_tours and of the
-- settings tables. No grant change: cis_app, aa_app_user and catalog_owner hold table-level grants on raw_tours, which
-- cover new columns.
--
-- Locks. ALTER TABLE ... ADD COLUMN (nullable, no default: catalog only) and ADD CONSTRAINT CHECK on columns that are
-- NULL in every row (about 1,000 rows on Dev, scanned in milliseconds) take ACCESS EXCLUSIVE on raw_tours until COMMIT,
-- well under a second; tour reads wait that long. lock_timeout 10s: fail fast and re-run when idle. Idempotent (IF NOT
-- EXISTS, guarded constraints, ON CONFLICT DO NOTHING), one transaction, self-registering.
--
-- Rollback (a NEW forward migration, after the code PR is reverted): drop the three constraints and the four columns,
-- then remove the four keys' value rows and the keys.

BEGIN;
SET LOCAL lock_timeout = '10s';

DO $$
BEGIN
    IF to_regclass('silver_aa_internal.raw_tours') IS NULL THEN
        RAISE EXCEPTION 'migration 545: silver_aa_internal.raw_tours missing';
    END IF;
    IF to_regclass('shared.setting_definition') IS NULL THEN
        RAISE EXCEPTION 'migration 545: shared.setting_definition missing (apply 407 first)';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM information_schema.columns
                    WHERE table_schema = 'shared' AND table_name = 'setting_definition' AND column_name = 'guide') THEN
        RAISE EXCEPTION 'migration 545: shared.setting_definition.guide missing (apply 416 first)';
    END IF;
END $$;

ALTER TABLE silver_aa_internal.raw_tours
    ADD COLUMN IF NOT EXISTS raw_data jsonb,
    ADD COLUMN IF NOT EXISTS source_tab text,
    ADD COLUMN IF NOT EXISTS source_row_from integer,
    ADD COLUMN IF NOT EXISTS source_row_to integer;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'raw_tours_raw_data_chk'
                      AND conrelid = 'silver_aa_internal.raw_tours'::regclass) THEN
        ALTER TABLE silver_aa_internal.raw_tours ADD CONSTRAINT raw_tours_raw_data_chk
            CHECK (raw_data IS NULL OR jsonb_typeof(raw_data) = 'object');
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'raw_tours_source_tab_chk'
                      AND conrelid = 'silver_aa_internal.raw_tours'::regclass) THEN
        ALTER TABLE silver_aa_internal.raw_tours ADD CONSTRAINT raw_tours_source_tab_chk
            CHECK (source_tab IS NULL OR char_length(source_tab) BETWEEN 1 AND 100);
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'raw_tours_source_rows_chk'
                      AND conrelid = 'silver_aa_internal.raw_tours'::regclass) THEN
        ALTER TABLE silver_aa_internal.raw_tours ADD CONSTRAINT raw_tours_source_rows_chk
            CHECK ((source_row_from IS NULL AND source_row_to IS NULL)
                   OR (source_row_from IS NOT NULL AND source_row_to IS NOT NULL
                       AND source_row_from >= 1 AND source_row_to >= source_row_from));
    END IF;
END $$;

COMMENT ON COLUMN silver_aa_internal.raw_tours.raw_data IS
    'AA-1415 (545): the source cells of the tour as the Upload read them (every row of the tour, unmapped columns, '
    'region / trip type / SEO columns); supplier text only, no traveller data. NULL before the multi-tab Upload.';
COMMENT ON COLUMN silver_aa_internal.raw_tours.source_tab IS
    'AA-1415 (545): the tab of the uploaded workbook the tour came from.';
COMMENT ON COLUMN silver_aa_internal.raw_tours.source_row_from IS
    'AA-1415 (545): first row of the tour in source_tab (1-based, as the sheet numbers it).';
COMMENT ON COLUMN silver_aa_internal.raw_tours.source_row_to IS
    'AA-1415 (545): last row of the tour in source_tab (a block tour spans several rows).';

-- settings-seed:begin (scripts/settings/gen_compiled_defaults.py reads the JSON array of the dollar-quoted seed)
INSERT INTO shared.setting_definition
    (key, app, area, label, description, value_type, unit, min_value, max_value, allowed_values, default_value,
     scope_kind, impact, approval, evidence_required, env_override, cache_s, enforced, guide)
SELECT s.key, s.app, s.area, s.label, s.description, s.value_type, s.unit, s.min_value, s.max_value, s.allowed_values,
       s.default_value, s.scope_kind, s.impact, s.approval, s.evidence_required, s.env_override, s.cache_s, s.enforced,
       s.guide
  FROM jsonb_to_recordset($seed$
[
{"key": "cis.content.upload.header_scan_rows", "app": "cis", "area": "content", "label": "Upload: rows searched for the header", "description": "How many rows at the top of each tab of an uploaded workbook the Upload searches for the header row (the row with the most known column names, such as NAME, ITINERARIES or PRICE). A tab whose header sits lower than this is listed as a tab without a header and imports nothing. Read by services/ingestion/excel_parser.py through services/ingestion/policy.py.", "value_type": "int", "unit": "rows", "min_value": 1, "max_value": 50, "allowed_values": null, "default_value": 10, "scope_kind": "platform", "impact": "low", "approval": "single", "evidence_required": false, "env_override": null, "cache_s": 60, "enforced": true, "guide": {"en": {"what": "How far down each tab the Upload looks for the row of column names.", "raise": "Tabs with a title block, notes or an empty band above the column names are still read.", "lower": "The Upload only accepts tabs whose column names are near the top; a lower header row makes the tab show as having no header.", "when": "Raise it when the Upload preview lists a tour tab as having no header because its column names sit lower down.", "example": "With the default of 10, a tab with a two-line title and the column names on row 3 is read normally."}, "vi": {"what": "Upload dò xuống bao nhiêu dòng đầu của mỗi tab để tìm dòng tên cột.", "raise": "Tab có khối tiêu đề, ghi chú hay dải trống phía trên dòng tên cột vẫn được đọc.", "lower": "Upload chỉ nhận tab có dòng tên cột ở gần đầu; tab có dòng tên cột thấp hơn hiện là không có tiêu đề.", "when": "Tăng khi bản xem trước của Upload báo một tab tour không có tiêu đề vì dòng tên cột nằm thấp hơn.", "example": "Với mặc định 10, một tab có tiêu đề hai dòng và tên cột ở dòng 3 được đọc bình thường."}}},
{"key": "cis.content.upload.llm_column_map_min_pct", "app": "cis", "area": "content", "label": "Upload: known columns before the AI guesses", "description": "The share of a tour tab's columns that must match the known column names (NAME, SUMMARY, ITINERARIES, PRICE and their spellings) for the Upload to map the columns itself. Below it, the column mapper asks the AI model to guess the columns (a paid call on the a0_column_map stage, logged in the LLM call log). Only tabs read as tours, or a file with one tab, can reach the AI: supplier, price and reference tabs never do. Read by shared/llm_client/column_mapper.py through services/ingestion/policy.py.", "value_type": "pct", "unit": "%", "min_value": 0, "max_value": 100, "allowed_values": null, "default_value": 30, "scope_kind": "platform", "impact": "low", "approval": "single", "evidence_required": false, "env_override": null, "cache_s": 60, "enforced": true, "guide": {"en": {"what": "How many of a tab's column names the Upload must recognise before it stops asking the AI to guess them.", "raise": "The AI is asked more often, for tabs with many unusual column names; each guess is a small paid call.", "lower": "The AI is asked less often; columns the Upload does not know are listed as not imported instead.", "when": "Lower it to 0 to never call the AI; raise it if supplier files with unusual headings keep losing columns.", "example": "With the default of 30, a tab of 10 columns where 2 names are known (20%) asks the AI, and one with 4 known names does not."}, "vi": {"what": "Upload phải nhận ra bao nhiêu phần tên cột của một tab thì mới thôi nhờ AI đoán cột.", "raise": "AI được hỏi nhiều hơn, cho tab có nhiều tên cột lạ; mỗi lần đoán là một lượt gọi nhỏ có trả phí.", "lower": "AI được hỏi ít hơn; cột Upload không biết được liệt kê là không nhập.", "when": "Giảm về 0 để không bao giờ gọi AI; tăng nếu file nhà cung cấp có tiêu đề lạ cứ bị mất cột.", "example": "Với mặc định 30, một tab 10 cột có 2 tên quen (20%) sẽ hỏi AI, còn tab có 4 tên quen thì không."}}},
{"key": "cis.content.sheet_backfill.min_match_score", "app": "cis", "area": "content", "label": "Sheet backfill: match score needed", "description": "The lowest reconcile score (0.5 to 1) a supplier sheet tour and a CIS tour need before the sheet backfill fills the CIS tour's empty source fields (summary, highlights, inclusions, exclusions, price text, group size, best time to go, activities, links, SKU, duration) from the sheet. Pairs below it are listed as low confidence for the content staff and nothing is written. A field CIS already holds is never overwritten. The score comes with the backfill request (the reconcile file's) and is not recomputed, so this setting keeps the file's low-confidence pairs out; each written tour's audit row records the score and this value. Read by services/ingestion/sheet_backfill.py through services/ingestion/policy.py.", "value_type": "numeric", "unit": "score", "min_value": 0.5, "max_value": 1, "allowed_values": null, "default_value": 0.95, "scope_kind": "platform", "impact": "medium", "approval": "single", "evidence_required": false, "env_override": null, "cache_s": 60, "enforced": true, "guide": {"en": {"what": "How sure the match between a sheet tour and a CIS tour must be before empty CIS fields are filled from the sheet.", "raise": "Only near-identical pairs are filled; more pairs are left for the content staff to check by hand.", "lower": "Pairs with a looser match (a shortened title, a different day count) are filled too; a wrong pair would get another tour's text in its empty fields.", "when": "Keep the default unless the backfill dry run lists many correct pairs as low confidence.", "example": "With the default of 0.95, a pair whose titles match exactly is filled, while a pair matched only on the first words of the title is listed for review."}, "vi": {"what": "Cặp tour sheet và tour CIS phải khớp chắc chắn đến mức nào thì trường trống của CIS mới được điền từ sheet.", "raise": "Chỉ cặp gần như giống hệt mới được điền; nhiều cặp hơn để nhân viên content kiểm tay.", "lower": "Cặp khớp lỏng hơn (tên bị cắt, số ngày khác) cũng được điền; cặp sai sẽ nhận chữ của tour khác vào trường trống.", "when": "Giữ mặc định, trừ khi bản chạy thử của backfill liệt kê nhiều cặp đúng là tin cậy thấp.", "example": "Với mặc định 0,95, cặp có tên khớp hệt được điền, còn cặp chỉ khớp mấy chữ đầu của tên được đưa ra để xem lại."}}},
{"key": "cis.content.sheet_backfill.max_items", "app": "cis", "area": "content", "label": "Sheet backfill: tours per request", "description": "The most tours one sheet backfill request may carry (dry run or apply). A larger request is refused before anything is read or written, so one call cannot lock and rewrite the whole catalogue or run past the request time limit; the content staff send one request per country or split the file. Read by api/routers/admin_pipeline/sheet_backfill.py through services/ingestion/policy.py.", "value_type": "int", "unit": "tours", "min_value": 1, "max_value": 1000, "allowed_values": null, "default_value": 200, "scope_kind": "platform", "impact": "low", "approval": "single", "evidence_required": false, "env_override": null, "cache_s": 60, "enforced": true, "guide": {"en": {"what": "How many tours one sheet backfill request may fill or check at a time.", "raise": "Bigger files go through in one request; each request locks and writes more tours and takes longer, and a very long one can time out partway.", "lower": "Each request is short and touches few tours; a big reconcile file has to be sent in more pieces.", "when": "Keep the default unless a single country's file has more tours than this and splitting it is a burden.", "example": "With the default of 200, a request with the 125 matched tours of one country is accepted, and a request with every country's 473 tours is refused until it is split."}, "vi": {"what": "Một lượt gửi sheet backfill được điền hoặc kiểm tối đa bao nhiêu tour.", "raise": "File lớn hơn đi qua trong một lượt; mỗi lượt khoá và ghi nhiều tour hơn, chạy lâu hơn, và lượt quá dài có thể hết thời gian giữa chừng.", "lower": "Mỗi lượt ngắn và đụng ít tour; file đối chiếu lớn phải gửi thành nhiều phần hơn.", "when": "Giữ mặc định, trừ khi file của một nước có nhiều tour hơn mức này và việc chia nhỏ gây phiền.", "example": "Với mặc định 200, lượt gửi 125 tour đã khớp của một nước được nhận, còn lượt gửi cả 473 tour của mọi nước bị từ chối tới khi chia nhỏ."}}}
]
$seed$::jsonb) AS s (key text, app text, area text, label text, description text, value_type text, unit text,
                      min_value numeric, max_value numeric, allowed_values jsonb, default_value jsonb, scope_kind text,
                      impact text, approval text, evidence_required boolean, env_override text, cache_s integer,
                      enforced boolean, guide jsonb)
ON CONFLICT (key) DO NOTHING;
-- settings-seed:end

DO $$
BEGIN
    IF (SELECT count(*) FROM information_schema.columns
         WHERE table_schema = 'silver_aa_internal' AND table_name = 'raw_tours'
           AND column_name IN ('raw_data', 'source_tab', 'source_row_from', 'source_row_to')) <> 4 THEN
        RAISE EXCEPTION 'migration 545: the four raw_tours source columns are missing';
    END IF;
    IF (SELECT count(*) FROM shared.setting_definition
         WHERE key IN ('cis.content.upload.header_scan_rows', 'cis.content.upload.llm_column_map_min_pct',
                       'cis.content.sheet_backfill.min_match_score', 'cis.content.sheet_backfill.max_items')
           AND app = 'cis' AND area = 'content' AND approval = 'single' AND enforced
           AND shared.setting_guide_complete(guide)) <> 4 THEN
        RAISE EXCEPTION 'migration 545: the four Upload / sheet backfill settings are not the rows of this file';
    END IF;
END $$;

INSERT INTO shared.schema_versions (version, applied_at, description)
VALUES ('545', now(), 'AA-1415: raw_tours source cells, tab and rows; Upload header rows, AI column guess '
                      'share, sheet backfill match score and tours per request settings')
ON CONFLICT (version) DO NOTHING;

COMMIT;
