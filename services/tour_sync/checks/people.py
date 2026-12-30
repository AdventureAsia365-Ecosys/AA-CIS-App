"""AA-1428 — checks of what people hold that comes from a tour's text: agency copies, articles and topics, reviews,
drafts, reference prices and search data.

An agency's text belongs to the agency: an older copy is a list for a person, but a copy nobody was told about (no
"source changed" mark) is wrong. Proven by tests/integration/test_aa1428_tour_sync_checks_db.py."""
from __future__ import annotations

from services.tour_sync.defs import (
    ACTIVE, ARTICLE, BASELINE, INFO, KEY, LIVE, MUST, REVIEW, SEGMENT, TOPIC, VERSION, Check, Repair, examples,
)

RECHECK_MASTER = Repair("route", "POST /admin/quality/lineage/fanout/{tour_id}/recheck", "Re-check what was written "
                        "from the tour ({\"source_kind\": \"master\", \"dry_run\": false}, $0): it marks them, it "
                        "rewrites nothing.", "Kiểm lại những gì được viết từ tour ({\"source_kind\": \"master\", "
                        "\"dry_run\": false}, $0): chỉ đánh dấu, không viết lại gì.")
# AA-1442: queue the follow of the agency copies again for the listed tours (a source_fanout re-check of the Master
# with follow_copies; dry run first, then the pin of the list). Paid: each queued copy is a T2 rewrite within the cap.
FOLLOW_AGAIN = Repair("script", "scripts/aa1442/follow_copies.py", "Run the follow script for these tours (it lists "
                      "them first, $0; with the pin it queues the follow again: each copy is rewritten within the "
                      "monthly cap, kept if the agency edited it).", "Chạy script follow cho các tour này (liệt kê "
                      "trước, $0; có pin thì xếp lại việc follow: mỗi bản được viết lại trong mức trần tháng, giữ "
                      "nguyên nếu đại lý đã tự sửa).")
AGENCY = Repair("person", "Content studio", "The agency decides: it asks for a new version or keeps its own text.",
                "Đại lý quyết định: yêu cầu bản mới hoặc giữ nội dung của mình.")

# The newest usable copy each agency has of each tour, whichever version of the tour it was written from (AA-1493: a
# replaced tour keeps its key, and the agency's page keeps the copy of the old version). A rejected / failed version is
# skipped before the pick: the page still shows the copy before it.
COPIES = """copy AS (
        SELECT DISTINCT ON (v.tenant_id, crt.source_key) v.id, crt.source_key, v.created_at, v.status, v.qa_status
          FROM gold_aa_internal.tenant_tour_versions v
          JOIN gold_aa_internal.published_tours cpt ON cpt.id = v.published_tour_id
          JOIN silver_aa_internal.raw_tours crt ON crt.tour_id = cpt.tour_id
         WHERE v.status NOT IN ('rejected', 'failed')
         ORDER BY v.tenant_id, crt.source_key, v.created_at DESC, v.version_number DESC)"""
# AA-1442: the newest follow of each tour (services/quality/t2_follow, stored in the source_fanout job result).
FOLLOWS = """fol AS (
        SELECT DISTINCT ON (j.payload ->> 'tour_id') j.payload ->> 'tour_id' AS tour_id, j.created_at,
               j.result -> 't2_follow' AS follow
          FROM shared.job j
         WHERE j.kind = 'source_fanout' AND j.status = 'succeeded' AND j.result ? 't2_follow'
         ORDER BY j.payload ->> 'tour_id', j.created_at DESC)"""
# The copies a follow left out (the check agency_copy_not_followed; also read by scripts/aa1442/follow_copies.py).
NOT_FOLLOWED_CTE = f"""{LIVE}, {COPIES}, {FOLLOWS}"""
NOT_FOLLOWED_FROM = """FROM copy c JOIN live l ON l.source_key = c.source_key
                JOIN fol f ON f.tour_id = l.tour_id::text AND f.created_at >= l.text_at
               WHERE c.created_at < l.text_at
                 AND NOT (COALESCE(f.follow -> 'decided', '[]'::jsonb) ? c.id::text)"""
# The moments that still have a live fact.
ALIVE = """alive AS (SELECT DISTINCT m.segment_id FROM acp_contract.atom_segment_member m
                       JOIN act a ON a.atom_id = m.atom_id)"""

