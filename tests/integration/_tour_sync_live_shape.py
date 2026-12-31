"""AA-1428 — the columns and tables the tour sync checks read that this database builds without: their migrations are in
the skipped part of the replay (001, 107, 258 ...). Names and types from root docs/architecture/db-schema-reference.md.
Run inside a test's own transaction, so nothing stays behind."""

DDL = """
    ALTER TABLE silver_aa_internal.raw_tours ADD COLUMN IF NOT EXISTS source_key text
        GENERATED ALWAYS AS ((COALESCE(source_group_id, tour_id))::text) STORED;
    ALTER TABLE silver_aa_internal.review_queue ALTER COLUMN generated_content_id DROP NOT NULL;
    ALTER TABLE silver_aa_internal.review_queue ADD COLUMN IF NOT EXISTS tenant_tour_version_id uuid;
    CREATE TABLE IF NOT EXISTS gold_aa_internal.tenant_tour_versions (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(), tenant_id uuid NOT NULL, published_tour_id uuid,
        status text NOT NULL DEFAULT 'draft', created_at timestamptz NOT NULL DEFAULT now());
    ALTER TABLE gold_aa_internal.tenant_tour_versions ADD COLUMN IF NOT EXISTS version_number integer NOT NULL DEFAULT 1;
    ALTER TABLE gold_aa_internal.tenant_tour_versions ADD COLUMN IF NOT EXISTS qa_status text NOT NULL DEFAULT 'pending';
    -- AA-1461: the stored browse places (the CIS migration of AA-1461 is a catalog-recipe file the replay skips)
    CREATE TABLE IF NOT EXISTS gold_aa_internal.tour_place_read (
        tour_id uuid NOT NULL, ord integer NOT NULL, day_number smallint, destination_id uuid NOT NULL,
        destination_name text, lat double precision, lng double precision,
        activity_types text[] NOT NULL DEFAULT ARRAY[]::text[], located_by text, precision text,
        refreshed_at timestamptz NOT NULL DEFAULT now(), PRIMARY KEY (tour_id, ord));
    -- AA-1488: vector(1536) on Dev; the checks only ask whether it is there, so without pgvector the type is plain text
    DO $$ BEGIN IF to_regtype('vector') IS NULL THEN CREATE DOMAIN public.vector AS text; END IF; END $$;
    ALTER TABLE geo.tour_place ADD COLUMN IF NOT EXISTS embedding vector;
"""


async def live_shape(conn) -> None:
    from test_aa712_migration_226 import _component_redirect_ddl      # CIS 285 is skipped by the replay too
    await conn.execute(DDL)
    await conn.execute(_component_redirect_ddl())
