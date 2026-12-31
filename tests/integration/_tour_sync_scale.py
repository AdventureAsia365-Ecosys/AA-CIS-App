"""AA-1428 (S315) — a Dev-sized catalogue of invented tours for the timing tests of the tour sync checks.

The sizes follow the Dev row counts of root docs/architecture/db-schema-reference.md (12 Dec 2026): about 1,000 tours,
63,000 atoms, 12,700 Segments, 19,000 Segment members and 96,000 ranking rows (five markets plus one older version).
Some Segments are shared by many tours, as the busy places are on Dev, so a query that pairs every tour of a Segment
with every atom of that Segment shows its cost here. Invented names only; run inside the test's own transaction."""

MASTER = "00000000-0000-0000-0000-000000000001"

STATEMENTS = (
    """CREATE TEMP TABLE zz_scale_tour ON COMMIT DROP AS
         SELECT g AS n, md5('zz1428 scale tour ' || g)::uuid AS tour_id, 3 + (g % 10) AS days
           FROM generate_series(1, $1::int) g""",
    f"""INSERT INTO silver_aa_internal.raw_tours (tour_id, tenant_id, batch_id, src_name, country, source_status,
                                                   source_group_id, source_version)
          SELECT tour_id, '{MASTER}', '11111111-1111-1111-1111-111111111111', 'zz1428 Velmora scale ' || n, 'Vietnam',
                 'active', tour_id, 1 FROM zz_scale_tour""",
    f"""INSERT INTO silver_aa_internal.generated_content (id, tour_id, tenant_id, version_num, aa_name, status,
                                                           metadata)
          SELECT md5('zz1428 scale version ' || n)::uuid, tour_id, '{MASTER}', 1, 'Velmora scale ' || n, 'approved',
                 '{{}}'::jsonb FROM zz_scale_tour""",
    # one tour in twenty is switched off: its atoms leave acp_contract.v_active_tour_atoms
    f"""INSERT INTO gold_aa_internal.published_tours (tour_id, generated_content_id, tenant_id, aa_name, master_status)
          SELECT tour_id, md5('zz1428 scale version ' || n)::uuid, '{MASTER}', 'Velmora scale ' || n,
                 (CASE WHEN n % 20 = 0 THEN 'inactive' ELSE 'active' END)::gold_aa_internal.master_status_enum
            FROM zz_scale_tour""",
    # 63 atoms a tour on its days (one in seventeen has no day)
    """INSERT INTO acp_contract.tour_atoms (atom_id, tour_id, text, itinerary_day, owner_scope, place, action)
         SELECT 'zz_a' || t.n || '_' || k, t.tour_id, 'Velmora fact',
                CASE WHEN k % 17 = 0 THEN NULL ELSE 1 + k % t.days END, 'platform', 'Velmora spot ' || k, 'visit'
           FROM zz_scale_tour t CROSS JOIN generate_series(0, 62) k""",
    # 200 busy Segments shared by many tours, the rest small
    """INSERT INTO acp_contract.atom_segment (segment_id, canonical_place, canonical_action)
         SELECT 'zz_s' || g, 'Corran spot ' || (g % 4000), 'visit' FROM generate_series(1, 12700) g""",
    # 19 atoms of each tour in a Segment: 6 in a busy one, 13 in a small one
    """INSERT INTO acp_contract.atom_segment_member (segment_id, atom_id)
         SELECT CASE WHEN k < 6 THEN 'zz_s' || (1 + (t.n * 7 + k * 13) % 200)
                     ELSE 'zz_s' || (201 + (t.n * 19 + k) % 12500) END,
                'zz_a' || t.n || '_' || (k * 3)
           FROM zz_scale_tour t CROSS JOIN generate_series(0, 18) k
         ON CONFLICT DO NOTHING""",
    # five markets of current rows for every (Segment, tour) pair plus an older US version; some rows excluded
    """INSERT INTO acp_contract.atom_ranking (market, tour_id, segment_id, version, superseded_at, excluded_reason)
         SELECT mk, p.tour_id, p.segment_id, v, CASE WHEN v = 1 THEN now() - interval '1 day' END,
                CASE WHEN p.segment_id LIKE 'zz_s9%' THEN 'transit' END
           FROM (SELECT DISTINCT m.segment_id, a.tour_id FROM acp_contract.atom_segment_member m
                   JOIN acp_contract.tour_atoms a ON a.atom_id = m.atom_id
                  WHERE m.segment_id LIKE 'zz_s%') p
          CROSS JOIN unnest(ARRAY['US', 'AU', 'UK', 'CA', 'DE']) mk CROSS JOIN generate_series(1, 2) v
          WHERE v = 2 OR mk = 'US'""",
    # AA-1488: 4,000 places, two places a day (about 15,000), one in eight without a point; a graph of the same days
    "UPDATE silver_aa_internal.raw_tours rt SET duration = t.days || ' days' FROM zz_scale_tour t "
    "WHERE rt.tour_id = t.tour_id",
    """INSERT INTO shared.destinations (id, name, country, lat, lng, located_by, geo_status, name_norm, geo_precision)
         SELECT md5('zz1428 scale place ' || g)::uuid, 'Velmora scale place ' || g, 'Vietnam', 15.5, 108.5, 'manual', 'ok',
                'velmora scale place ' || g, 'point' FROM generate_series(1, 4000) g""",
    """INSERT INTO geo.tour_place (component_id, source_id, tour_id, day_index, name, name_norm, country, country_norm,
                                    locality_norm, destination_id, activity, intensity_level, season_months,
                                    duration_hint, text_extract, text_hash, atom_ids)
         SELECT gen_random_uuid(), t.tour_id::text, t.tour_id, d, 'Spot ' || k, 'spot ' || (t.n * 31 + d * 7 + k) % 9000,
                'Vietnam', 'vietnam', '',
                CASE WHEN (t.n + d + k) % 8 > 0
                     THEN md5('zz1428 scale place ' || (1 + (t.n * 31 + d * 7 + k) % 4000))::uuid END,
                'cultural_heritage', 'leisurely', '{}', 'half_day', 'x', 'x', '{}'
           FROM zz_scale_tour t CROSS JOIN LATERAL generate_series(1, t.days) d CROSS JOIN generate_series(1, 2) k""",
    "UPDATE geo.graph_build SET is_current = false WHERE is_current",
    "INSERT INTO geo.graph_build (build_id, is_current) VALUES (md5('zz1428 scale graph')::uuid, true)",
    """INSERT INTO geo.tour_stop (build_id, source_id, day_index, destination_id, country, source)
         SELECT DISTINCT ON (tp.source_id, tp.day_index) md5('zz1428 scale graph')::uuid, tp.source_id,
                tp.day_index, tp.destination_id, 'Vietnam', 'overnight'
           FROM geo.tour_place tp JOIN zz_scale_tour t ON t.tour_id = tp.tour_id WHERE tp.destination_id IS NOT NULL
          ORDER BY tp.source_id, tp.day_index, tp.component_id""",
)

