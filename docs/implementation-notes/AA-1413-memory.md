# AA-1413 — photo sync memory bounds (follow-up: the worker OOM on the Laos source)

S313 lane l12 (Claude Code). Live S313: the CIS worker (ECS `aa-cis-dev-worker`, 512 CPU / 1024 MiB) was OOM-killed
twice (exit 137) while `photo_sync` walked the Laos Drive source (2,070 photos, files up to 32.6 MB, 3.58 GB in all);
the Sri Lanka, Vietnam and Pakistan sources synced fine. One code PR with its settings seed, CIS 544 (the CIS 458 /
539 / 540 / 542 pattern: the readers serve the compiled defaults, readiness not raised).

## Decisions

- **Root cause: MPO.** Pillow opens a camera JPEG that carries an MPF preview (common on modern cameras and phones) as
  format `MPO` (`MpoImageFile`, a subclass of `JpegImageFile`). `make_sizes` drafted only when `im.format == "JPEG"`,
  so such a file was decoded at full size and then copied: measured on an 8000x6000 file, 622 MB of native peak for
  one file (33 MB for the same pixels saved as plain JPEG). Two sources sync at once (setting 2) on a 1 GB task. The
  draft now applies to every `JpegImageFile` (JPEG and MPO): 33 MB for both.
- **Other formats (PNG, TIFF, HEIC, WebP) cannot be drafted.** The decode is full size; right after it, an image much
  larger than the largest rendition is shrunk once by whole steps (`Image.reduce`, to >= 2x the 1600 w rendition, the
  same first step Pillow's thumbnail takes), and every intermediate image is closed as soon as the next exists. 8000x6000
  RGB PNG: 624 MB -> 230 MB; 6000x4000 RGBA PNG: 311 MB -> 184 MB.
- **Same renditions.** Each rendition has the size `thumbnail((width, 4 * width))` gave before (`_fit` is Pillow's own
  rule, tested against Pillow) and is resized with the same filter (bicubic, reducing gap 2). Without the shrink step
  the bytes are identical (parity test against the previous algorithm on rotations, grey, palette, alpha, small and
  tall images); with it the pixels differ only by the order of the box reduction.
- **Streaming download.** `DriveClient.download_to(file_id, dest, thumbnail_link=, max_bytes=)` streams the body into a
  temporary file (`tempfile.TemporaryFile`, on `/tmp`; the worker's `/tmp` is a Fargate bind volume on task disk, not
  memory, AA-CIS-Infra `modules/ecs` readonly-root mounts). Before, `r.content` held the whole file, joined from its
  chunks. A retry (rate limit, server error, a connection dropped mid-body) rewrites the file from its start.
  `download()` stays (bytes in memory) for small callers and the existing tests.
- **The store step reads the file**, never a full bytes copy: `sniff` and `make_sizes` open the file, the credit is read
  from its first `HEADER_BYTES` (1 MiB; the metadata segments sit before the pixels, the backfill reads the same), the
  sha256 is computed in 1 MiB chunks, and the original goes to S3 as the file object (`ContentLength` given; botocore
  reads it in chunks). The whole store step runs in one worker thread, then `malloc_trim(0)` hands freed heap back to
  the OS (glibc keeps freed pages per thread arena; a no-op where glibc is absent).
- **Decode budget, not a file-byte budget.** The memory that matters is the decoded image, not the file (it is on disk
  now): a 10 MB HEIC of 48 MP decodes to ~190 MB, a 33 MB camera JPEG to ~12 MB after the draft. Each file's cost is
  read from its header (`decode_cost`: decoded pixels after the draft x 8 bytes, Pillow's 4-byte pixel plus one more
  copy). The decodes of every `photo_sync` job of the worker process share one budget (`DecodeBudget`, one per event
  loop): a file starts when its cost fits next to the running ones, or when nothing runs (a file whose cost is at least
  the budget runs alone); first come first served, so a waiting large file is never overtaken. The download itself is
  outside the budget (it holds only a chunk in memory).
- **Settings (CIS 544)**, platform scope, single approval, EN + VI guides:
  `cis.photos.sync_max_file_mb` int 1-500 MiB, default 40 (the code literal `MAX_BYTES` the sync used before);
  `cis.photos.sync_decode_budget_mb` int 32-2048 MiB, default 256 (about ten camera JPEGs side by side; a 48 MP PNG
  alone). Read once per source run (`policy.memory_policy()`), reported in each run's counts (`max_file_mb`,
  `decode_budget_mb`).
