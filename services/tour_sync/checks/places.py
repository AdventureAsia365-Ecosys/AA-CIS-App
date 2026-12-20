"""AA-1428 — checks of the places of a tour, its route graph and its place cards (schema geo, services/places/).

Proven on real Postgres by tests/integration/test_aa1428_tour_sync_checks_db.py."""
from __future__ import annotations

from services.places.days import RULE_VERSION
from services.places.read_model import KIND as PLACE_READ_KIND, STALE_CTE
from services.tour_sync.defs import (
    ACTIVE, INFO, LIVE, MUST, PLACE, Check, Repair, examples, since_baseline,
)

BACKFILL = Repair("route", "POST /admin/places/backfill", "Build the places of the listed tours again (dry run first, "
                  "it shows the cost: cents a tour). The route graph follows by itself.",
                  "Dựng lại địa danh cho các tour này (chạy thử trước, có ghi chi phí: vài cent một tour). Sơ đồ tuyến "
                  "tự cập nhật theo.")
GEOCODE = Repair("job", "place_geocode", "The next place job looks them up (free daily credits, reset at 00:00 UTC).",
                 "Job địa danh kế tiếp sẽ tra cứu (lượt miễn phí theo ngày, đặt lại lúc 00:00 UTC).")

CHECKS: tuple[Check, ...] = (
    Check("places_of_served_text", "places", MUST,
          "The places of a tour were built from a text, a tour version or a country it no longer has.",
          "Địa danh của tour được dựng từ một nội dung, phiên bản hoặc nước mà tour không còn dùng.",
          f"""WITH {LIVE} """ + since_baseline(
              f"""FROM live l JOIN geo.tour_build b ON b.source_id = l.source_id AND b.status IN ('ok', 'partial')
                    LEFT JOIN shared.countries co ON lower(co.name) = lower(btrim(b.country))
                   WHERE b.tour_id <> l.tour_id OR b.rule_version <> {RULE_VERSION} OR co.iso2 <> l.country_iso2
                      OR b.days_hash IS DISTINCT FROM encode(sha256(convert_to('{RULE_VERSION}' || chr(10)
                             || COALESCE(l.aa_itineraries, ''), 'UTF8')), 'hex')""",
              tour="l.tour_id", text_at="l.text_at"),
          BACKFILL),
    Check("tour_without_places", "places", MUST,
          "The places of a tour on sale were never built, so it has no stops, no route and no map.",
          "Địa danh của tour đang bán chưa từng được dựng, nên tour không có điểm dừng, tuyến hay bản đồ.",
          f"""WITH {LIVE} """ + since_baseline(
              """FROM live l LEFT JOIN geo.tour_build b ON b.source_id = l.source_id AND b.status IN ('ok', 'partial')
                   WHERE b.source_id IS NULL""", tour="l.tour_id", text_at="l.text_at"),
          BACKFILL),
    Check("place_on_removed_fact", "places", MUST,
          "A place of a tour rests on a fact the tour no longer has.",
          "Một địa danh của tour dựa trên dữ kiện mà tour không còn.",
          f"""WITH {LIVE}, gone AS (
                SELECT DISTINCT l.tour_id, l.text_at FROM live l JOIN geo.tour_place tp ON tp.source_id = l.source_id
                 CROSS JOIN LATERAL unnest(tp.atom_ids) u(id)
                 WHERE NOT EXISTS (SELECT 1 FROM acp_contract.v_active_tour_atoms v
                                    WHERE v.atom_id = u.id AND v.tour_id = l.tour_id AND NOT v.deleted))
              """ + since_baseline("FROM gone g", tour="g.tour_id", text_at="g.text_at"),
          BACKFILL),
    Check("places_not_complete", "places", INFO,
          "The last build of a tour's places was only partly done. The next build of the tour tries the rest again.",
          "Lần dựng địa danh gần nhất của tour chỉ xong một phần. Lần dựng kế tiếp của tour sẽ thử lại phần còn lại.",
          f"""WITH {LIVE} SELECT count(*)::int AS n, {examples("l.tour_id")}
                FROM live l JOIN geo.tour_build b ON b.source_id = l.source_id AND b.status = 'partial'""",
          BACKFILL),
    Check("pointer_to_merged_place", "places", MUST,
          "A tour, a photo or a place card still points at a place that was merged into another one.",
          "Tour, ảnh hoặc thẻ địa danh vẫn trỏ tới một địa danh đã được gộp vào địa danh khác.",
          f"""WITH merged AS (SELECT d.id FROM shared.destinations d WHERE d.duplicate_of IS NOT NULL), used AS (
                SELECT destination_id AS id FROM geo.tour_place
                UNION SELECT overnight_destination_id FROM geo.tour_day
                UNION SELECT destination_id FROM geo.place_name
                UNION SELECT destination_id FROM acp_shared.place_card
                UNION SELECT destination_id FROM shared.place_photo
                UNION SELECT suggested_destination_id FROM shared.photo_place_review WHERE state = 'open'
                UNION SELECT duplicate_of FROM shared.destinations)
              SELECT count(*)::int AS n, {examples("m.id")} FROM merged m JOIN used u ON u.id = m.id""",
          Repair("route", "POST /admin/places/dedupe/run", "Run the duplicate merge (dry run first, at most 50 cents).",
                 "Chạy gộp địa danh trùng (chạy thử trước, tối đa 50 cent)."), example=PLACE),
    Check("places_waiting_for_location", "places", INFO,
          "A place of a tour still has no coordinates.", "Một địa danh của tour chưa có toạ độ.",
          f"""WITH {LIVE}, k AS (
                SELECT tp.name_norm AS n, tp.country_norm AS c, tp.locality_norm AS l, tp.source_id
                  FROM geo.tour_place tp WHERE tp.destination_id IS NULL
                UNION SELECT td.anchor_norm, td.anchor_country_norm, td.anchor_locality_norm, td.source_id
                  FROM geo.tour_day td WHERE td.overnight_destination_id IS NULL AND td.anchor_norm IS NOT NULL)
              SELECT count(DISTINCT live.tour_id)::int AS n, {examples("live.tour_id")}
                FROM k JOIN live ON live.source_id = k.source_id
                JOIN geo.place_name pn ON pn.name_norm = k.n AND pn.country_norm = k.c AND pn.locality_norm = k.l
               WHERE pn.status = 'pending' OR (pn.status = 'resolved' AND pn.destination_id IS NOT NULL)""",
          GEOCODE),
    Check("graph_of_todays_places", "graph", MUST,
          "The stops of a tour are not the ones its places give today.",
          "Các điểm dừng của tour không phải là điểm dừng mà địa danh hôm nay tạo ra.",
          f"""WITH {LIVE}, gb AS (
                SELECT b.build_id, COALESCE((j.progress->>'attempt_started_at')::timestamptz, j.started_at, b.built_at)
                       AS read_at
                  FROM geo.graph_build b LEFT JOIN shared.job j ON j.id = b.job_id WHERE b.is_current),
              us AS (SELECT d.id, d.name, (d.geo_precision IS NOT DISTINCT FROM 'line') AS is_line
                       FROM shared.destinations d WHERE d.geo_status <> 'suspect' AND d.duplicate_of IS NULL),
              mainp AS (SELECT q.source_id, q.day_index, q.destination_id FROM (
                            SELECT tp.source_id, tp.day_index, tp.destination_id,
                                   rank() OVER (PARTITION BY tp.source_id, tp.day_index
                                                ORDER BY count(*) DESC, us.name COLLATE "C") AS rk
                              FROM geo.tour_place tp JOIN us ON us.id = tp.destination_id AND NOT us.is_line
                             GROUP BY tp.source_id, tp.day_index, tp.destination_id, us.name) q WHERE q.rk = 1),
              want AS (SELECT td.source_id, td.day_index,
                              CASE WHEN td.overnight_destination_id IS NULL OR u.is_line THEN mp.destination_id
                                   WHEN u.id IS NOT NULL THEN u.id END AS destination_id
                         FROM geo.tour_day td JOIN live l ON l.source_id = td.source_id
                         LEFT JOIN us u ON u.id = td.overnight_destination_id
                         LEFT JOIN mainp mp ON mp.source_id = td.source_id AND mp.day_index = td.day_index
                                           AND (td.overnight_destination_id IS NULL OR u.is_line)),
              have AS (SELECT s.source_id, s.day_index, s.destination_id FROM geo.tour_stop s
                         JOIN gb ON gb.build_id = s.build_id),
              bad AS (
                SELECT w.source_id FROM want w
                  LEFT JOIN have h ON h.source_id = w.source_id AND h.day_index = w.day_index
                                  AND h.destination_id = w.destination_id
                 WHERE w.destination_id IS NOT NULL GROUP BY w.source_id, w.day_index
                HAVING NOT bool_or(h.source_id IS NOT NULL)
                UNION
                SELECT h.source_id FROM have h WHERE NOT EXISTS (SELECT 1 FROM want w WHERE w.source_id = h.source_id
                                              AND w.day_index = h.day_index AND w.destination_id IS NOT NULL)
                UNION
                SELECT b.source_id FROM geo.tour_build b JOIN live l ON l.source_id = b.source_id CROSS JOIN gb
                 WHERE b.updated_at > gb.read_at)
              SELECT count(*)::int AS n, {examples("COALESCE(l.tour_id::text, b.source_id)")}
                FROM bad b LEFT JOIN live l ON l.source_id = b.source_id""",
          Repair("job", "tour_graph_build", "Any place job queues a new graph ($0, minutes). Retry the last one on the "
                 "Jobs page when it failed.", "Mỗi job địa danh đều xếp hàng dựng lại sơ đồ ($0, vài phút). Nếu lượt "
                 "cuối lỗi thì bấm Retry ở trang Jobs.")),
    # AA-1461: the stored places of TripPlanner country browse (gold_aa_internal.tour_place_read) are the rows of
    # catalog.v_tour_place, tour by tour (the job's own statement)
    Check("place_read_model_stale", "places", MUST,
          "The places TripPlanner's country pages read for a tour are not the places the tour has today.",
          "Địa danh mà trang quốc gia của TripPlanner đọc cho một tour không phải là địa danh tour có hôm nay.",
          f"""WITH {STALE_CTE} SELECT count(*)::int AS n, {examples("tour_id")} FROM stale""",
          Repair("job", PLACE_READ_KIND, "Queued by itself after every publish and every new tour graph ($0, minutes); "
                 "when the last one failed, retry it on the Jobs page.",
                 "Tự xếp hàng sau mỗi lần xuất bản và mỗi lần dựng sơ đồ tuyến ($0, vài phút); nếu lượt cuối lỗi thì "
                 "bấm Retry ở trang Jobs.")),
    Check("line_places_without_shape", "graph", INFO,
          "A river, road or trail of a tour has no drawn line yet: the map shows a dashed line.",
          "Sông, đường hoặc lối đi bộ của tour chưa có nét vẽ: bản đồ hiện nét đứt.",
          f"""WITH {LIVE} SELECT count(DISTINCT d.id)::int AS n, {examples("d.id")}
                FROM live l JOIN geo.tour_place tp ON tp.source_id = l.source_id
                JOIN shared.destinations d ON d.id = tp.destination_id AND d.geo_precision = 'line'
                 AND d.duplicate_of IS NULL
                LEFT JOIN geo.place_shape ps ON ps.destination_id = d.id
               WHERE ps.destination_id IS NULL OR ps.status IN ('pending', 'failed')""",
          Repair("route", "POST /admin/places/shapes/backfill", "Draw up to 50 places (dry run first, free credits).",
                 "Vẽ tối đa 50 địa danh (chạy thử trước, dùng lượt miễn phí)."), example=PLACE),
    Check("fact_without_card_link", "place_cards", INFO,
          "A fact names a place but was never looked up among the place cards, or its card was rejected.",
          "Một dữ kiện có địa danh nhưng chưa được tra với thẻ địa danh, hoặc thẻ của nó đã bị từ chối.",
          f"""WITH {LIVE}, {ACTIVE} SELECT count(DISTINCT l.tour_id)::int AS n, {examples("l.tour_id")}
                FROM act a JOIN live l ON l.tour_id = a.tour_id
                LEFT JOIN acp_shared.atom_place_card k ON k.atom_id = a.atom_id
                LEFT JOIN acp_shared.place_card pc ON pc.card_id = k.card_id
               WHERE btrim(COALESCE(a.place, '')) <> '' AND (k.atom_id IS NULL OR pc.status = 'rejected')""",
          Repair("job", "a3_atomize", "The links are made again each time the tour is read.",
                 "Liên kết được tạo lại mỗi lần tour được đọc.")),
)

__all__ = ["CHECKS"]
