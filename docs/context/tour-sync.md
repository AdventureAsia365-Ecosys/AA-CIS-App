# Tour data lineage and the tour sync check

> Detail page of [CONTEXT.md](../../CONTEXT.md): what is made from a tour's text, how a change reaches it and how the
> system proves that it did (AA-1428, S314). Code: `services/tour_sync/`.

The rule (tech lead, 16/12/2026): a change of a tour spreads to many apps and agencies, so nothing may hang on a tour
unless a change reaches it by itself and the system can prove it did.

## What follows a tour's text

A change of a tour always ends in one place: a version is published (`services/export/handler.process_export`). From
there each step queues the next one.

| Made from the text | Made by | Follows because |
|---|---|---|
| The page every app serves (`published_tours`) | the publish itself | same transaction |
| Atoms, per day (`acp_contract.tour_atoms`, `atomize_day_fingerprint`) | job `a3_atomize` | queued by the publish; writes only for the version the tour serves |
| Segments, one per atom (`atom_segment_member`) | the segment stage of the same job | same job; a failed step repeats the job |
| Scores and routes (`atom_ranking`, `route`) | job `recompute` | queued by the atomize, one job for a burst |
| Places, days and stops (`geo.*`) | jobs `place_extract`, `place_geocode`, `tour_graph_build` | queued by the atomize and by a curated atom |
| Photo places and place covers (`place_photo`, `destinations.cover_image_url`) | job `photo_match`, part `recheck` | queued by the new graph and by a photo sync |
| Stored browse places of each tour (`gold_aa_internal.tour_place_read`, TripPlanner country pages) | job `tour_place_read_refresh` | queued by the publish and the new graph; one shared job rewrites only the tours whose rows differ from `catalog.v_tour_place` (AA-1461) |
| Public trip pages (TripPlanner cache) | job `tripplanner_purge`, `catalog_text` | queued by the publish, the new graph and moved photos |
| Marks "source changed" on agency copies and articles | job `source_fanout` | queued by the publish; a sentence repair takes the tour's own mark along |
| Agency copies whose facts changed (`tenant_tour_versions`, a new `re_rewrite` version) | job `t2_rewrite` with `trigger: fact_change` (AA-1442, `services/quality/t2_follow.py`) | queued by the `source_fanout` job of a Master publish, within the monthly cap `cis.content.t2_rerun_monthly_cap_usd` |