STORED_PLACES = """INSERT INTO gold_aa_internal.tour_place_read (tour_id, ord, day_number, destination_id, lat, lng)
         SELECT tp.tour_id, row_number() OVER (PARTITION BY tp.tour_id ORDER BY tp.day_index, tp.component_id)::int,
                tp.day_index, tp.destination_id, 15.5, 108.5
           FROM geo.tour_place tp JOIN zz_scale_tour t ON t.tour_id = tp.tour_id WHERE tp.destination_id IS NOT NULL"""

TABLES = ("silver_aa_internal.raw_tours", "silver_aa_internal.generated_content", "gold_aa_internal.published_tours",
          "acp_contract.tour_atoms", "acp_contract.atom_segment", "acp_contract.atom_segment_member",
          "acp_contract.atom_ranking", "acp_contract.route", "shared.destinations", "geo.tour_place", "geo.tour_stop")


async def build(conn, tours: int = 1000) -> None:
    """Load the catalogue and refresh the planner's statistics (ANALYZE runs inside a transaction)."""
    await conn.execute(STATEMENTS[0], tours)
    for sql in STATEMENTS[1:]:
        await conn.execute(sql)
    tables = list(TABLES)
    if await conn.fetchval("SELECT to_regclass('gold_aa_internal.tour_place_read')"):      # only in the live shape
        await conn.execute(STORED_PLACES)
        tables.append("gold_aa_internal.tour_place_read")
    # two tours in three have vectors; without pgvector the column is text (the shape helper) or real[] (AA-1181's)
    kind = await conn.fetchval("SELECT atttypid::regtype::text FROM pg_attribute "
                               "WHERE attrelid = 'geo.tour_place'::regclass AND attname = 'embedding'")
    if kind:
        numbers = ",".join(["0.1"] * 1536)
        await conn.execute("UPDATE geo.tour_place tp SET embedding = '" + (f"{{{numbers}}}" if kind.endswith("[]")
                           else f"[{numbers}]") + "' FROM zz_scale_tour t WHERE tp.tour_id = t.tour_id AND t.n % 3 > 0")
    for table in tables:
        await conn.execute(f"ANALYZE {table}")
