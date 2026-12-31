"""AA-1428 — checks of what is read from a tour's text: the page, its atoms, Segments, scores and routes.

Proven on real Postgres by tests/integration/test_aa1428_tour_sync_checks_db.py (zero after the pipeline's own functions
ran, above zero for each planted fault). ``day headings`` is the SQL twin of
``itinerary_utils.parse_canonical_itinerary_days`` and the text hash the twin of ``atom_extraction.source_hash``."""
from __future__ import annotations

from services.acp_contract.route_detection import LEAST_DAYS, LEAST_PLACES, MOST_DAYS
from services.acp_contract.served_version import STAFF_DELETED
from services.tour_sync.defs import (
    ACTIVE, BASELINE, INFO, JOB, LIVE, MUST, SEGMENT, Check, Repair, examples, since_baseline,
)

RECOMPUTE = Repair("job", "recompute", "The next platform recompute rebuilds every score and route ($0, 16 to 52 "
                   "minutes). Any new atomize queues one; a held one is released on the Jobs page.",
                   "Lượt tính lại toàn nền kế tiếp dựng lại mọi điểm và tuyến ($0, 16 đến 52 phút). Mỗi lần đọc lại "
                   "tour đều xếp hàng một lượt; lượt đang bị giữ thì thả ở trang Jobs.")
PROMOTE = Repair("route", "POST /admin/tours/{tour_id}/versions/{n}/promote", "Publish the served version again from "
                 "the tour's Versions page: its facts are read again (about 1 cent a tour).",
                 "Đăng lại bản đang bán ở trang Phiên bản của tour: hệ thống đọc lại các đoạn của nó (khoảng 1 cent "
                 "một tour).")
BATCH = Repair("route", "POST /admin/ai-gateway/batches", "Send the listed tours as an atomize batch (dry run first): "
               "it reads only the missing days, about 1 cent a tour.",
               "Gửi các tour này thành một lô đọc lại (chạy thử trước): chỉ đọc những ngày còn thiếu, khoảng 1 cent "
               "một tour.")

# One row per day a page has. The heading rule of itinerary_utils (a range covers each of its days, at most 15).
PAGE_DAYS = r"""days AS (
        SELECT DISTINCT l.tour_id, l.version_id, l.text_at, d.n
          FROM live l
         CROSS JOIN LATERAL regexp_matches(l.aa_itineraries,
               '^Days?\s+(\d+)(?:[ \t]*(?:[-–]|to)[ \t]*(\d{1,3}))?\s+—', 'gn') m
         CROSS JOIN LATERAL generate_series(m[1]::int, CASE WHEN m[2]::int > m[1]::int
               AND m[2]::int <= m[1]::int + 14 THEN m[2]::int ELSE m[1]::int END) d(n))"""