- **`too_large` replaces `oversize`.** A file over the ceiling (Drive's declared size before the download, else the
  bytes streamed) is not downloaded (or the stream stops), gets no row, is not an error (the nightly `all_ok` stays
  green) and is counted in `too_large` and `skipped.too_large`, shown on the Sources page with the old "too large"
  label (the panel maps both keys, counts written before keep `oversize`). It is looked at again each run, so raising
  the setting brings it in. Before, an oversize file was an error row.

## Changed

- `services/photos/render.py` (new, split out of `sync.py` for the 800-line file limit; `sync` re-exports `SIZES`,
  `sniff`, `make_sizes`, `register_heif`, `DecodeError`): `make_sizes` (draft for JPEG + MPO, shrink step, explicit
  close, accepts bytes / path / file), `sniff` (bytes / path / file), `decode_cost`, `DecodeBudget` +
  `decode_budget()`, `trim_heap`.
- `services/photos/sync.py`: `_store` (thread: sniff, renditions, credit, sha256, S3 puts from the file), `_download`
  (temp file + budget), `_Run` (`too_large`), `sync_folder(memory=)`; `OversizeError` removed; `MAX_BYTES` kept only
  for the 960 w backfill.
- `services/photos/drive.py`: `download_to`, `_stream_to`, `_write_body`, `FileTooLarge`; `download()` built on
  `download_to`; `SKIP_REASONS` names `too_large`.
- `services/photos/policy.py`: `MAX_FILE_MB_KEY`, `DECODE_BUDGET_MB_KEY`, `MEMORY_KEYS`, `MemoryPolicy`,
  `memory_policy()`.
- `services/jobs/photo_sync_job.py`: `too_large` in the job totals.
- `api/migrations/544_aa1413_photo_sync_memory_settings.sql` + `shared/settings/compiled_defaults.json` (regenerated);
  `api/core/readiness.py` comment (544 not required).
- `frontend/app/admin/photos/SourcesPanel.tsx`: `too_large` label.
- Tests: `tests/unit/test_aa1413_photo_sync_memory.py` (new), `tests/integration/test_aa1413_migration_544.py` (new),
  the Drive fakes of `test_aa708_photo_sync.py`, `test_aa1413_drive_sources.py`, `test_aa1181_photo_credit.py`,
  `test_aa1367_photo_sku_and_sheet.py` implement `download_to`.
- `docs/context/data-places-settings.md`: the photo sync's memory bounds.

## Tradeoffs

- A non-JPEG decode is still full size (Pillow has no reduced decode for PNG / TIFF / HEIC); the budget makes a large
  one run alone instead of next to others. An image over ~179 MP is refused at open by Pillow's own
  decompression-bomb guard (an error row, as before). A pixel ceiling as a setting was not added (no live case; the budget covers the OOM).
- The cost estimate is conservative (x8 per pixel; measured peaks are below it), so large non-JPEG files serialise a
  little more than strictly needed. A night of camera JPEGs is not slowed.
- The credit is read from the first 1 MiB only (as the backfill always did); a PNG whose XMP chunk sits after its pixel
  data loses its credit (none seen in the libraries).
- The budget is per worker process; two worker tasks each have their own (each task has its own memory, so this is the
  right scope).
- Disk: one temporary file per file being synced (at most the parallel sources x 40 MiB by default) on the task's 20 GiB
  ephemeral storage.

## Should know

- tracemalloc does not see Pillow's pixel memory (allocated in C outside Python's allocator): the decode bound is
  measured with `ru_maxrss` of a child process (`test_an_8000x6000_photo_is_cut_under_a_measured_memory_bound`, bound
  120 MB, measured ~35 MB); tracemalloc measures the streaming download (peak < 8 MiB for a 32 MiB body).
- Local check of the numbers above: a scratch script on Pillow 12.2 (the main checkout venv; CI pins Pillow
  13.0.0). The parity tests compare against the previous algorithm in the same Pillow, so they hold on either.
- If the worker still dies on a source, lower `cis.photos.sync_decode_budget_mb` or `cis.photos.sync_max_parallel_sources`
  (Platform › Settings) before touching the task size; the job's counts report `max_file_mb` / `decode_budget_mb` in force.
- Renumber: if CIS main max + 1 is not 544 at merge, `git grep '544_'` and `"'544'"` (the migration, compiled defaults
  `_generated`, readiness comment, this note, the 544 integration test).
