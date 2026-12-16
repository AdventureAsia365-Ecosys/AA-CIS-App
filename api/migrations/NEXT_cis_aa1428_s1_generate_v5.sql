-- Migration NEXT_cis: AA-1428 slice 2 (S314) — the S1 writer prompt version that writes in the page's own voice.
--
-- Why. 261 of the 929 live tours name the text they were written from ("The source gives April to June as the best time
-- to go", "described in the source as the oldest temple"), and 3 promise a meal the exclusions leave out. The writer
-- prompt speaks of "the source" in seven of its nine rules and never said that the reader does not see it. The code PR
-- adds rule 10 (state the fact itself, never name the source, the supplier or the sheet, never say a fact is missing)
-- and one sentence to rule 8 (a meal NOT INCLUDED leaves out is a "lunch stop (not included)"):
-- services/content_generation/s1_writer_v2.py w_system_prompt.
--
-- What:
--   1. One shared.prompt_version row (sha256 of the hashed symbols' source text, never the text; created_by
--      'migration-NEXT_cis'), the output of `python3 scripts/prompt_registry_check.py --sql --unregistered --created-by
--      migration-NEXT_cis` on the code PR's tree:
--        s1_generate  v5  (w_system_prompt, w_user_prompt, VERSION)
--      Without this row every s1_generate call after the code deploy would carry prompt_version NULL
--      (shared/llm_client/prompt_registry).
--   2. Guard: the prompt row exists with exactly this hash and path.
--   3. Register NEXT_cis.
--
-- Behaviour on apply. None for running code: no deployed prompt matches v5 until the code PR deploys.
--
-- Class: CONTRACT (root ADR 0017 decision 3; no migrate directive line): a config row INSERTed into an existing table.
-- MIG-4: a migration-only PR, applied on Dev by Infra Migration Apply when the job tables are idle (ADR 0017a), then the
-- code PR (no readiness raise: nothing reads the row before the code deploys). DM-6.1: no personal data. DM-7.1: no
-- new table.
--
-- The hash is of the code PR's prompt text: if that text changes in review before this file is applied, regenerate the
-- row here with the command above. After the apply, a change is v6 in a new file (a version is never edited).
--
-- Locks. One single-statement INSERT into a table owned by cis_owner. lock_timeout 5s.
--
-- The SQL that is applied to Dev is the copy in AA-CIS-Infra db/migrations/cis/; keep the two byte-identical.
--
-- Rollback (a NEW forward migration, after the code PR is reverted): DELETE FROM shared.prompt_version WHERE
-- created_by = 'migration-NEXT_cis'.

BEGIN;
SET LOCAL lock_timeout = '5s';

DO $$
BEGIN
    IF to_regclass('shared.prompt_version') IS NULL THEN
        RAISE EXCEPTION 'migration NEXT_cis: shared.prompt_version is missing (apply 321 first)';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM shared.prompt_version WHERE stage = 's1_generate' AND version = 'v4') THEN
        RAISE EXCEPTION 'migration NEXT_cis: s1_generate v4 is missing (apply 467 first)';
    END IF;
END $$;

-- ── 1. the prompt version row ────────────────────────────────────────────────────────────────────────────────────

INSERT INTO shared.prompt_version (stage, version, prompt_sha256, source_path, created_by) VALUES
    ('s1_generate', 'v5', '32aada3460c420ed8db65e3af2e5b84c430574737e9647ca80bb6eb60fce309b', 'services/content_generation/s1_writer_v2.py', 'migration-NEXT_cis')
ON CONFLICT (stage, version) DO NOTHING;

-- ── 2. guard: the prompt row ─────────────────────────────────────────────────────────────────────────────────────

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM shared.prompt_version
         WHERE stage = 's1_generate' AND version = 'v5'
           AND prompt_sha256 = '32aada3460c420ed8db65e3af2e5b84c430574737e9647ca80bb6eb60fce309b'
           AND source_path = 'services/content_generation/s1_writer_v2.py'
    ) THEN
        RAISE EXCEPTION 'migration NEXT_cis: s1_generate v5 is registered with another hash or path, or missing (a '
                        'version is never edited: bump the manifest instead)';
    END IF;
END $$;

-- ── 3. register ──────────────────────────────────────────────────────────────────────────────────────────────────

INSERT INTO shared.schema_versions (version, applied_at, description)
VALUES ('NEXT_cis', now(), 'AA-1428 S314: prompt s1_generate v5 (the page''s own voice, excluded meals)')
ON CONFLICT (version) DO NOTHING;

COMMIT;
