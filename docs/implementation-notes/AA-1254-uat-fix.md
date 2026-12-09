# AA-1254 (with AA-1368 and AA-1392): CIS fixes from the S309 Today UAT

Lane `l11-uat-fix-cis` of S309. Source: the S309 Today UAT report in the root repo
(`docs/audits/2026-12-09-S309-today-uat/README.md`, sections 4 to 6: D1 and findings F1, F2, F3, F5, F6, F7, F9).
One PR, one commit per finding. No migration, no new setting, no new route.

## Decisions

- **D1, cover tile.** Today's "Live tours without a cover photo" now opens `/admin/photos?cover=missing&tab=tours`:
  the Tours tab lists exactly the live tours without the cover travellers see, and says how many ("683 live tours
  without a cover photo"). The list is `GET /admin/photos/tour-coverage?cover=missing`, built from the same served set
  (`SERVED_TOURS_SQL`) and the same cover test (`HAS_COVER_SQL`, the position 1 row of `shared.v_tour_photos`) as the
  tile's count (`COVER_COVERAGE_SQL`), so the list total is the tile number. `only_missing` does not apply in that
  mode (it would break the parity); "Show every tour" leaves it.
- **D1, unread alerts.** The alerts row opens `/admin/notifications?unread=1`. The notifications page keeps its
  "Unread only" toggle in the address now (it was component state), so the link and the toggle are one filter.
- **F2 (tech lead decision S309).** In "Review Queue: ready to review", an assigned row is due by its reviewer's due
  date (`review_queue.due_at`), as the Review Queue page and its `?due=late` / `?due=today` filters count it; an
  unassigned row keeps the waiting-time rule (`created_at` + `cis.today.sla_hours_review_waiting`). The CIS 533 CHECK
  ties `assigned_to` and `due_at`, so "has a due date" is "assigned". Built generically: `ItemSource.own_due` (an SQL
  expression of the row's own deadline) drives the late / due-today counts and each item's due time; the tile's due
  time is the earlier of the earliest own deadline and the oldest undated row plus the allowed hours (`Tile.row_due`,
  `open_items.mixed_due`). The "assigned to me" tile (`own_due`) is unchanged.
- **F1, docs language.** The docs reader takes the page language from the address (`?lang=en|vi`) for that visit and
  never stores it; only a click on the EN / VI switch is remembered (`aa_docs_lang`). A link straight to a `.vi.md`
  copy is rewritten to its original with `&lang=vi` instead of writing the stored choice. "Your job here" names its
  language (`&lang=en` / `&lang=vi`). A page opened from inside a visit that names a language keeps it.
- **F3, overview at 390 px.** The uptime strips (services and external) take the room their table cell or phone card
  gives them (`ui.tsx stripBox`: up to 220 / 200 px, `max-width: 100%`, clipped, cells may shrink to 0, no gap past
  24 cells). On a phone card the strip sat next to its long column label and its minimum width (one px per cell plus
  a 2 px gap) pushed the card 11 px wider than the screen.
- **F5, setting key in a bell message.** The ops check texts name thresholds by setting key (the e-mail keeps them).
  `GET /admin/notifications` now replaces each key the compiled defaults know with `the setting "<label>"` (the label
  Platform › Settings shows), at read time, so the rows already in the bell read plainly too. Unknown keys stay.
- **F6.** Under a reviewer filter the Review Queue's empty state names that filter ("Nothing is assigned to you",
  "No tour is late", ...); "All reviewers" keeps "Review queue is empty".
- **F7.** A due day before today or more than a year ahead shows an inline error under the field (it only disabled
  Assign before). The break-glass account (`staff_directory.is_breakglass`: its username or addresses) is never a
  reviewer: not in the picker, never the default reviewer, never auto-assigned, and the assign API refuses it (the
  API checks the assignee against the same reviewer list).
- **F9, deep link through sign-in.** `signInReturnPath` refused any `next` with an encoded `/`, and the docs reader's
  `?path=docs%2Fguides%2F…` always has one, so a signed-out docs link landed on the default page. The dot-segment and
  encoded-separator checks now apply to the path part only; the query and the hash are values. The proxy never sees
  the `#doc-…` hash (the browser keeps it on `/login`), so the sign-in page adds it to the page it returns to
  (`returnWithHash`, headings only: `#` + up to 200 of `[A-Za-z0-9%._~-]`).

## Changed

- Tile `tours_without_cover` filter `{}` → `{"cover": "missing", "tab": "tours"}`; `UnreadAlerts.href` →
  `/admin/notifications?unread=1`.
- `review_queue_summary` also answers `oldest_undated`.
- `open_items.counts_sql` / `items_sql` take an optional `own_due`; `item_out` an optional `own_due`.
- `reviewer` picker, default reviewer and auto-assign skip the break-glass row (`can_review`).
- Notification `message` goes through `notification_labels.plain_message`.
- Frontend: Photos reads `?tab=` / `?cover=missing`; Notifications reads `?unread=1`; the docs reader reads `?lang=`;
  `roleGuideHref` adds `&lang=`; the login form carries the heading hash.

## Tradeoffs

- F5 at read time rather than in the check texts: one place, it also fixes stored rows, and the tech lead's e-mail
  keeps the exact key. Cost: a regex per bell row (at most 200 per page).
- F2 keeps the Today item order by waiting time (oldest first), not by due date: the items are still the queue's
  oldest rows, now with the right due time and band each.
- D1 lists every live tour without a cover on one page (no pager), like the Tours tab already does for every tour.
- F1: an address language wins over the stored choice for that visit. Someone who opens a `?lang=vi` link and then
  wants English clicks EN, which both remembers English and rewrites the address.

## Should know

- The cross-app count (`workqueue.counts.v1`) is unchanged: `review_waiting` still answers no late / due today there.
- No threshold was added: the 200-character cap of a carried hash and the 24-cell gap switch are technical limits of
  a format and a drawing, not policy values.
- Parity tests: `tests/integration/test_aa1127_photo_coverage_db.py` (cover list total = tile count),
  `test_aa1156_my_work_counts.py` (the tile against the list route), `test_aa1368_review_assignment.py` (Today's
  late / due today = the Review Queue's `?due=late` / `?due=today` when every row is assigned).
- e2e specs updated: `today-links` (cover tile filter), `today-journey` (alerts link), `today-role-guide` (`&lang=`,
  and the Vietnamese-then-English check of F1).