An agency's own words are never rewritten for it. After a Master publish each agency copy written before it is decided
once (AA-1442), for every agency in service (trial, active, past_due; `tenant_account.reader.IN_SERVICE`): a copy
that is the agency's hand edit, approved or still awaiting the agency's approval, is kept and the agency told
(`locked`, the wave report's `agency_copies` layer lists it); a copy whose stored FactSheet equals the tour's facts now
is left (a wording-only change costs nothing); past the month's cap a copy stays marked and the agency is told; the others get a new version written by
the normal T2 path, which the agency's approval rule then treats like any rewrite. The agency's rewrite quota is not
charged. One admin bell and e-mail per month at `cis.content.t2_rerun_alert_pct` of the cap and at the cap.
A copy belongs to the tour, not to one version of it (AA-1493): after a Replace the marks, the follow and the checks
find the copies by the catalogue key, so a copy written from the replaced version is marked, and its rewrite is a version
of the tour now on sale. Only the live version speaks for its key.
The check `agency_copy_not_followed` (must be zero) proves no copy of a followed tour was left out;
`agency_copy_refresh_failed` (information) lists a follow rewrite that did not finish. Repair:
`scripts/aa1442/follow_copies.py` (lists first, then the pin).

## The check

`services/tour_sync/registry.py` lists every check: one read-only statement, one plain sentence (English and
Vietnamese), what must be true and the supported repair.

- **must be zero**: the stored row contradicts the tour's text by the rule of the code that wrote it. A count above zero
  fails the run.
- **information**: a list for a person, or a count that is above zero by design. It never fails anything.
- Some checks show `older`: the same difference on tours whose text was written before 15/12/2026, when the whole
  catalogue was first proved by hand. It is shown and does not fail.

The job kind `tour_sync_check` runs them one by one, each with its own time limit, and stores the run
(`shared.tour_sync_run`). It repairs nothing.

| A run ends | When |
|---|---|
| `passed` | every must-be-zero check ran and is zero, and the pipeline was idle from start to end |
| `failed` | at least one is not zero |
| `not_ready` | nothing failed, but the pipeline was working or a check could not run: it proves nothing |

**Working** means a tour job is queued or running. Two kinds of job do not count, because they change nothing while they
wait: a place job that put itself off until the free daily credits return (`place_geocode`, `place_relocate`), and a
queued bulk job while an open wave is paused.

What a new tour may still lack is listed as information (AA-1488): `tour_not_on_planner_map` (fewer than half of its days
have a place TripPlanner can pin, the planner's own rule), `tour_without_own_photo` and `tour_without_route`.
`routes_of_todays_moments` also compares the hub of a journey: its name is that of the hub, and all journeys of a tour sit
in one hub. There is no check for facts without a vector: a vector is made only for the facts of a moment that has
travellers' questions to match (`atom_ranking.precompute_question_landings`), so most facts rightly have none.

It runs by itself after the pipeline has been quiet for a while (after a change) and once a night, and on demand:
`POST /admin/tour-sync/run`. When the pipeline never gets quiet, a run still starts once no run has started for
`tour_sync_max_gap_hours` (24): it ends `not_ready` at best, but it is stored and the checks that need no quiet pipeline
run. `GET /admin/tour-sync` answers the newest run with the tours by name. The numbers are settings under `cis.ops.`:
`tour_sync_check_timeout_s`, `tour_sync_quiet_minutes`, `tour_sync_nightly_hour_utc`, `tour_sync_keep_days`,
`tour_sync_max_gap_hours`, `tour_sync_unproven_alert_hours` and `tour_sync_close_reason_min_chars`.

The tech lead sees a row on Today when the newest run that proved something failed, and when no run has proved anything
for `tour_sync_unproven_alert_hours` (48). Where staff read the result is in [staff roles](staff-roles.md), Data coverage.

Every must-be-zero check has a repair somebody can run: an admin route, a job that retries, or a script in
`scripts/aa1428/` (it lists first, then needs the pin of that list).

## A wave cannot close while data lags

`POST /admin/waves/{id}/close` needs three things: no tour job at work, the newest run passed, and that run started after
the last tour job ended. Any tour job counts, not only the wave's own: a batch that comes back or a recompute somebody
retries moves what the run looked at. The wave's own jobs count also while the wave is paused.

Otherwise it answers 409 `tour_sync_not_clean` with the reason (`jobs_running`, `no_run_after_the_wave`,
`checks_failed`, `not_ready`), the failing checks and `jobs`: each unfinished kind with its number, the ids of the oldest
five and its state (`open`, `parked`, `paused`). An administrator may close with a written reason (`{"reason": "..."}`,
at least `tour_sync_close_reason_min_chars` characters, 20 by default; 422 `reason_too_short` names the number). The
reason and what differed stay with the wave (`shared.rerun_wave_close`, field `close` of the wave).

## Adding something that reads tours

A CI test finds every module whose SQL reads a tour table and fails when `services/tour_sync/readers.py` does not list
it. Two answers are possible:

1. It stores something made from a tour. Name the check that finds it lagging. No such check: add one to
   `services/tour_sync/checks/`, with a planted fault in `tests/integration/test_aa1428_tour_sync_checks_db.py` (that
   test also proves that every must-be-zero check is zero after the pipeline's own functions ran).
2. It stores nothing made from a tour, or what it stores must stay as it was. Write that reason.

A new table made from a tour also goes into `readers.TABLES` and into the table above.