# The journeys today's moments give: the SQL twin of route_detection.derive_routes (_runs, then _spans: runs of
# consecutive days cut into spans of MOST_DAYS, a trailing span shorter than LEAST_DAYS joins the one before; a span
# needs LEAST_DAYS days and LEAST_PLACES places). The moments are the rows run_route_detection reads (ranked, not
# excluded, current; the first day of the Segment's live atoms in that tour: run_route_detection's own read).
# A journey also names its hub (the family of tours that share it). Which tours form a family is found in code
# (route_detection.families), so the check compares what one row must agree on: the hub's name is the one of its hub,
# and all journeys of a tour sit in one hub (run_route_detection gives a tour one family). AA-1488
# S315: the first version joined a day table built from a MATERIALIZED moment CTE back to that CTE. atom_ranking is
# rewritten by every recompute, so its statistics are often stale; the planner then guessed 1 moment for ~17,000, ran
# that join as a nested loop that sorted and windowed every moment again for each moment, and the check never
# finished inside its 60 s timeout on Dev. Here the islands and spans are window functions over the moments, joined to
# nothing, so a wrong row guess cannot turn into a pairwise loop (the moment read itself uses index lookups).
# tests/integration/test_aa1428_routes_check_db.py pins the result against derive_routes and the time on a Dev-sized
# catalogue whose ranking statistics are made stale.
ROUTE_WANT = f"""mom AS (
        SELECT ar.segment_id, ar.tour_id, s.canonical_place AS place, min(a.itinerary_day)::int AS day
          FROM (SELECT DISTINCT segment_id, tour_id FROM acp_contract.atom_ranking
                 WHERE excluded_reason IS NULL AND superseded_at IS NULL) ar
          JOIN acp_contract.atom_segment s ON s.segment_id = ar.segment_id
          JOIN acp_contract.atom_segment_member m ON m.segment_id = ar.segment_id
          JOIN acp_contract.v_active_tour_atoms a ON a.atom_id = m.atom_id AND a.tour_id = ar.tour_id
         WHERE a.itinerary_day IS NOT NULL GROUP BY ar.segment_id, ar.tour_id, s.canonical_place),
      isl AS (SELECT mom.*, mom.day - dense_rank() OVER (PARTITION BY mom.tour_id ORDER BY mom.day) AS g FROM mom),
      pos AS (SELECT isl.*, dense_rank() OVER (PARTITION BY isl.tour_id, isl.g ORDER BY isl.day) AS rn FROM isl),
      sp AS (SELECT pos.*, max(pos.rn) OVER (PARTITION BY pos.tour_id, pos.g) AS len FROM pos),
      want AS (SELECT sp.tour_id, min(sp.day) AS f, max(sp.day) AS l,
                      jsonb_agg(sp.segment_id ORDER BY sp.day, sp.segment_id COLLATE "C") AS ids
                 FROM sp
                GROUP BY sp.tour_id, sp.g, LEAST((sp.rn - 1) / {MOST_DAYS}, CASE
                         WHEN sp.len > {MOST_DAYS} AND sp.len % {MOST_DAYS} BETWEEN 1 AND {LEAST_DAYS - 1}
                         THEN sp.len / {MOST_DAYS} - 1 ELSE (sp.len - 1) / {MOST_DAYS} END)
               HAVING count(DISTINCT sp.day) >= {LEAST_DAYS} AND count(DISTINCT sp.place) >= {LEAST_PLACES})"""

MASTER_FIELDS = ("aa_name", "aa_subtitle", "aa_summary", "aa_description", "aa_itineraries", "mobile_card_text",
                 "seo_title", "seo_meta")
MASTER_JSON = {"aa_highlights": "[]", "seo_keywords_used": "[]", "og_tags": "{}"}

