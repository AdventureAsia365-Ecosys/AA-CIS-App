# AA-1212 — the weekly golden eval judges on GPT-6 Luna on acc1 (lane l2, S313)

Tech lead S313 (15/12/2026) asked why the weekly golden eval still called the OpenAI API: the job `golden_weekly_eval`
(AA-1281) judged with the W5 pinned chain `aa1048-two-step-v7`, whose AA-1048 registration names the OpenAI API twin
(`gpt-6-luna-openai@openai-direct`), so the live log showed 517 `openai-direct` judge calls on 14/12 for that job. The
standing policy (S305, 05/12/2026, `services/ground_truth/r1.py` `EXPERIMENT_CANDIDATE`): experiment and judge runs
follow the pipeline route, GPT-6 Luna on Bedrock acc1 first, the twin only as fallback. The first AA-1212 lane (S305,
`AA-1212-experiments-acc1.md`) moved the defaults of new runs but kept every registered chain on what it recorded, and
the weekly eval reused that registered chain.

## Decisions

- **A route sibling, not a new registration.** `services/writer_proof/instrument.py` gains
  `SIBLINGS = {"aa1048-two-step-v7-acc1": ("aa1048-two-step-v7", "gpt-6-luna@acc1")}`: a pinned id that runs another
  id's registration (the same file and sha256 that `two_step_sets` pins, the same step prompts v7c / v7j, the same
  fire prompt v1, 3 votes) on another candidate. `PINNED`, `ADVISORY` (the same v7 note) and `FIRE_SHARE` (the same
  measured shares: same prompt, same model) list it. `pinned()` reads the registration's file, checks its id against
  the registration id, and runs the steps and the fire on the sibling's candidate; `_problems` checks the fire against
  the candidate the instrument runs on.
  A new AA-1048 registration file or a new two_step step set was the other option: it would add a gated-run
  registration to the two_step CLI that nobody ran (the stop rule, `--steps` choices), and copy a record whose only
  difference is the connection. The sibling keeps the registration a record and the weekly judge a code change.
- **Pinned to acc1 on the routed model key.** The candidate is `gpt-6-luna@acc1`: the model key the Model Gateway
  routes (acc1 first via `r1.gateway_call`'s priority override, then the model's other deployments), not the
  `gpt-6-luna-openai` twin. The identity check is unchanged (root ADR 0020 D7, the S305 decision): a reply from
  another connection (acc3) is logged and billed, then refused (`JudgeIdentityMismatch`, the item is an error row,
  never a vote). A `model_tier` request on `gpt-6-luna` never reaches the twin (another catalog model), so the weekly
  eval can no longer fall to the OpenAI API.
- **The candidate is a literal**, not `r1.EXPERIMENT_CANDIDATE`: a pinned instrument is a record; if the default moves,
  the sibling must not move with it silently (a test asserts both are equal today).
- **`weekly_plan.json` judge** = `{"instrument": "aa1048-two-step-v7-acc1", "model_key": "gpt-6-luna",
  "connection": "acc1"}`. `weekly.load_plan` validates it through `judge_problems` as before.
- **Records untouched**: `aa1048-two-step-v7` (still pinned, still the twin), its registration file, every W5
  pre-registration (`services/writer_proof/prereg/*`, `prereg.lock`) and every stored proof / result row.
- **`fire_instrument()` without an argument** refuses now that two ids are pinned ("name the pinned instrument"); its
  production callers (`power`, `fire_share`) always passed the instrument, only three tests used the no-argument
  form and now pass `wi.pinned(IID)`.

## Changed

- `services/writer_proof/instrument.py`: `SIBLINGS`, the sibling in `PINNED` / `ADVISORY` / `FIRE_SHARE`, `pinned()`
  and `_problems()` read a sibling, docstrings.
- `services/writer_proof/weekly_plan.json`: the judge block. `services/writer_proof/weekly.py`: module docstring.
- Tests: new `tests/unit/writer_proof/test_aa1212_weekly_judge_acc1.py` (the sibling is v7 on acc1, steps and fire on
  acc1, the v7 registration file unchanged, a wrong registration id or an unpriced model refused, `judge_problems`
  accepts the sibling on acc1 only and v7 on the twin, the weekly plan loads with the sibling, a plan naming the twin
  for the sibling is refused, the v7 W5 pre-registration still loads and validates, R2 config validates with the
  sibling, one output judged on a fake acc1 caller, an acc3 reply is an identity mismatch). Updated fakes to the
  sibling's judge version / model: `tests/unit/writer_proof/test_aa1281_weekly.py`,
  `tests/integration/test_aa1281_weekly_eval_sql.py`; explicit instrument in `fire_instrument(...)`:
  `tests/unit/test_aa1212_experiments_acc1_first.py`, `tests/unit/writer_proof/test_aa1051_s283_instrument.py`,
  `tests/unit/writer_proof/test_aa1051_s285_fire_share.py`.
- Docs: `docs/context/writing-memory.md` (weekly eval paragraph), `docs/llm/eval-runbook.md` ("Which model an
  experiment runs on").

## Tradeoffs

- **The weekly baseline resets once, by design.** `judge_version` is `<instrument id>:<12 hex of tags + votes>@<model>`
  (`Pinned.judge_version`, `r2.row_judge_version`): the sibling's is `aa1048-two-step-v7-acc1:...@gpt-6-luna`, never
  equal to a v7 row's `aa1048-two-step-v7:...@gpt-6-luna-openai`. So the W5 proof B rows (judged by v7) no longer
  pair, and neither do the weekly rows of the weeks judged with v7; the first week on the sibling stores each sampled
  writer's baseline (verdict `baseline_set`) and the week after compares with it. The proofs as a baseline are lost
  for the weekly eval: the same judge on another connection is not the same measurement (D7).
- **acc1 down means error rows, not a twin fallback.** With the pin, an acc1 outage gives identity-mismatch error
  rows for the samples it hits (acc3 replies are logged and billed, not votes), so those samples do not pair that week,
  instead of silently mixing connections. If the tech lead prefers the advisory weekly judge to accept acc3 votes too, that is a
  follow-up (an allowed-connections set on the sibling, a new judge version).
- Same planning numbers as v7 (`FIRE_SHARE`): GPT-6 Luna has the same catalog price on acc1 as the twin
  (`r1.PRICES`), and the fire prompt and model are the same.

## Should know

- No migration, no setting, no route, no job kind change. No threshold added.
- Change-control lock: no prompt, route or registry the lock covers changed; `tests/unit/test_aa1052_change_control.py`
  passes on this tree.
- Read-only check after the next weekly run (Monday 02:00 UTC, or a manual run): `SELECT model, account,
  connection_key, count(*) FROM shared.llm_call_log WHERE stage = 'golden_weekly_eval' AND created_at > now() -
  interval '1 day' GROUP BY 1, 2, 3;` expect `gpt-6-luna` with `account = 'acc1'` (a Bedrock reply stores its
  connection key as the account), no `openai-direct` row.
