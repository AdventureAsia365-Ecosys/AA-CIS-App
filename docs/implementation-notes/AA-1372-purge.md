# AA-1372 — purge an agency's TripPlanner cache on an approval change (S304 lane l7-tp-approval-cache)

Finding of the S304 live check: switching an agency's approval back on (or rejecting a version) was right in CIS at once,
but a TripPlanner agency tour page that had been opened while the AI text was live kept serving it 78+ minutes, while
the setting guide and the studio say "within 30 minutes". `AA-1372-code.md` "Public site delay" had left the purge out
(it assumed a new outbox event type, a CHECK change and a migration). TripPlanner half:
AA-TripPlanner-Web `docs/implementation-notes/AA-1372.md` (root cause: Next keeps a stale cached 200 when its
background refresh answers 404, so the 30-minute TTL was no bound for a tour that leaves the view).

## Decisions

- **Reuse the job kind and the route, no outbox, no migration.** The change is pushed through the existing
  `tripplanner_purge` kind with a second payload shape, `{"tenant_text": {"tenant_id", "reason"}, "trigger"}`; the job
  sends a `catalog.tour.lifecycle.v1` **minor 1.1** notice `{"contract", "tenant_text": [{tenant_id, reason}]}` to the
  same signed route. A version decision and a setting change are already recorded (the version row + tenant audit row;
  `shared.setting_value` + platform audit row), so there is nothing an outbox would add. No job kind, registry,
  capacity line or `shared.job` CHECK changes.
- **Best effort, bounded fallback.** `enqueue_tenant_text` never raises (the change is committed); no sweep. A lost
  enqueue or a delivery that fails all 4 attempts leaves TripPlanner's own bound (it never serves an agency tour answer
  older than 30 minutes, the TripPlanner half of this lane), which is what the setting guide and the studio toast
  already promise. So the guide text is not changed: 30 minutes stays the worst case, the usual case is seconds.
- **Where it is enqueued.**
  - `PATCH /v1/tours/versions/{id}` (`api/routers/_agency_approval.purge_site`, after the audit row, on MAIN):
    `approved` → `version_approved`, `rejected` → `version_rejected`, `edited` → `version_edited` (an agency edit is
    served at once, so it changes the page too). A refused decision (409 / 404 / 422) enqueues nothing.
  - Settings registry (`api/services/settings_registry._after_approved`, after `READER.invalidate()` in `propose`
    with apply and in `decide`): an approved row of `cis.content.t2_requires_agency_approval` → `approval_setting`
    with the row's tenant (None = the platform value; TripPlanner then drops its whole catalog tag).
- **Keys.** `tripplanner_purge:tenant_text:<reason>:<ref>`: a setting change uses the value row id (unique per change,
  a replayed call creates nothing); a version decision uses `<version id>:<random hex>`, because the same version can be
  approved, rejected and approved again and each one must purge.
- **Tenant id normalised** to a lower-case uuid in the handler (TripPlanner accepts lower-case only); a malformed
  payload is NonRetryable.

## Changed

- `services/jobs/tripplanner_purge_job.py`: `TENANT_TEXT_REASONS`, `encode_tenant_text_body`, `tenant_text_change`,
  `deliver_tenant_text` (shared `_send` with `deliver`), `_run_tenant_text`, `enqueue_tenant_text`; module docstring.
- `api/routers/_agency_approval.py`: `purge_site`; `api/routers/v1_tours.py`: `update_version` calls it.
- `api/services/settings_registry.py`: `_TRIPPLANNER_PURGE_KEYS`, `_after_approved`.
- Docs: `docs/context/contracts.md` (agency approval paragraph), `docs/context/domain-language.md` (TripPlanner
  purge paragraph), `AA-1372-code.md` "Public site delay" points here.
- Tests: `tests/unit/test_aa1372_tripplanner_tenant_purge.py`; `tests/integration/test_aa987_tripplanner_purge.py`
  (`test_a_tenant_text_change_is_one_job_and_the_handler_sends_it`, as cis_app on real `shared.job`).

## Tradeoffs

- One job per decision, not a debounce: an agency approving 20 tours in a row makes 20 small jobs (concurrency 1, each
  one HTTP call of ~100 ms). Cheaper than a debounce mechanism; revisit if bulk approval arrives.
- A future-dated setting change (`effective_from` later) is purged when it is approved, not when it takes effect; the
  TripPlanner 30-minute bound covers the effective time.

## Should know

- **Deploy order: TripPlanner first.** A TripPlanner route that still speaks 1.0 answers 400 (`invalid_events`) to a
  tenant_text notice, which this job treats as final (a failed job, no retry). Merge and deploy the TripPlanner PR,
  then this one.
- No new threshold or setting: the 30-minute bound is TripPlanner's existing catalog TTL.
