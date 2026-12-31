"""AA-1428 — checks of the photos of a tour, the stored place covers and the public pages' cache.

Proven on real Postgres by tests/integration/test_aa1428_tour_sync_checks_db.py."""
from __future__ import annotations

from services.tour_sync.defs import INFO, LIVE, MUST, PHOTO, PLACE, Check, Repair, examples

RECHECK = Repair("route", "POST /admin/photos/match", "Run the photo match with the part \"recheck\" (dry run first, "
                 "$0). It also runs by itself after every place build.",
                 "Chạy khớp ảnh với phần \"recheck\" (chạy thử trước, $0). Việc này cũng tự chạy sau mỗi lần dựng địa "
                 "danh.")
FOLDERS = Repair("route", "POST /admin/photos/match", "Run the photo match for folders (dry run first, $0). A photo "
                 "set by hand is changed on the photo itself.",
                 "Chạy khớp thư mục ảnh (chạy thử trước, $0). Ảnh đã gắn bằng tay thì sửa ngay trên ảnh.")

CHECKS: tuple[Check, ...] = (
    Check("tour_without_own_photo", "photos", INFO,
          "A tour on sale has no photo of its own: its page shows photos of its places, or none.",
          "Tour đang bán chưa có ảnh riêng: trang của tour dùng ảnh của các địa danh, hoặc không có ảnh.",
          f"""WITH {LIVE} SELECT count(*)::int AS n, {examples("l.tour_id")} FROM live l
               WHERE NOT EXISTS (SELECT 1 FROM shared.place_photo p WHERE p.tour_id = l.tour_id
                                    AND p.status = 'matched')""",
          Repair("person", "Content › Photos", "Link the tour's photo folder on Content › Photos, or add its photos to "
                 "the shared folder; the nightly sync takes them.",
                 "Gắn thư mục ảnh của tour ở Content › Photos, hoặc thêm ảnh vào thư mục chung; lượt đồng bộ ban đêm "
                 "sẽ lấy về."), needs_empty_queue=False),
    Check("photo_follows_its_folder", "photos", MUST,
          "A photo sits on another tour than its folder.", "Ảnh đang gắn với một tour khác với thư mục của nó.",
          f"""SELECT count(*)::int AS n, {examples("p.id")} FROM shared.place_photo p
                JOIN shared.photo_folder_link l ON l.drive_folder_id = p.drive_folder_id
               WHERE p.match_source = 'auto' AND p.status NOT IN ('rejected', 'gone', 'error')
                 AND p.tour_id IS DISTINCT FROM l.tour_id""",
          FOLDERS, example=PHOTO),
    Check("flagged_photo_on_show", "photos", MUST,
          "A photo that seems to show another country is on show before a person answered.",
          "Ảnh có vẻ thuộc nước khác đang được hiển thị trước khi có người trả lời.",
          f"""SELECT count(*)::int AS n, {examples("p.id")} FROM shared.place_photo p
                JOIN shared.photo_place_review r ON r.photo_id = p.id
               WHERE r.kind = 'wrong_country' AND r.state = 'open' AND p.status = 'matched'""",
          Repair("route", "POST /admin/photos/review/places/decision", "Answer the photo on Content › Photos › Review.",
                 "Trả lời ảnh đó ở Content › Photos › Review."), needs_empty_queue=False, example=PHOTO),
    Check("photo_on_replaced_tour", "photos", INFO,
          "A photo is still on an older version of a tour that was uploaded again.",
          "Ảnh vẫn gắn với phiên bản nguồn cũ của một tour đã được tải lên lại.",
          f"""SELECT count(*)::int AS n, {examples("p.id")} FROM shared.place_photo p
                JOIN silver_aa_internal.raw_tours rt ON rt.tour_id = p.tour_id
               WHERE p.status = 'matched' AND NOT (rt.source_status = 'active' AND rt.deleted_at IS NULL)
                 AND EXISTS (SELECT 1 FROM silver_aa_internal.raw_tours a WHERE a.source_key = rt.source_key
                                AND a.source_status = 'active' AND a.deleted_at IS NULL)""",
          FOLDERS, example=PHOTO),
    Check("photo_place_left_the_tour", "photos", INFO,
          "A photo shows a place its tour no longer visits. It is right when the file name names that place.",
          "Ảnh mang địa danh mà tour không còn đi qua. Vẫn đúng nếu tên tệp ghi rõ địa danh đó.",
          f"""WITH {LIVE} SELECT count(*)::int AS n, {examples("p.id")} FROM shared.place_photo p
                JOIN live l ON l.tour_id = p.tour_id
               WHERE p.status = 'matched' AND p.destination_match_source = 'auto' AND p.destination_id IS NOT NULL
                 AND EXISTS (SELECT 1 FROM geo.tour_place tp WHERE tp.source_id = l.source_id)
                 AND NOT EXISTS (SELECT 1 FROM geo.tour_place tp WHERE tp.source_id = l.source_id
                                    AND tp.destination_id = p.destination_id)
                 AND NOT EXISTS (SELECT 1 FROM geo.tour_stop s JOIN geo.graph_build gb ON gb.build_id = s.build_id
                                    AND gb.is_current WHERE s.source_id = l.source_id
                                    AND s.destination_id = p.destination_id)""",
          RECHECK, example=PHOTO),
    Check("place_cover_of_its_photo", "place_covers", MUST,
          "The stored cover of a place is not its first photo, or the photo it shows has left the place.",
          "Ảnh bìa lưu sẵn của địa danh không phải ảnh đầu tiên của nó, hoặc ảnh đó đã rời khỏi địa danh.",
          f"""SELECT count(*)::int AS n, {examples("d.id")} FROM shared.destinations d
                LEFT JOIN shared.v_destination_photos p ON p.destination_id = d.id AND p.position = 1
               WHERE (d.cover_image_url IS NULL AND p.destination_id IS NOT NULL)
                  OR (position('/content/photos/' IN d.cover_image_url) > 0
                      AND (p.destination_id IS NULL OR position(p.path || '?' IN d.cover_image_url) = 0))""",
          RECHECK, example=PLACE),
    Check("public_pages_before_last_change", "page_cache", MUST,
          "A tour was published within the last hour and the public trip pages were not told to drop their old copy.",
          "Một tour vừa được đăng trong một giờ qua nhưng các trang công khai chưa được báo bỏ bản cũ.",
          f"""WITH {LIVE}, told AS (
                SELECT max(j.finished_at) AS at FROM shared.job j
                 WHERE j.kind = 'tripplanner_purge' AND j.status = 'succeeded' AND j.result->>'delivered' = 'true'
                   AND (j.payload ? 'event_key' OR j.payload ? 'catalog_text'))
              SELECT count(DISTINCT l.tour_id)::int AS n, {examples("l.tour_id")} FROM live l CROSS JOIN told
                JOIN shared.job p ON p.kind = 'a3_atomize' AND p.payload->>'version_id' = l.version_id::text
                 AND p.created_at > now() - interval '1 hour'
               WHERE told.at IS NULL OR told.at < p.created_at""",
          Repair("job", "tripplanner_purge", "Retry the last purge job on the Jobs page ($0). Without it the pages "
                 "renew themselves within an hour.", "Bấm Retry job xoá bản lưu gần nhất ở trang Jobs ($0). Nếu không, "
                 "các trang cũng tự làm mới trong vòng một giờ.")),
)

__all__ = ["CHECKS"]
