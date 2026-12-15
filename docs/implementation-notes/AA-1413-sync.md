# AA-1413 — Drive source registry and full-tree photo walk: the code (sync by source, walk, Sources tab)

S312 lane l10 (Claude Code). The code PR of MIG-4: it needs CIS 541 (`AA-1413.md`, the migration-only PR) applied on
Dev first; readiness requires 541. It adds CIS 542, the three scale settings with their readers (S313 split, below).

## Decisions

- **One job per source.** `photo_sync` takes `{source_id}`; the daily schedule enqueues one job per active source with
  key `photo_sync:<source_id>:<day>`, so Sri Lanka's two folders run the same night. A source whose own job is queued
  or running is skipped (a manual Sync now); a job of the old folder-list payload skips the whole run once (only during
  the deploy). A job queued before the deploy (`{"folders": [...]}`) still runs: each folder is mapped to its source by
  Drive id (the seed holds the seven old folders).
- **Parallel sources are a setting read on every claim.** `JobKind` got `concurrency_cap` (a sync reader, never
  raising) bounded by `concurrency` (the ceiling, here the setting's upper bound 6, read from its definition at import).
  `Worker.caps()` uses `JobKind.cap()`. The claim's cap is global (running count of the kind across workers), so two
  workers never exceed it. The default 2 means two photo_sync jobs can hold two main slots at 04:00 ICT.
- **The walk** (`drive.walk_tree`) lists folder by folder level, four listings at once (`LIST_FANOUT`, a technical
  constant), paged by `list_children`. Depth limit = setting `cis.photos.sync_walk_max_depth` (12); a deeper folder is
  counted as `depth_limit` and makes the walk incomplete. Shortcuts: a folder target is walked once (a folder already
  seen = `shortcut_loop`), a file target is read with `files.get` (unreadable = `shortcut_unreadable`). A file met twice
  is `duplicate_item`. Everything that is not a photo is counted by reason (`skip_reason`): video, doc, sheet,
  desktop_ini, other; the sync adds oversize, decode_error, deferred_cap, shortcut_elsewhere.
- **A photo** is an `image/*` item (not SVG) or an untyped binary with a photo extension (`.jfif` etc.); its real format
  is read from its bytes (`sync.sniff`: Pillow + pillow-heif for HEIC; Pillow 13 reads AVIF), so a PNG named `.jpg` is
  stored as `.png` with `image/png`.
- **md5 before download.** The sync reads the stored renditions of every listed md5 (`MD5_STORED_SQL`, first row
  stored with it). A listed file whose md5 is stored is not downloaded: its row points at the same S3 objects and
  carries the same sha256, so the photo views de-duplicate it as before. "Unchanged" is now "same md5" when both sides
  have one (a rename or a metadata edit no longer re-downloads), else the old modifiedTime rule (rows from before 541).
- **Per-run cap** (`cis.photos.sync_max_new_per_run`, 600): download attempts count; a file past the cap gets no row
  this run (counted `deferred`), so the next run picks it up and the gone sweep still sees it in the listing.
- **Moves** follow the file: the upsert now writes `drive_root_id`, `country` and `drive_source_id` on conflict (it
  kept the first values before). A country change clears a `country_cover` role (one cover per country index).
  A file reached through a shortcut whose row belongs to another source stays with that source (`shortcut_elsewhere`).
- **Gone** (`sync.mark_gone`): only after a complete walk, never with a trial `limit`, never in a dry run, only for
  photo kinds. Rows of the source (or, for a row without a source, of its Drive root) not seen become `gone` with
  `gone_at`; a rejected row keeps `rejected`; a tour / country cover role is cleared. A file seen again gets `gone_at`
  NULL and its status recomputed (a hand-matched row is `matched` again).
- **Kinds.** `place_library`: no tour folder (the place matcher is AA-1414); `sheets` and `root`: no photo imported,
  counts only (a root source records its child folders and how many are not sources yet; the Preview lists them with
  "Use this folder", which previews the child so a person picks its country).
- **Preview** runs in the API (the CIS task role already reads the Drive key) inside a 20 s budget (API Gateway 29 s);
  a bigger tree answers what it read with `complete: false`. It suggests a kind and, when exactly one country name or
  alias is a word of the folder name, a country; staff always pick the country.
- **Who.** Preview, add, change and Sync now are `photos.bulk` (admin, content_lead), like the other bulk photo jobs;
  the list is a read. The content role sees the list without the buttons.

- **Review fixes (S313, resumed lane).** (1) Drive answers a listing of a folder the reader key cannot open with an
  empty list, not an error: the job now reads the source itself first (`_check_readable`, 403/404 = NonRetryable with
  a sharing hint on the source row), and a complete walk that saw no photo never marks anything gone
  (`gone_not_marked: empty_walk`), so a sharing change can never soft-delete a whole country. (2) Sync now and the
  daily run take the same advisory lock (`photo_sync_job.SCHEDULE_LOCK`), so a source never gets two jobs at once.
  (3) A gone photo is never put back in the catalogue by hand: the assign route refuses to match it (409; reject
  still works), the folder-wide tour change and the photo sheet skip gone rows.
- **Second review fixes (S313).** (1) **Overlapping sources.** The unique `drive_id` guards only a source's own
  folder, so a source inside another one (a place library inside a country folder) would be walked by both and its
  rows would flip source, country and sheet facts every night. Now the job hands every other registered source's
  Drive id (active or not) to `walk_tree(other_sources=...)`: such a folder is not entered (counted `other_source`,
  listed in `WalkResult.nested_sources` with its path; the walk stays complete), and `mark_gone(skip_paths=...)` spares
  this source's rows stored under that path (they move to the inner source on its next sync). Every photo reached
  through a folder shortcut is now `via_shortcut` too (only file shortcuts were), so `_keep_own_sources` covers it.
  The Preview lists the folders inside the link that are already sources (warning callout). (2) **The registry is
  audited.** POST and PATCH `/sources` write one `acp_shared.audit_log` row in the same transaction
  (`photo_source.added` / `photo_source.changed`, resource `drive_source`, actor `admin:<id>`, details before / after
  of the changed columns; a PATCH that changes nothing writes none). No `updated_by` column: the audit row is the
  record. (3) The photo sheet template and the folder report (`sku_report.FOLDERS_SQL`) skip gone rows, so the
  prefilled template imports as is. (4) The seed holds only the seven old folders (public repo); the five other
  CON-44 folders are added on the Sources page after deploy (live step).

## Changed

- `services/photos/drive.py`: `walk_tree`, `WalkResult` / `WalkedFile`, `skip_reason`, `parse_drive_link`,
  `DriveClient.get_file`, md5 and shortcut fields on `DriveFile`; the old `walk` is gone.
- `services/photos/sync.py`: `CON_FOLDERS` removed; `sniff`, `register_heif`, `DecodeError`, `OversizeError`;
  `sync_folder` (source, kind, walked, cap, md5 reuse, skip counts); `UPSERT_SQL` $25 / $26 and the move / come-back
  rules; `MD5_STORED_SQL`, `EXISTING_SQL`, `mark_gone`.
- `services/jobs/photo_sync_job.py`: payload `source_id`, `sync_one_source` (source row counts / errors), the schedule
  and `last_scheduled` per source.
- `shared/jobs/registry.py` (`concurrency_cap`, `JobKind.cap()`), `shared/jobs/worker.py` (`caps()` uses it).
- `api/routers/admin_photo_sources.py` (new, same prefix and guards as admin_photos.py, which would pass the 800-line
  limit otherwise): `/sources` (GET, POST, PATCH, preview, sync); `services/photos/sources.py` (new): its SQL, the
  Preview's kind / country suggestions and the one-job-per-source enqueue. `api/routers/admin_photos.py`: `/sync` by
  source, summary per source and `gone`. `api/main.py` includes the new router. `api/core/staff_authz.py` policies
  (the photo block packed to stay under its line baseline); `api/core/readiness.py` requires 541.
- Code health: `sync_folder` split (`_Run`, `_plan`, `_keep_own_sources`, `_unchanged`, `_count_match`; complexity 9,
  its baseline entry removed), `walk_tree` on a `_Walker`.
- `api/migrations/542_aa1413_photo_sync_settings.sql` (new, S313): the three `cis.photos.sync_*` settings, moved out
  of 541 because root `tools/github/migration_only.py` (GRD-18) refuses a settings seed in a migration-only PR (a
  seeded key ships with its reader). Contract, not expand: the Infra expand lint refuses an INSERT into
  `shared.setting_definition` (a table the file does not create) and a DO post-check, so it follows the CIS 458 / 539 /
  540 settings pattern: no readiness raise to 542 (the readers serve the compiled defaults until it is applied).
  `tests/integration/test_aa1413_migration_542.py` (new).
- `services/photos/policy.py` (the three keys, `ScalePolicy`, `scale_policy()`, `max_parallel_sources()`),
  `shared/settings/compiled_defaults.json` regenerated (`scripts/settings/gen_compiled_defaults.py`; 542 in the
  `_generated` line).
- `requirements.txt`: `pillow-heif==1.9.0` (needs Pillow >= 13, the pin).
- Frontend: `app/admin/photos/SourcesPanel.tsx` (+ messages), the Sources tab, the gone status, the daily line per
  source.
- Tests: `tests/unit/test_aa1413_drive_sources.py`, `tests/integration/test_aa1413_photo_sources_pg.py`; the schedule,
  upsert and credit tests follow the new shapes; snapshots (route policy, role matrix, openapi).
- `docs/context/data-places-settings.md` (photos paragraph).
- Second review fixes: `services/photos/drive.py` (`other_sources`, `nested_sources`, shortcut flag carried down a
  folder shortcut), `services/photos/sync.py` (`mark_gone` `skip_paths`, `MARK_GONE_SQL` $4),
  `services/jobs/photo_sync_job.py` (`OTHER_SOURCES_SQL`), `api/routers/admin_photo_sources.py` (audit rows, Preview
  `nested_sources`), `services/acp_shared/audit_log.py` (`PlatformAuditAction.PHOTO_SOURCE_ADDED` / `_CHANGED`),
  `services/photos/sheet.py` (`TEMPLATE_SQL`), `services/photos/sku_report.py`, `SourcesPanel.tsx` (+ messages); unit
  and integration tests for each.
- Review fixes: `services/jobs/photo_sync_job.py` (`_check_readable`, `_gone`, `SCHEDULE_LOCK`),
  `services/photos/sources.py` (the shared lock), `api/routers/admin_photos.py` (assign / FOLDER_ASSIGN_SQL skip gone),
  `services/photos/sheet.py` (PHOTOS_SQL / COVERS_SQL skip gone); unit tests for each.

## Tradeoffs

- Two parallel sources double the download rate from the NAT address (Drive slowed it after about 100 downloads in a
  row in S207); `MIN_DOWNLOAD_INTERVAL` stays per client. Lower the setting to 1 if the night run reports many Drive
  errors.
- A Preview of a very large tree stops at 20 s (counts partial, said on screen); the sync has no such budget.
- A gone photo keeps its S3 objects (a URL handed out earlier keeps working, like a reject) and leaves the views.
- Matching is unchanged here (folder name / SKU, places of the photo's own tour): the 764 flat library photos stay
  `unmatched` until the place matcher (AA-1414); sheets are read by AA-1415.

## Should know

- A shortcut to a folder the reader key cannot open lists as empty (Drive does not refuse it): photos stored
  through such a shortcut become gone after the next complete walk. Only a shortcut; the source itself is checked.

- Live check after deploy: Sources lists the 7 seeded rows; staff add the five other CON-44 folders (Laos, Pakistan,
  the place libraries of Sri Lanka, Thailand and Vietnam) by pasting their links from the board (never in the repo:
  a link-shared folder opens with its id), giving 12; a Laos Preview shows depth 4; Sync now on Pakistan stores 328
  rows with about 136 downloads (the rest reused by md5), Thailand 92 rows.
- A row of an outer source stored under a folder that later became its own source stays with the outer source until
  the inner source's sync sees it (then it moves); a file deleted from that folder before then keeps its row (not
  marked gone by either source). Rare and harmless (the photo was already in the catalogue).
- The first run of each old source writes the md5 of its unchanged rows (no download) and backfilled sources; files
  already deleted in Drive since their sync become gone then.
- `docs/ops/job-kinds.md` (root) lists photo_sync concurrency 1: now 6 at most, the setting in force (default 2).