CHECKS: tuple[Check, ...] = (
    Check("master_equals_version", "published_text", MUST,
          "The page a tour serves is not the text of the version it says it serves.",
          "Trang đang bán của tour không trùng với nội dung phiên bản mà nó ghi là đang dùng.",
          f"""SELECT count(*)::int AS n, {examples("pt.tour_id")}
                FROM gold_aa_internal.published_tours pt
                LEFT JOIN silver_aa_internal.generated_content g ON g.id = pt.generated_content_id
               WHERE pt.tenant_id = '00000000-0000-0000-0000-000000000001'::uuid AND pt.master_status = 'active'
                 AND pt.deleted_at IS NULL
                 AND (g.id IS NULL OR g.tour_id <> pt.tour_id OR """
          + " OR ".join(f"pt.{c} IS DISTINCT FROM g.{c}" for c in MASTER_FIELDS) + " OR "
          + " OR ".join(f"COALESCE(pt.{c}, '{d}'::jsonb) IS DISTINCT FROM COALESCE(g.{c}, '{d}'::jsonb)"
                        for c, d in MASTER_JSON.items()) + ")",
          PROMOTE, needs_empty_queue=False),
    Check("live_tour_on_dead_source", "published_text", MUST,
          "A tour is on sale although its source row was deleted or replaced.",
          "Tour vẫn đang bán dù dòng nguồn của nó đã bị xoá hoặc thay thế.",
          f"""SELECT count(*)::int AS n, {examples("pt.tour_id")}
                FROM gold_aa_internal.published_tours pt
                JOIN silver_aa_internal.raw_tours rt ON rt.tour_id = pt.tour_id
               WHERE pt.tenant_id = '00000000-0000-0000-0000-000000000001'::uuid AND pt.master_status = 'active'
                 AND pt.deleted_at IS NULL AND NOT (rt.source_status = 'active' AND rt.deleted_at IS NULL)""",
          Repair("person", "Master Content › Set inactive", "Set the tour inactive, or restore its source. Either "
                 "takes effect at once.", "Tắt tour, hoặc khôi phục dòng nguồn. Cả hai có hiệu lực ngay."),
          needs_empty_queue=False),
    Check("quality_score_of_version", "published_text", MUST,
          "A tour shows the quality score of an older check of its text.",
          "Tour hiển thị điểm chất lượng của một lần chấm cũ.",
          f"""WITH {LIVE}, q AS (
                SELECT DISTINCT ON (s.generated_content_id) s.generated_content_id, s.id
                  FROM silver_aa_internal.quality_scores s
                 ORDER BY s.generated_content_id, s.evaluated_at DESC, s.id DESC)
              SELECT count(*)::int AS n, {examples("l.tour_id")}
                FROM live l JOIN q ON q.generated_content_id = l.version_id
               WHERE l.quality_score_id IS DISTINCT FROM q.id""",
          Repair("script", "scripts/aa983_backfill_quality_score_id.py", "Run the score pointer script (dry run first, "
                 "$0).", "Chạy script gắn lại điểm (chạy thử trước, $0)."), needs_empty_queue=False),
    Check("live_tour_without_score", "published_text", INFO,
          "A tour on sale was never scored.", "Tour đang bán chưa từng được chấm điểm.",
          f"""WITH {LIVE} SELECT count(*)::int AS n, {examples("l.tour_id")} FROM live l
               WHERE NOT EXISTS (SELECT 1 FROM silver_aa_internal.quality_scores s
                                  WHERE s.generated_content_id = l.version_id)""",
          Repair("route", "POST /admin/tours/{tour_id}/generated/{content_id}/revalidate", "Score it again from the "
                 "tour page (a paid judge call).", "Chấm lại ở trang tour (một lượt gọi AI có phí)."),
          needs_empty_queue=False),
    Check("source_facts_newer_than_page", "source_marks", INFO,
          "The source row changed after the page was written. Changes of the supplier, SKU, links, price or group size "
          "alone are not counted.",
          "Dòng nguồn đã đổi sau khi trang được viết. Không tính khi chỉ đổi nhà cung cấp, SKU, đường dẫn, giá hoặc cỡ "
          "đoàn.",
          f"""WITH {LIVE}, wrote AS (
                SELECT l.tour_id, COALESCE(fs.created_at, o.created_at, l.text_at) AS facts_read_at
                  FROM live l
                  LEFT JOIN silver_aa_internal.generated_content c ON c.id = l.version_id
                  LEFT JOIN acp_shared.fact_sheet fs ON fs.fs_id = c.fs_id
                  LEFT JOIN LATERAL (
                        SELECT g.created_at FROM silver_aa_internal.generated_content g
                         WHERE g.tour_id = l.tour_id AND g.version_num <= l.version_num
                           AND NOT (g.metadata ? 'copy_repair_of') AND NOT (g.metadata ? 'recompose_of')
                         ORDER BY g.version_num DESC LIMIT 1) o ON true)
              SELECT count(DISTINCT w.tour_id)::int AS n, {examples("w.tour_id")}
                FROM wrote w
                JOIN silver_aa_internal.raw_tour_revision r ON r.tour_id = w.tour_id AND r.created_at > w.facts_read_at
               WHERE NOT r.fields <@ ARRAY['supplier_id', 'sku', 'links', 'price_raw', 'group_size']""",
          Repair("route", "POST /admin/run-tour-async", "Read the change on the tour page. If the page is wrong, "
                 "rewrite it (about 6 cents a tour).", "Xem thay đổi ở trang tour. Nếu trang sai, viết lại (khoảng 6 "
                 "cent một tour)."), needs_empty_queue=False),
    Check("source_mark_on_repaired_text", "source_marks", MUST,
          "The warning \"source facts changed\" stayed on the version before a sentence repair, so nobody sees it.",
          "Cảnh báo \"dữ liệu nguồn đã đổi\" nằm lại ở phiên bản trước khi sửa câu nên không ai thấy.",
          f"""WITH {LIVE} SELECT count(DISTINCT l.tour_id)::int AS n, {examples("l.tour_id")}
                FROM live l
                JOIN silver_aa_internal.generated_content p
                  ON p.id::text = COALESCE(l.metadata->>'copy_repair_of', l.metadata->>'recompose_of')
                JOIN shared.source_change_mark m ON m.object_kind = 's1' AND m.object_id = p.id
                 AND m.source_kind = 'raw_tour' AND m.cleared_at IS NULL
               WHERE NOT EXISTS (SELECT 1 FROM shared.source_change_mark x WHERE x.object_kind = 's1'
                                    AND x.object_id = l.version_id AND x.source_kind = 'raw_tour')""",
          Repair("route", "POST /admin/quality/lineage/fanout/{tour_id}/recheck", "Re-check the tour against its "
                 "source ({\"source_kind\": \"raw_tour\", \"dry_run\": false}, $0).",
                 "Kiểm lại tour với dòng nguồn ({\"source_kind\": \"raw_tour\", \"dry_run\": false}, $0)."),
          needs_empty_queue=False),

    # ── atoms ──
    Check("tour_without_atoms", "atoms", MUST,
          "A tour on sale has no facts read from its text, so it has no places, scores or routes.",
          "Tour đang bán chưa có đoạn dữ kiện nào được đọc từ nội dung, nên không có địa danh, điểm hay tuyến.",
          f"""WITH {LIVE} SELECT count(*)::int AS n, {examples("l.tour_id")} FROM live l
               WHERE NOT EXISTS (SELECT 1 FROM acp_contract.tour_atoms a
                                  WHERE a.tour_id = l.tour_id AND NOT a.deleted)""",
          Repair("route", "POST /admin/atoms/atomize", "Read the tour's facts (about 1 cent a tour).",
                 "Đọc dữ kiện của tour (khoảng 1 cent một tour).")),
    Check("atoms_of_served_text", "atoms", MUST,
          "The facts of a tour were read from a text it no longer serves.",
          "Dữ kiện của tour được đọc từ một nội dung mà tour không còn dùng.",
          f"""WITH {LIVE}, want AS (
                SELECT l.tour_id, l.text_at, encode(sha256(convert_to('TOUR: ' || l.aa_name
                         || CASE WHEN l.aa_summary <> '' THEN E'\\n\\nSUMMARY: ' || l.aa_summary ELSE '' END
                         || COALESCE((SELECT E'\\n\\nHIGHLIGHTS:\\n- ' || string_agg(h.v, E'\\n- ' ORDER BY h.i)
                              FROM jsonb_array_elements_text(CASE WHEN jsonb_typeof(l.aa_highlights) = 'array'
                                   THEN l.aa_highlights ELSE '[]'::jsonb END) WITH ORDINALITY h(v, i)), '')
                         || CASE WHEN l.aa_itineraries <> '' THEN E'\\n\\nITINERARY:\\n' || l.aa_itineraries
                                 ELSE '' END, 'UTF8')), 'hex') AS hash
                  FROM live l)
              """ + since_baseline("""FROM want w WHERE EXISTS (
                   SELECT 1 FROM acp_contract.tour_atoms a WHERE a.tour_id = w.tour_id AND a.owner_scope = 'platform'
                      AND NOT a.deleted AND a.source_hash IS DISTINCT FROM w.hash)""", tour="w.tour_id",
                                   text_at="w.text_at"),
          PROMOTE),
    Check("day_read_for_served_version", "atoms", MUST,
          "A day of the page was never read for the version on sale.",
          "Một ngày trên trang chưa từng được đọc cho phiên bản đang bán.",
          f"WITH {LIVE}, {PAGE_DAYS} " + since_baseline(
              """FROM days d WHERE NOT EXISTS (SELECT 1 FROM acp_contract.atomize_day_fingerprint f
                   WHERE f.tenant_tour_version_id = d.version_id AND f.day_number = d.n)""", tour="d.tour_id",
              text_at="d.text_at"),
          BATCH),
    Check("days_match_atoms", "atoms", MUST,
          "A day of the page has no facts, or facts sit on a day the page no longer has. A day whose facts staff "
          "deleted is not counted.",
          "Một ngày trên trang không có dữ kiện, hoặc dữ kiện nằm ở ngày mà trang không còn. Không tính ngày mà nhân "
          "viên đã xoá dữ kiện.",
          f"""WITH {LIVE}, {PAGE_DAYS}, ad AS (
                SELECT DISTINCT a.tour_id, a.itinerary_day::int AS n FROM acp_contract.tour_atoms a
                 WHERE a.owner_scope = 'platform' AND (NOT a.deleted
                        OR a.human_seam_notes @> '[{{"kind": "{STAFF_DELETED}"}}]'::jsonb)),
              bad AS (
                SELECT d.tour_id, d.text_at FROM days d LEFT JOIN ad ON ad.tour_id = d.tour_id AND ad.n = d.n
                 WHERE ad.n IS NULL
                UNION ALL
                SELECT l.tour_id, l.text_at FROM live l JOIN acp_contract.tour_atoms a ON a.tour_id = l.tour_id
                   AND a.owner_scope = 'platform' AND NOT a.deleted
                 WHERE EXISTS (SELECT 1 FROM days x WHERE x.tour_id = l.tour_id)
                   AND NOT EXISTS (SELECT 1 FROM days x WHERE x.tour_id = l.tour_id AND x.n = a.itinerary_day))
              """ + since_baseline("FROM bad b", tour="b.tour_id", text_at="b.text_at"),
          PROMOTE),
    Check("staff_deleted_atom_back", "atoms", MUST,
          "A fact that staff deleted is in use again.", "Một dữ kiện nhân viên đã xoá lại đang được dùng.",
          f"""WITH gone AS (
                SELECT DISTINCT ON (j.payload->>'source_ref') j.payload->>'source_ref' AS atom_id,
                       j.payload->>'reason' AS reason
                  FROM shared.job j WHERE j.kind = 'source_fanout' AND j.payload->>'source_kind' = 'atom'
                 ORDER BY j.payload->>'source_ref', j.created_at DESC)
              SELECT count(*)::int AS n, {examples("a.tour_id")}
                FROM acp_contract.v_active_tour_atoms a LEFT JOIN gone g ON g.atom_id = a.atom_id
               WHERE NOT a.deleted AND (g.reason = 'atom_deleted'
                      OR a.human_seam_notes @> '[{{"kind": "{STAFF_DELETED}"}}]'::jsonb)""",
          Repair("route", "PATCH /admin/atoms/{atom_id}", "Delete it again on Atom curation; it now stays deleted.",
                 "Xoá lại ở trang Atom curation; từ nay nó sẽ không quay lại.")),
    Check("atomize_steps_incomplete", "jobs", MUST,
          "The last reading of a tour did not finish one of its later steps (grouping, scores, place cards or places).",
          "Lần đọc gần nhất của tour chưa làm xong một bước phía sau (gom nhóm, điểm, thẻ địa danh hoặc địa danh).",
          f"""WITH {LIVE}, j AS (
                SELECT DISTINCT ON (x.payload->>'tour_id') x.payload->>'tour_id' AS tour_id,
                       x.payload->>'version_id' AS version_id, x.status, x.result
                  FROM shared.job x
                 WHERE x.kind = 'a3_atomize' AND x.status IN ('succeeded', 'failed', 'cancelled')
                   AND x.finished_at >= {BASELINE}
                   AND COALESCE(x.result->'atomize'->>'status', '') <> 'superseded'
                 ORDER BY x.payload->>'tour_id', x.finished_at DESC)
              SELECT count(*)::int AS n, {examples("l.tour_id")}
                FROM j JOIN live l ON l.tour_id::text = j.tour_id AND l.version_id::text = j.version_id
               WHERE j.status <> 'succeeded' OR j.result->>'segment_score_route' IS DISTINCT FROM 'ok'
                  OR j.result->>'brand_fit_cache_cleared' LIKE 'failed%'
                  OR j.result->>'place_cards_relink' LIKE 'failed%' OR j.result->>'place_extract' LIKE '%failed%'""",
          Repair("job", "a3_atomize", "Press Retry on the failed job on the Jobs page: the days already read are "
                 "skipped, the steps run again. When the job says succeeded, publish the served version again instead.",
                 "Bấm Retry job lỗi ở trang Jobs: các ngày đã đọc được bỏ qua, chỉ chạy lại các bước còn thiếu. Nếu "
                 "job ghi là thành công thì đăng lại bản đang bán.")),

    # ── Segments ──
    Check("atom_in_two_segments", "segments", MUST,
          "A fact counts in more than one moment, so two scores are too high.",
          "Một dữ kiện được tính ở nhiều hơn một khoảnh khắc, khiến hai điểm bị cao hơn thật.",
          f"""WITH {ACTIVE}, d AS (
                SELECT a.atom_id, a.tour_id FROM act a
                  JOIN acp_contract.atom_segment_member m ON m.atom_id = a.atom_id
                 GROUP BY a.atom_id, a.tour_id HAVING count(*) > 1)
              SELECT count(*)::int AS n, {examples("d.tour_id")} FROM d""",
          Repair("script", "scripts/aa1428/double_segment_atoms.py", "Run the cleanup script (it counts first, removes "
                 "only what it showed, keeps a restore file).",
                 "Chạy script dọn (đếm trước, chỉ xoá đúng những dòng đã in, có tệp khôi phục).")),
    Check("segment_on_dead_atoms", "segments", MUST,
          "A moment still rests on facts that were removed from a tour.",
          "Một khoảnh khắc vẫn dựa trên dữ kiện đã bị gỡ khỏi tour.",
          f"WITH {LIVE} " + since_baseline(
              """FROM live l JOIN acp_contract.tour_atoms t ON t.tour_id = l.tour_id
                   AND (t.deleted OR t.is_empty_marker)
                   JOIN acp_contract.atom_segment_member m ON m.atom_id = t.atom_id""", tour="l.tour_id",
              text_at="l.text_at"),
          PROMOTE),
    Check("segment_spans_countries", "segments", MUST,
          "One moment joins tours of two countries.", "Một khoảnh khắc gộp tour của hai nước.",
          f"""WITH {ACTIVE}, x AS (
                SELECT m.segment_id FROM acp_contract.atom_segment_member m JOIN act a ON a.atom_id = m.atom_id
                  JOIN silver_aa_internal.raw_tours rt ON rt.tour_id = a.tour_id
                 WHERE NULLIF(btrim(rt.country), '') IS NOT NULL
                 GROUP BY m.segment_id HAVING count(DISTINCT lower(btrim(rt.country))) > 1)
              SELECT count(*)::int AS n, {examples("x.segment_id")} FROM x""",
          PROMOTE, example=SEGMENT),
    Check("tour_without_segment", "segments", INFO,
          "A tour names places but belongs to no moment. Tours with only generic place names are normal here.",
          "Tour có địa danh nhưng không thuộc khoảnh khắc nào. Tour chỉ có tên địa danh chung chung là bình thường.",
          f"""WITH {LIVE}, {ACTIVE}, named AS (
                SELECT DISTINCT a.tour_id FROM act a WHERE a.place ~ '[[:upper:]]' AND a.action IS NOT NULL
                   AND a.activity_type IS NOT NULL AND a.activity_type <> 'transit')
              SELECT count(*)::int AS n, {examples("l.tour_id")} FROM named JOIN live l ON l.tour_id = named.tour_id
               WHERE NOT EXISTS (SELECT 1 FROM act a JOIN acp_contract.atom_segment_member m ON m.atom_id = a.atom_id
                                  WHERE a.tour_id = l.tour_id)""",
          RECOMPUTE),

    # ── scores and routes ──
    Check("recompute_not_finished", "scores", MUST,
          "The last recompute of scores and routes failed or is held, and no later one succeeded.",
          "Lượt tính lại điểm và tuyến gần nhất bị lỗi hoặc đang bị giữ, và chưa có lượt nào sau đó thành công.",
          f"""WITH ok AS (
                SELECT max(COALESCE((j.progress->>'attempt_started_at')::timestamptz, j.started_at)) AS at
                  FROM shared.job j WHERE j.kind = 'recompute' AND j.status = 'succeeded'
                   AND j.payload->>'scope' = 'platform')
              SELECT count(*)::int AS n, {examples("j.id")} FROM shared.job j CROSS JOIN ok
               WHERE j.kind = 'recompute' AND j.status IN ('failed', 'stopped_budget')
                 AND j.created_at >= {BASELINE} AND (ok.at IS NULL OR j.created_at > ok.at)""",
          Repair("route", "POST /admin/job-runner/jobs/{id}/release-jev-cap", "Release the held job, or retry the "
                 "failed one, on the Jobs page. The job shows its estimated cost.",
                 "Thả job đang bị giữ, hoặc Retry job lỗi, ở trang Jobs. Job có ghi chi phí ước tính."),
          needs_empty_queue=False, example=JOB),
    Check("scores_of_todays_moments", "scores", MUST,
          "A moment of a live tour has no score, or a score exists for a moment the tour no longer has.",
          "Một khoảnh khắc của tour đang bán chưa có điểm, hoặc có điểm cho khoảnh khắc mà tour không còn.",
          f"""WITH {ACTIVE}, mk AS (SELECT DISTINCT market FROM acp_contract.atom_ranking WHERE superseded_at IS NULL),
              want AS (SELECT DISTINCT mk.market, a.tour_id, m.segment_id
                         FROM acp_contract.atom_segment_member m JOIN act a ON a.atom_id = m.atom_id CROSS JOIN mk),
              have AS (SELECT market, tour_id, segment_id FROM acp_contract.atom_ranking WHERE superseded_at IS NULL),
              diff AS ((SELECT * FROM want EXCEPT SELECT * FROM have) UNION ALL
                       (SELECT * FROM have EXCEPT SELECT * FROM want))
              SELECT count(DISTINCT d.tour_id)::int AS n, {examples("d.tour_id")} FROM diff d""",
          RECOMPUTE),
    Check("score_values_of_todays_atoms", "scores", MUST,
          "A score was counted from older facts: the text length, the number of tours or the questions differ.",
          "Điểm được tính từ dữ kiện cũ: độ dài nội dung, số tour hoặc số câu hỏi không còn khớp.",
          f"""WITH {ACTIVE}, cur AS (
                SELECT m.segment_id, sum(length(COALESCE(a.evidence, a.text, ''))) AS said,
                       count(DISTINCT a.tour_id) AS rec
                  FROM acp_contract.atom_segment_member m JOIN act a ON a.atom_id = m.atom_id GROUP BY m.segment_id)
              SELECT count(DISTINCT r.segment_id)::int AS n, {examples("r.segment_id")}
                FROM acp_contract.atom_ranking r JOIN cur ON cur.segment_id = r.segment_id
                JOIN acp_contract.atom_segment s ON s.segment_id = r.segment_id
               WHERE r.superseded_at IS NULL AND r.excluded_reason IS NULL AND (r.said <> cur.said
                  OR r.recurrence <> cur.rec
                  OR (s.questions_count IS NOT NULL AND r.questions <> s.questions_count))""",
          RECOMPUTE, example=SEGMENT),
    Check("questions_not_matched", "scores", INFO,
          "A scored moment never had travellers' questions matched to it. The nightly pass fills these.",
          "Một khoảnh khắc đã có điểm nhưng chưa được ghép câu hỏi của khách. Lượt chạy ban đêm sẽ ghép.",
          f"""SELECT count(DISTINCT r.segment_id)::int AS n, {examples("r.segment_id")}
                FROM acp_contract.atom_ranking r JOIN acp_contract.atom_segment s ON s.segment_id = r.segment_id
               WHERE r.superseded_at IS NULL AND r.excluded_reason IS NULL AND s.questions_count IS NULL""",
          Repair("job", "landing_sweep", "The nightly pass (17:00 to 22:00 UTC) matches them.",
                 "Lượt chạy ban đêm (17:00 đến 22:00 UTC) sẽ ghép."), example=SEGMENT),
    Check("routes_of_todays_moments", "routes", MUST,
          "A journey of a tour is not the one its moments give today.",
          "Một hành trình của tour không phải là hành trình mà các khoảnh khắc hôm nay tạo ra.",
          f"""WITH {ROUTE_WANT},
              have AS (SELECT tour_id, first_day::int AS f, last_day::int AS l, ordered_segment_ids AS ids,
                              hub_id, hub_name
                         FROM acp_contract.route WHERE superseded_at IS NULL),
              bad AS (SELECT COALESCE(w.tour_id, h.tour_id) AS tour_id
                        FROM want w FULL JOIN have h ON h.tour_id = w.tour_id AND h.f = w.f AND h.l = w.l
                       WHERE w.tour_id IS NULL OR h.tour_id IS NULL OR h.ids IS DISTINCT FROM w.ids
                      UNION SELECT h.tour_id FROM have h JOIN acp_contract.hub hb ON hb.hub_id = h.hub_id
                             WHERE hb.hub_name <> h.hub_name
                      UNION SELECT h.tour_id FROM have h GROUP BY h.tour_id
                            HAVING count(DISTINCT h.hub_id) + max((h.hub_id IS NULL)::int) > 1)
              SELECT count(*)::int AS n, {examples("bad.tour_id")} FROM bad""",
          RECOMPUTE),
    Check("tour_without_route", "routes", INFO,
          "A tour with facts on two or more days and at two or more places has no journey.",
          "Tour có dữ kiện ở từ hai ngày và hai địa danh trở lên nhưng chưa có hành trình nào.",
          f"""WITH {LIVE}, {ACTIVE}, span AS (
                SELECT l.tour_id FROM live l JOIN act a ON a.tour_id = l.tour_id
                 WHERE a.itinerary_day IS NOT NULL AND btrim(COALESCE(a.place, '')) <> '' GROUP BY l.tour_id
                HAVING count(DISTINCT a.itinerary_day) >= {LEAST_DAYS}
                   AND count(DISTINCT lower(btrim(a.place))) >= {LEAST_PLACES})
              SELECT count(*)::int AS n, {examples("s.tour_id")} FROM span s
               WHERE NOT EXISTS (SELECT 1 FROM acp_contract.route r WHERE r.tour_id = s.tour_id
                                    AND r.superseded_at IS NULL)""",
          Repair("job", "recompute", "The next platform recompute makes the journeys ($0). A tour that stays on the "
                 "list has no ranked moments on two days in a row: look at the facts of its days.",
                 "Lượt tính lại toàn nền kế tiếp tạo hành trình ($0). Tour nào vẫn còn trong danh sách là chưa có "
                 "khoảnh khắc được xếp hạng ở hai ngày liền nhau: xem lại dữ kiện của từng ngày.")),
)

__all__ = ["CHECKS"]