# The reviews of an agency's newest copy that were closed without an answer (a person's dismissal names who did it), and
# the brand scores made before their moment got new facts. Also read by the two repair scripts in scripts/aa1428/.
UNANSWERED_CTE = """newest AS (
                SELECT DISTINCT ON (v.tenant_id, v.published_tour_id) v.id, v.status, v.qa_status
                  FROM gold_aa_internal.tenant_tour_versions v
                 ORDER BY v.tenant_id, v.published_tour_id, v.version_number DESC)"""
UNANSWERED_FROM = """FROM silver_aa_internal.review_queue rq
                JOIN newest ON newest.id = rq.tenant_tour_version_id
               WHERE rq.review_status = 'dismissed' AND rq.reviewed_by IS NULL AND rq.reviewer_notes IS NULL
                 AND (newest.status = 'needs_review' OR newest.qa_status = 'escalated')
                 AND NOT EXISTS (SELECT 1 FROM silver_aa_internal.review_queue p
                                  WHERE p.tenant_tour_version_id = rq.tenant_tour_version_id
                                    AND p.review_status = 'pending')"""
OLD_SCORE_CTE = f"""{ACTIVE}, newest AS (
                SELECT m.segment_id, max(a.created_at) AS at FROM act a
                  JOIN acp_contract.atom_segment_member m ON m.atom_id = a.atom_id GROUP BY m.segment_id)"""
OLD_SCORE_FROM = f"""FROM acp_shared.debate_brand_fit_cache b JOIN newest n ON n.segment_id = b.segment_id
               WHERE n.at >= {BASELINE} AND b.computed_at < n.at"""

