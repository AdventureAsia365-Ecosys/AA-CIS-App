# AA-1425 slice C, lane g3-cis — lessons that became guards in this repo

The S313 triage of the root lessons log (`skill/aa-lessons/lessons.md`) marked 25 lessons a machine can catch in
AA-CIS-App. This change implements them. Line numbers are those of the lessons log on 15/12/2026.

## Decisions

- **photo_sync is deploy-blocking** (line 132). A deploy released two running syncs. The gate now waits for a running
  sync or one due within 15 minutes; the nightly run is at 21:00 UTC, so a manual "Sync now" is the case that can hold
  a deploy. Every other long kind (`expected_seconds` >= 900) is listed in the test with a reason; the entries marked
  "S313 baseline" are not reviewed one by one yet.
- **A new lint rule is fixed in the repo, not skipped.** WL8 to WL11 of `workflow_lint.py` found 12 places. Three were
  real bugs: the rollback steps of Deploy Dev and Deploy Admin Dev ended before they printed the log and the outcome
  when the rollback was refused (exit 3) or failed, because the step shell is `bash -e`.
- **Rule numbers start at WL8**: WL7 (`gh api` content) is taken by the AA-CIS-Infra copy in the same wave.
- **The Playwright wait lint is a Python test, not a node test**: the node guards run only when `frontend/` changes,
  and the waits live in `tests/e2e/`.
- **Trash of a never-published tour** (line 378): no change. The service leaves such a key out since S291
  (`Outcome.add_recompute(served_only=True)`) and `tests/integration/test_aa1148_s291_upload_list_and_trash.py` pins
  it, both ways. A second condition in `effects.py` would be dead code.
- **The pins check reads every `==` pin** (line 98) and blocks, like the fastapi / pydantic check before it. A local
  venv with old packages must be updated once, or the run says `AA_PREPUSH_SKIP_PINS=1`.

## Changed

| Lesson line | Guard |
|---|---|
| 98 | `scripts/pre-push.sh` `check_pins` (every pin, missing packages) |
| 99 | `tests/unit/test_asyncpg_pool_loop_lint.py` |
| 125, 325 | `ci_shards.py failures` + a step in the unit and integration shards of `ci.yml` |
| 132 | `photo_sync` `deploy_blocking=True`; `tests/unit/test_aa1425_long_jobs_deploy_blocking.py` |
| 150, 202 | `migration_preflight.py`: "bump INFRA_TOOLS_SHA", "main moved since this merge ref" |
| 162 | the LLM connection test route drops the catalog and deployment caches first |
| 172 | `tests/integration/conftest.py` exits without `CIS_TEST_DB_PORT` outside CI |
| 178 | `.github/scripts/ecs_env_guard.py` + a step in `deploy-dev.yml`, input `override_dropped_env` |
| 180 | `registry.enqueue` loads the job kinds once on a miss |
| 182, 296, 317, 438 | `workflow_lint.py` WL9, WL10, WL11, WL8 |
| 211 | `tests/unit/test_aa1425_integration_clock_lint.py` (nine grandfathered modules) |
| 229 | the throwaway Postgres of `pre-push.sh --integration` runs in UTC and is refused otherwise |
| 361 | `panel.missing_rows`: a panel batch without every lens per claim is refused; `importer.build_payload` keeps every export line of a panel file, so a claim no lens judged is refused too |
| 374 | `tests/unit/test_aa737_worker_sizing.py` |
| 375 | `_SingleConnAsPool` (moved to `services/export/single_conn.py`) refuses use by a second task |
| 378 | already guarded (see Decisions) |
| 436 | `tests/unit/test_grd12_route_stage_call_sites.py` |
| 458 | `tests/unit/test_aa1425_playwright_wait_lint.py` |
| 466 | `frontend/lib/kitButtonTestIds.test.mjs`, every core component |
| 470 | `frontend/lib/noUuidInputs.test.mjs` |

## Tradeoffs

- `ecs_env_guard.py` compares names only. A variable removed from Terraform on purpose needs one Deploy Dev run by hand
  with the override reason.
- GRD-12 accepts a `*_STAGE` constant that any code reads as a call site, so a constant read only by a report passes.
- WL8 does not read heredoc scripts written by a step.

## Should know

- `workflow_lint.py`, `migration_preflight.py` and their tests are the same file in several repos: the copies in the root,
  AA-Booking, AA-Partner, AA-TripPlanner-Web and AA-CIS-Infra still have to follow. Booking and Partner have the same
  WL8 hit in "Classify" and in their rollback steps.
- `frontend/lib/noUuidInputs.test.mjs` keeps one open input: Places > Cards asks for a tour UUID; it needs a tour picker.
- A claim label import with panel rows must carry all three lenses of every exported claim, through `cli import`,
  `cli payload` and the API; a tech-lead-only import is unchanged. The API can only check the export lines it receives:
  `cli payload` sends the whole export of a panel file, a payload built another way must do the same.
