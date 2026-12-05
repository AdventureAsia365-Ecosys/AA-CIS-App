# AA-1212 — experiments follow the pipeline design: GPT-6 Luna on acc1 first (lane l20, S305)

Tech lead decision S305 (05/12/2026), reversing the S303 pin: experiment, calibration and judge runs use the model key
`gpt-6-luna` (Bedrock acc1 first, acc3 behind it, the OpenAI API twin `gpt-6-luna-openai` on `openai-direct` only as the
fallback the route order gives). The existing hard caps per connection, app and model stay the cost control; no new
alert. Only the DEFAULTS of future runs change.

## Decisions

- One source of truth in `services/ground_truth/r1.py`: `EXPERIMENT_CANDIDATE = ("gpt-6-luna", "acc1")` and
  `RECORDED_CANDIDATE` (the twin the stored S272-S303 records ran on). `DEFAULT_CANDIDATES`,
  `instrument_eval.DEFAULT_CANDIDATE` / `R1_INSTRUMENT`, `fresh_pool.FIRE_CANDIDATE` / `FIRE_INSTRUMENT`, the
  `r1_fire` instrument and `claim_shadow.DEFAULT_INSTRUMENT` are derived from it, so no other file writes the model
  label.
- The claim instruments stay PINNED to one connection (`gpt-6-luna@acc1`): root ADR 0020 D7 ("instrument = base model
  with calibrated connections", "a reply from another model or connection is not a vote") is unchanged. The gateway
  still walks the model's other deployments after acc1 (`r1.gateway_call` puts the pinned connection first), but a
  reply from acc3 is logged, billed and not a vote. A `model_tier` request never reaches the twin (it is another
  catalog model), so a pinned experiment does not silently fall to the OpenAI API.
- Recorded runs keep what they recorded:
  - votes files / fire reports: `instrument_eval.read_votes_of` and `fresh_pool.read_fire_votes_of` read the named
    instrument only; without `--instrument` they try the new default, then `RECORDED_R1_INSTRUMENTS` (the twin's
    extraction id), and return which one they read. `instrument_eval pool` prints it (`votes_instrument`) and
    `fresh_pool sample` stores it in the sample manifest (`instrument`), where it used to store the flag value.
  - `two_step run --candidate` defaults to the step set's REGISTERED candidate (`two_step.run_candidate`; v5-v7 name
    the twin, and the live gate refuses a candidate that differs from the registration), else `gpt-6-luna@acc1`.
    A new step set registers acc1.
  - W5 pinned chain (`writer_proof/instrument.py`): the fire step now runs on the registration's candidate
    (`fire_instrument(p)`), not on `fresh_pool.FIRE_CANDIDATE`; before, both were the twin, so this was implicit.
    `power.prereg_power` and `fire_share` pass the pinned instrument.
- Preregistration JSON files (`services/ground_truth/preregistration/*`, `services/writer_proof/prereg/*`) and stored
  records are not edited.
- `scripts/aa1000_adjudicate_calibrate.py` already defaulted to `gpt-6-luna` (model key, route walk): unchanged; the twin
  stays a `--model` choice with its price. R2 (`writing_memory/eval_judge.py`) defaults to the `writing_memory_eval`
  route: unchanged. Root `tools/` names no experiment default.

## Changed

- Code: `services/ground_truth/{r1,instrument_eval,fresh_pool,r1_fire,two_step}.py`, `services/quality/claim_shadow.py`,
  `services/writer_proof/{instrument,power,fire_share}.py`.
- Tests: fakes that answered as the twin now answer as the default (`r1.EXPERIMENT_CANDIDATE`), the integration
  copy too (`tests/integration/test_aa1050_claim_shadow_store.py` builds its reply from `cs.DEFAULT_INSTRUMENT`;
  review fix: a twin reply fails the identity check, every vote is dropped and the verdict reads `unverified`. The
  PR run skips the integration suite when no integration file changed, the merge queue runs it); the default-id
  assertions read acc1; `tests/unit/test_aa1212_experiments_acc1_first.py` covers the defaults, the explicit twin,
  the recorded-votes fallback, the sample manifest's recorded instrument, the registered two-step candidate and the
  W5 fire on its registered candidate.
- Docs: `docs/llm/eval-runbook.md` (new section "Which model an experiment runs on"; the judge pin needs the tech
  lead's yes for the twin), `docs/llm/prompt-register.md` ("Model of an eval").

## Tradeoffs

- Pinned acc1 vs an unpinned model key for the claim instruments: the decision text says "gpt-6-luna, acc1 first,
  the OpenAI API only as fallback". An unpinned instrument would mix connections inside one measurement, which D7
  forbids for calibration records. Kept the pin on acc1; the twin can still be named per run.
- `claim_shadow` default moves too (it is a shadow judge, off by default; the AA-1050 labelling spend that burned the
  OpenAI budget ran on this instrument). Its cache key includes the instrument, so cached twin verdicts are not reused
  for acc1 runs (a re-run pays once).
- `r1_fire --resume` of an old checkpoint and `--measured` with an old twin report are refused under the new default
  (a different instrument identity). r1_fire gets no candidate flag: a new fire runs on acc1, and the old fires are
  finished.

## Should know

- No migration, no setting, no route change. Thresholds untouched.
- Change-control lock (`services/quality/change_control.lock.json`): `tests/unit/test_aa1052_change_control.py` passes
  on this tree, so no acceptance is needed.
- Read-only check after the next adhoc run: `SELECT stage, model, connection_key, account, count(*) FROM
  shared.llm_call_log WHERE stage LIKE 'adhoc_%' AND created_at > now() - interval '1 day' GROUP BY 1, 2, 3, 4;`
  expect `gpt-6-luna` rows with `account = 'acc1'` (a Bedrock reply stores its connection key as the account and
  leaves `connection_key` empty), none with `openai-direct` unless the twin was named.

## CI follow-up (orchestrator)
- The AA-998 guard `tests/unit/test_aa998_no_acc1_runtime.py` refused the bare key `acc1` in the instrument code. It
  now allows only the bare connection key in `services/ground_truth/`, `services/writer_proof/` and
  `services/quality/claim_shadow.py` (S278 made `acc1` the live Bedrock connection key); the account ID, role, env var
  and profile patterns still fail everywhere, and every other runtime file still may not name the key.