CHECKS: tuple[Check, ...] = (
    Check("agency_copy_not_marked", "agency_copies", MUST,
          "An agency's copy of a tour is older than the tour's text and nobody was told.",
          "Bản tour của đại lý cũ hơn nội dung tour mà không có cảnh báo nào.",
          f"""WITH {LIVE}, {COPIES} SELECT count(*)::int AS n, {examples("l.tour_id")}
                FROM copy c JOIN live l ON l.source_key = c.source_key
               WHERE l.text_at >= {BASELINE} AND c.created_at < l.text_at
                 AND NOT EXISTS (SELECT 1 FROM shared.source_change_mark m WHERE m.object_kind = 't2'
                                    AND m.object_id = c.id AND m.source_kind = 'master'
                                    AND m.changed_at >= l.text_at)""",
          RECHECK_MASTER),
    Check("agency_copy_older_than_tour", "agency_copies", INFO,
          "An agency still shows a copy written from an older text of the tour.",
          "Đại lý vẫn hiển thị bản viết từ nội dung cũ của tour.",
          f"""WITH {LIVE}, {COPIES} SELECT count(*)::int AS n, {examples("c.id")}
                FROM copy c JOIN live l ON l.source_key = c.source_key WHERE c.created_at < l.text_at""",
          AGENCY, example=VERSION),
    Check("agency_copy_not_followed", "agency_copies", MUST,
          "A tour's new text was followed, but an agency's copy written before it was neither rewritten, nor queued, "
          "nor kept with a notice.",
          "Nội dung mới của tour đã được follow, nhưng một bản của đại lý viết trước đó không được viết lại, không "
          "được xếp hàng, cũng không được giữ kèm thông báo.",
          f"""WITH {NOT_FOLLOWED_CTE} SELECT count(*)::int AS n, {examples("l.tour_id")}
              {NOT_FOLLOWED_FROM}""",
          FOLLOW_AGAIN),
    Check("agency_copy_refresh_failed", "agency_copies", INFO,
          "The automatic rewrite of an agency's copy after a fact change did not finish; the copy stays older.",
          "Lượt tự viết lại bản của đại lý sau khi dữ kiện đổi không xong; bản đó vẫn là bản cũ.",
          """SELECT count(*)::int AS n, (array_agg(DISTINCT v.id::text ORDER BY v.id::text))[1:10] AS examples
               FROM shared.job j
               JOIN gold_aa_internal.tenant_tour_versions v ON v.id = (j.payload ->> 'version_id')::uuid
              WHERE j.kind = 't2_rewrite' AND j.payload ->> 'trigger' = 'fact_change' AND v.status = 'failed'
                AND NOT EXISTS (SELECT 1 FROM gold_aa_internal.tenant_tour_versions n
                                 WHERE n.tenant_id = v.tenant_id AND n.published_tour_id = v.published_tour_id
                                   AND n.version_number > v.version_number)""",
          AGENCY, needs_empty_queue=False, example=VERSION),
    Check("agency_review_closed_by_publish", "reviews", MUST,
          "A review an agency waits for was closed although nobody answered it.",
          "Một lượt duyệt mà đại lý đang chờ đã bị đóng dù chưa ai trả lời.",
          f"""WITH {UNANSWERED_CTE}
              SELECT count(*)::int AS n, {examples("rq.id")} {UNANSWERED_FROM}""",
          Repair("script", "scripts/aa1428/reopen_agency_reviews.py", "Run the reopen script (it lists the rows first, "
                 "$0). A row a person closed on purpose is kept closed there.",
                 "Chạy script mở lại (liệt kê trước, $0). Dòng mà một người đã chủ ý đóng thì giữ đóng ngay trong "
                 "script đó."),
          needs_empty_queue=False, example=REVIEW),
    Check("review_of_replaced_version", "reviews", MUST,
          "A review waits for a version older than the one on sale; approving it would bring the old text back.",
          "Một lượt duyệt đang chờ cho phiên bản cũ hơn bản đang bán; duyệt nó sẽ đưa nội dung cũ trở lại.",
          f"""WITH {LIVE} SELECT count(*)::int AS n, {examples("rq.id")} FROM silver_aa_internal.review_queue rq
                JOIN live l ON l.tour_id = rq.tour_id
                JOIN silver_aa_internal.generated_content g ON g.id = rq.generated_content_id
               WHERE rq.review_status = 'pending' AND g.version_num <= l.version_num""",
          Repair("route", "POST /admin/review-queue/{id}/reject", "Reject the row in the Review Queue.",
                 "Từ chối dòng đó trong Review Queue."), needs_empty_queue=False, example=REVIEW),
    Check("draft_of_replaced_text", "reviews", INFO,
          "A person's open draft was copied from a text that has been replaced.",
          "Bản nháp đang mở của một người được sao từ nội dung đã bị thay thế.",
          f"""WITH {LIVE} SELECT count(*)::int AS n, {examples("l.tour_id")} FROM live l
                JOIN silver_aa_internal.generated_content g ON g.tour_id = l.tour_id AND g.status = 'draft'
                 AND g.id <> l.version_id
               WHERE g.origin = 'human' AND COALESCE(g.parent_version_num, 0) <> l.version_num""",
          Repair("person", "Versions page", "Its writer discards it, or copies the edit onto the live version.",
                 "Người viết bỏ bản nháp, hoặc chép phần sửa sang bản đang bán."), needs_empty_queue=False),
    Check("article_not_marked", "agency_articles", MUST,
          "An agency article written before a tour's new text carries no \"source changed\" mark.",
          "Bài viết của đại lý viết trước nội dung mới của tour nhưng không có dấu \"nguồn đã đổi\".",
          f"""WITH {LIVE}, at AS (
                SELECT a.atom_id, l.tour_id, l.text_at FROM acp_contract.tour_atoms a
                  JOIN live l ON l.tour_id = a.tour_id AND l.text_at >= {BASELINE}),
              cited AS (
                SELECT cp.piece_id, at.text_at, at.tour_id FROM acp_shared.content_piece cp
                  JOIN acp_shared.angle_gate_request r ON r.request_id = cp.angle_gate_request_id
                  JOIN at ON at.atom_id = r.atom_id
                 WHERE cp.status IN ('approved', 'held') AND cp.created_at < at.text_at
                UNION
                SELECT cp.piece_id, at.text_at, at.tour_id FROM acp_shared.content_piece cp
                 CROSS JOIN LATERAL jsonb_array_elements(CASE jsonb_typeof(cp.writer_input->'route_moments')
                       WHEN 'array' THEN cp.writer_input->'route_moments' ELSE '[]'::jsonb END) mo
                  JOIN at ON at.atom_id = mo->>'atom_id'
                 WHERE cp.status IN ('approved', 'held') AND cp.created_at < at.text_at)
              SELECT count(DISTINCT c.piece_id)::int AS n, {examples("c.tour_id")} FROM cited c
               WHERE NOT EXISTS (SELECT 1 FROM shared.source_change_mark m WHERE m.object_kind = 't9'
                                    AND m.object_id = c.piece_id AND m.source_kind = 'master'
                                    AND m.changed_at >= c.text_at)""",
          RECHECK_MASTER),
    Check("brand_fit_older_than_moment", "agency_topics", MUST,
          "An agency's brand score of a moment was made before the moment got new facts.",
          "Điểm phù hợp thương hiệu của đại lý cho một khoảnh khắc được chấm trước khi khoảnh khắc có dữ kiện mới.",
          f"""WITH {OLD_SCORE_CTE}
              SELECT count(DISTINCT b.segment_id)::int AS n, {examples("b.segment_id")} {OLD_SCORE_FROM}""",
          Repair("script", "scripts/aa1428/clear_old_brand_scores.py", "Run the script that clears these stored scores "
                 "(it lists them first). The agency's next plan makes them again (cents).",
                 "Chạy script xoá các điểm đã lưu này (liệt kê trước). Kế hoạch kế tiếp của đại lý sẽ chấm lại (vài "
                 "cent)."), example=SEGMENT),
    Check("topic_without_moment", "agency_topics", INFO,
          "A topic or an article request of an agency stands on a moment, a fact or a journey that is gone.",
          "Chủ đề hoặc yêu cầu bài viết của đại lý dựa trên khoảnh khắc, dữ kiện hoặc hành trình không còn.",
          f"""WITH {ACTIVE}, {ALIVE}, bad AS (
                SELECT s.subject_id::text AS id FROM acp_shared.subject s
                  LEFT JOIN acp_contract.route r ON r.route_id = s.route_id
                 WHERE s.state = 'picked' AND (r.superseded_at IS NOT NULL OR (s.segment_id IS NOT NULL
                       AND NOT EXISTS (SELECT 1 FROM alive v WHERE v.segment_id = s.segment_id)))
                UNION
                SELECT q.request_id::text FROM acp_shared.angle_gate_request q
                 WHERE q.status <> 'approved' AND NOT EXISTS (SELECT 1 FROM act a WHERE a.atom_id = q.atom_id))
              SELECT count(*)::int AS n, {examples("bad.id")} FROM bad""",
          Repair("person", "Content studio", "The recompute moves what it can; for the rest the agency picks another "
                 "topic.", "Lượt tính lại tự chuyển những gì có thể; phần còn lại đại lý chọn chủ đề khác."),
          example=TOPIC),
    Check("reference_price_missing", "reference_prices", INFO,
          "The source row has a price text but no reference price was read from it.",
          "Dòng nguồn có ghi giá nhưng chưa đọc ra giá tham chiếu.",
          f"""WITH {LIVE} SELECT count(*)::int AS n, {examples("l.tour_id")} FROM live l
               WHERE l.price_raw ~ '[0-9]' AND NOT EXISTS (
                     SELECT 1 FROM silver_aa_internal.tour_reference_price p WHERE p.source_key = l.source_key)""",
          Repair("route", "POST /admin/reference-prices/parse", "Read the prices (dry run first, $0). A text the "
                 "reader cannot parse stays here.", "Đọc giá (chạy thử trước, $0). Dòng ghi giá không đọc được sẽ vẫn "
                 "ở đây."),
          needs_empty_queue=False),
    Check("reference_price_of_old_text", "reference_prices", INFO,
          "The price text of the source changed after the reference price was read.",
          "Giá ghi ở nguồn đã đổi sau khi đọc giá tham chiếu.",
          f"""WITH {LIVE} SELECT count(*)::int AS n, {examples("l.source_key")} FROM live l
                JOIN silver_aa_internal.tour_reference_price p ON p.source_key = l.source_key
               WHERE p.price_raw_seen IS DISTINCT FROM l.price_raw""",
          Repair("person", "Reference prices", "A person confirms the price on the Reference prices page.",
                 "Một người xác nhận giá ở trang Reference prices."), needs_empty_queue=False, example=KEY),
    Check("tour_without_search_data", "search_data", INFO,
          "A tour has no search data yet: its title and keywords were written without it.",
          "Tour chưa có dữ liệu tìm kiếm: tiêu đề và từ khoá được viết mà không có nó.",
          f"""WITH {LIVE} SELECT count(*)::int AS n, {examples("l.tour_id")} FROM live l
               WHERE NOT EXISTS (SELECT 1 FROM silver_aa_internal.seo_context s WHERE s.tour_id = l.tour_id)""",
          Repair("job", "s1_seo_prefetch", "The tour's next rewrite fetches it (a paid call under the run budget).",
                 "Lần viết lại kế tiếp của tour sẽ lấy (lượt gọi có phí, nằm trong ngân sách chạy).")),
)

__all__ = ["CHECKS"]
