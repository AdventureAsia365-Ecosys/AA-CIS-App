-- Migration 532: AA-1393 (S308) — the "Content + B2B desk" people-role preset and its CIS custom role "Content writer";
-- the preset content_ops is relabelled "Content only".
--
-- Why. The staff member who writes tours and content and looks after B2B bookings holds content_ops, which clears the
-- Booking grant: she cannot open the B2B desk. The CIS custom role custom_content (CIS 462) holds content.publish (and
-- the tour lifecycle, Tenant QA writes and paid wave reruns), while the business owner approves tour content. Tech lead
-- S308 (AA-1393): a preset with a CIS content role that never publishes plus a Booking role cloned from Sales without
-- bill.read (no supplier bills, payouts or bank details).
--
-- What.
--   1. shared.staff_role custom_content_writer "Content writer", based_on content_lead (like custom_content), and its
--      14 capabilities: custom_content's 18 minus content.publish (publishing waits for an administrator or a content
--      lead), master.admin (go live / retire / trip pages / AA content for agencies are publishing too), quality.write
--      (Tenant QA writes, the release of a held piece, place-card merge / build / facts), wave.run (paid reruns),
--      atoms.write (a live edit or delete of a published tour's atom text, and atomize "all": a change agencies see
--      without approval, and uncapped paid calls) and a4.unpublish (taking an agency's published piece down), plus
--      places.read and place_cards.review (AA-1393 code PR: the Places and Place cards pages, a card's status
--      only). The code also refuses any publish by a custom role without content.publish, whatever the two-person
--      switch (api/services/content_publish_gate.py, 403 approval_required).
--   2. shared.staff_role_preset content_b2b_desk "Content + B2B desk": CIS custom_content_writer, Booking set
--      custom_b2b_desk (Booking bk-094: Sales without bill.read), CRM roles replaced by none, not additive, sort 25.
--   3. content_ops relabelled "Content only" (its rules are unchanged), only while it still carries the seeded label
--      (an owner's edit on the Staff page is kept).
--   4. Register 532.
--
-- Guards (RAISE, nothing changes): 0. before: CIS 462 and 465 applied. 1. after: the role holds exactly its 14
-- capabilities (none of content.publish, master.admin, quality.write, wave.run, atoms.write, a4.unpublish,
-- content.settings.write, staff.*); the
-- preset holds exactly its rules; content_ops keeps its rules.
--
-- Class: CONTRACT by the house rule for seeds (root ADR 0017 d3: rows a later code path reads; no new object). No
-- migrate directive line. No readiness raise: no code depends on these rows (the Staff page lists presets from the
-- table, the apply checks the roles live). The places.read / place_cards.review capabilities are known to the code
-- from the AA-1393 code PR on; the custom-role resolver drops a capability the running code does not know, so merge
-- and deploy that code PR first (otherwise the role works without Places until it is deployed). The Booking role
-- custom_b2b_desk comes from bk-094: apply bk-094 before this file is used (the preset apply refuses an unknown Booking
-- custom role with 400, nothing is half-applied).
-- DM-6.1: no personal data (codes, labels, capability names; actors are migration tags).
--
-- Number. 528 is the newest CIS migration on main (08/12/2026); 529-531 may be taken by other S308 lanes. If the owner
-- main max + 1 differs at merge, renumber (git grep '532_' and "'532'": this file and
-- tests/integration/test_aa1393_migration_532.py).
--
-- Locks. Row inserts / one row update on three small tables (a handful of rows). lock_timeout 5s. Re-runnable (ON
-- CONFLICT DO NOTHING; the relabel matches the seeded label only).
--
-- X1. One BEGIN … COMMIT block, no role switch (the runner is cis_owner, the owner of schema shared).
--
-- Rollback (a new forward migration): archive the preset and the role (rows are never deleted: the Staff page keeps
-- the history); give content_ops its old label back if wanted.
BEGIN;

SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '1min';

-- ── Guard 0: CIS 462 and 465 applied ─────────────────────────────────────────────────────────────────────────────
DO $$
BEGIN
    IF to_regclass('shared.staff_role') IS NULL OR to_regclass('shared.staff_role_capability') IS NULL THEN
        RAISE EXCEPTION 'migration 532: shared.staff_role / staff_role_capability do not exist (migration 462)';
    END IF;
    IF to_regclass('shared.staff_role_preset') IS NULL THEN
        RAISE EXCEPTION 'migration 532: shared.staff_role_preset does not exist (migration 465)';
    END IF;
END $$;

-- ── 1. The CIS custom role "Content writer" ──────────────────────────────────────────────────────────────────────
INSERT INTO shared.staff_role (code, label, based_on, created_by, updated_by)
VALUES ('custom_content_writer', 'Content writer', 'content_lead', 'migration:532', 'migration:532')
ON CONFLICT (code) DO NOTHING;

INSERT INTO shared.staff_role_capability (role_code, capability, created_by)
SELECT 'custom_content_writer', c, 'migration:532'
  FROM unnest(ARRAY[
      'content.read', 'content.write', 'review.act', 'photos.write', 'catalog.read', 'tenant_content.read',
      'lab.read', 'notifications.read', 'reference_price.read', 'learn.preview', 'docs.read', 'tenant.read',
      'places.read', 'place_cards.review'
  ]) AS c
ON CONFLICT (role_code, capability) DO NOTHING;

-- ── 2. The preset "Content + B2B desk" ───────────────────────────────────────────────────────────────────────────
INSERT INTO shared.staff_role_preset (code, label, description, cis_role, booking_mode, booking_role, crm_mode,
                                      crm_roles, additive_only, cis_keep_roles, booking_keep_roles, sort_order,
                                      created_by, updated_by)
VALUES ('content_b2b_desk', 'Content + B2B desk',
        'CIS Content writer: writes and saves tours, photos and place cards; the business owner or an administrator '
        'publishes. Booking B2B desk: quotes, bookings, trip cases, never supplier bills, payouts or bank details. '
        'No CRM role.',
        'custom_content_writer', 'set', 'custom_b2b_desk', 'replace', '{}', false, '{}', '{}', 25,
        'migration:532', 'migration:532')
ON CONFLICT (code) DO NOTHING;

-- ── 3. content_ops is "Content only" ─────────────────────────────────────────────────────────────────────────────
UPDATE shared.staff_role_preset
   SET label = 'Content only', updated_at = now(), updated_by = 'migration:532'
 WHERE code = 'content_ops' AND label = 'Content + Product & operations';

-- ── Guard 1: what this file promises ─────────────────────────────────────────────────────────────────────────────
DO $$
DECLARE
    caps text;
    got text;
BEGIN
    SELECT string_agg(capability, ',' ORDER BY capability) INTO caps
      FROM shared.staff_role_capability WHERE role_code = 'custom_content_writer';
    IF caps IS DISTINCT FROM
        'catalog.read,content.read,content.write,docs.read,lab.read,learn.preview,notifications.read,'
        || 'photos.write,place_cards.review,places.read,reference_price.read,review.act,tenant.read,'
        || 'tenant_content.read'
    THEN
        RAISE EXCEPTION 'migration 532: the Content writer role holds %', caps;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM shared.staff_role
                    WHERE code = 'custom_content_writer' AND based_on = 'content_lead' AND NOT archived) THEN
        RAISE EXCEPTION 'migration 532: the Content writer role is missing, archived or not based on content_lead';
    END IF;

    SELECT concat_ws('|', cis_role, booking_mode, coalesce(booking_role, '-'), crm_mode,
                     array_to_string(crm_roles, ','), additive_only::text, archived::text)
      INTO got
      FROM shared.staff_role_preset WHERE code = 'content_b2b_desk' AND updated_by = 'migration:532';
    -- Checked while the seeded row is unedited (an owner may edit it later; ON CONFLICT keeps the edit on a re-run).
    IF got IS NOT NULL AND got <> 'custom_content_writer|set|custom_b2b_desk|replace||false|false' THEN
        RAISE EXCEPTION 'migration 532: the Content + B2B desk preset is not the expected rule: %', got;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM shared.staff_role_preset WHERE code = 'content_b2b_desk') THEN
        RAISE EXCEPTION 'migration 532: the Content + B2B desk preset is missing';
    END IF;

    IF EXISTS (SELECT 1 FROM shared.staff_role_preset
                WHERE code = 'content_ops'
                  AND (cis_role IS DISTINCT FROM 'content_lead' OR booking_mode <> 'clear' OR crm_mode <> 'replace'))
       AND EXISTS (SELECT 1 FROM shared.staff_role_preset WHERE code = 'content_ops' AND updated_by = 'migration:532')
    THEN
        RAISE EXCEPTION 'migration 532: the relabel changed the content_ops rules';
    END IF;
END $$;

-- ── 4. Register ──────────────────────────────────────────────────────────────────────────────────────────────────
INSERT INTO shared.schema_versions (version, applied_at, description)
VALUES ('532', now(), 'AA-1393: CIS custom role custom_content_writer (Content without publishing, plus Places), preset content_b2b_desk (Content + B2B desk), content_ops relabelled Content only')
ON CONFLICT (version) DO NOTHING;

COMMIT;
