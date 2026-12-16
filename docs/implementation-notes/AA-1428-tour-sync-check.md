# AA-1428 — the tour sync check (S314)

`AA-1428-tour-sync.md` closes the gaps that let derived data lag behind a changed tour. This change adds the check that
proves it, and the close of a rerun wave that needs it. How it works for a reader: `docs/context/tour-sync.md`.

## Decisions

- **A check must be provable to fail anything.** `must_be_zero` is only for a statement that agrees with the code that
  writes the rows: an integration test runs the pipeline's own functions over two invented tours and every such check is
  zero, then plants one fault per check and each is found. Everything else of the S314 research is `information` or left
  out (lists for people, baselines, what another app owns).
- **Left out on purpose:** the quote-by-quote comparison (the text hash proves the same), a succeeded atomize job per
  version (succeeded jobs are deleted after 30 days; the day fingerprints are the lasting proof), the order of the last
  recompute (the scores and routes themselves are compared), KPI and saved-trip counts, two live tours of one source (a
  unique index refuses it).
- **"The source is newer than the page"** ignores a change of only the supplier, SKU, links, price or group size
  (753 of 754 hits on Dev), and is information: a person decides whether the page is wrong.
- **15/12/2026 is a fixed line, not a moving window.** Texts written since then must be clean for good; older ones show
  their remainder as `older`.
- **`not_ready` is not a pass.** A check that needs an idle pipeline is skipped while jobs run, and its finding is taken
  back when work started during the run. A timeout is an error, never a zero.
- **The close of a wave takes the newest run, not the newest passing one.** A failing run after a passing one blocks.
- **The close looks at every tour job, not only the wave's.** The first version compared the run with the wave's own
  `s1_rewrite`, `a3_atomize`, `revalidate` and `llm_batch` jobs, so a batch result being read in, or a recompute queued
  after the pass, did not count. Now no tour job may be at work and the run must be newer than the last one that ended.
- **Parked and paused jobs do not count as work.** A place job that waits for tomorrow's credits, or a bulk job a paused
  wave holds, can sit for days and would keep every wave open. It changes nothing while it waits, so a check can trust
  what it sees: when it differs, it differs. The 409 lists these jobs with their state and ids.
- **A run starts at least once a day, also while the pipeline works**, and Today says when nothing has been proved for two
  days. Before, a long batch or a paused wave would have stopped the nightly run without a trace.
- **A live tour whose places were never built is wrong, a partly done build is a list.** Both were information, so a tour
  without stops, route or map could pass.
- **Every must-be-zero check has a repair that exists.** Two small scripts (`reopen_agency_reviews.py`,
  `clear_old_brand_scores.py`) read the rows with the SQL of their check, list first and need the pin. Dismiss in the
  Review Queue now stores who pressed it, so a person's answer is no longer counted as "nobody answered".
- **The shortest reason is a setting** (20, like the status page and the assistant); CIS 552 keeps 10 to 1000 as the
  storage bound.
- **Today's row is a summary field, not a tile.** A tile would add a key to the cross-app registry that three repos keep
  byte copies of; the checks are the platform's, not work another app should count.
- **The readers list is a decision record.** 128 modules read tour data; each names its check or its reason.

## Changed

- `services/tour_sync/` (new), `services/jobs/tour_sync_check_job.py`, `api/routers/admin_tour_sync.py`,
  `api/schemas/tour_sync.py`, `api/routers/admin_waves.py` (close), `admin_my_work.py` (`tour_sync`), the ops sampler.
- `scripts/aa1428/` (two repair scripts, `pins.py`), `api/routers/admin_pipeline/review.py` (dismiss stores who).
- `api/migrations/553_aa1428_tour_sync_settings.sql` (seven settings, with their readers), readiness 552 (its tables come
  in the migration-only PR before this one).

## Tradeoffs

- The checks read the whole catalogue each time: about a second for all of them on a made-up catalogue of the size of Dev
  (950 tours, 57,000 atoms, 108,000 score rows, 14,000 places; local Postgres 16). They run in the monitoring lane, so
  they never take a slot of the tour pipeline.

## Should know

- **Before the first wave closes:** run `scripts/aa1428/double_segment_atoms.py` (224 atoms on Dev) and the source mark
  re-check of the 31 repaired tours, or `atom_in_two_segments` and `source_mark_on_repaired_text` fail every run.
- Dismissals from before this change did not store who made them. The DRY RUN of `reopen_agency_reviews.py` lists them
  with the rows a publish closed; name a person's own in `KEEP_CLOSED`.
- Where `PLACE_PIPELINE_AUTO` is off, places are not built by themselves and `tour_without_places` fails for every tour
  published since 15/12/2026 until the backfill ran. It is on in Dev.
- Whoever closes waves by script (root skill aa-wave-rerun) now gets a 409 without a passing run.
