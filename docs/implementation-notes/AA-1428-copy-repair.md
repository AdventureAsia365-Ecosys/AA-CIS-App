# AA-1428 — repair the flagged sentences of live catalogue tours (slice 3, S314)

Slice 2 (`AA-1428-copy-guards.md`) checks new drafts. 263 live tours still hold what it refuses: 261 name "the source",
3 promise an excluded meal (one does both). The tech lead chose (S314) to keep them published and to let Sonnet rewrite
only those sentences, for 3 to 6 USD.

## Decisions

- **The recompose store does the writing.** `s1_recompose_store` got a small `Kind` (lineage and stamp keys, writer name,
  actor, the extra page fields a kind may write). The default is the recompose; its tests are unchanged. The copy repair
  passes its own kind and reuses the selection, the skip reasons (`standing`, cut out of `decide`), the versioned insert,
  the score row, the publish, resume and `rolled_back`.
- **Contract exit stays `recompose`.** It is an automatic exit everywhere that matters: the hand-edit lock, the
  hand-made tour rule, the exit table. A new exit name would need an entry in each, and one missed entry would publish
  over a person's lock. `metadata.writer = copy-repair-v1`, `metadata.copy_repair_of` and the A3 job's creator
  `system:copy-repair` tell the two apart.
- **A whole sentence is the unit.** The checks quote a piece that can end at a semicolon or after "A.D.". The repair
  widens it to the full sentence in its line, so a rewrite has its context and a deletion leaves no half sentence. A day
  heading or a bullet in front stays out of it.
- **A sentence that stands on several days is several flags**, not an ambiguity: the wording check fires on each copy of
  the same words. A meal line ("Meals: breakfast, lunch.") is flagged only on the days where the check fires on that day
  alone, because another day's source may give the meal.
- **`grounding.repair` is called unchanged**: its system prompt is replaced (`COPY_REPAIR_SYSTEM`, in the prompt
  register), the source is always fenced, and each sentence goes in under its own label (field, day, the meal that is not
  included, the length a meta must keep). So each answer comes back on its own and is checked alone. The model is pinned
  (`sonnet-5-5`); the stage's own route is Haiku.
- **What code refuses and what a person reads.** Refused: see the docstring of `copy_repair.py`. Added to the plan: a
  number written as a word, a new promise ("not included" that turns into "included"), and a deletion of a sentence that
  states something (only "the source does not say ..." may go). Not refused but printed as `look:`: a number or name the
  sentence lost, a deletion, a first word no text of the tour has.
- **The yardstick is the served page's contract today**, not the stored verdict (deviation from the recompose). Every
  flagged page was stored as `publish` before the check existed and is `review` today, so a partly repaired page is
  always "worse than stored". `contract_pair` returns `worse_today` for this.
- **A partly repaired tour is written.** The final contract only records (`MODE_REPORT`) and `process_export` never reads
  it, so its own publish cannot demote it (integration test). Its score row then says FORBIDDEN_WORD, which is true.
- **Skipped before any call**: locked by a person, made by hand, elephant policy. Their publish would be refused and the
  version would end in `hitl`.
- **APPLY pins the pages, not the set.** GENERATE prints `count:md5` of tour, version and the sha of the repaired page.
  APPLY runs the same answers through the same checks and writes only when the page is the one in the file. So the pin
  does not move while tours are applied, and the same command resumes a stopped run.
- **First the calls, then the checks, in rounds of 16**: the checks run inside `no_model`, which replaces the gateway
  client for the whole process. The proposals are saved after each round.
- **The cost stop** holds twice the estimate for every running call; a failed call counts at its estimate.

## Changed

- New: `services/content_generation/copy_repair.py`, `copy_repair_store.py`, `scripts/aa1428/copy_repair_masters.py`,
  `tests/unit/quality/test_aa1428_copy_repair.py`, `tests/integration/test_aa1428_copy_repair_db.py`.
- `s1_recompose_store.py`: `Kind`, `standing`, optional text fields in the INSERT, three more columns in the selection.
  `s1_recompose.py`: `contract_pair` puts a changed narrative field into the new row and returns `worse_today`.
- `drafts.py`: a person's draft drops `copy_repair_of` like `recompose_of`.
- `docs/llm/prompt-register.md`, `docs/context/pipeline-stages.md`.

## Measured on the 929 exported tours (16/12/2026, $0, fake writer)

| | |
|---|---|
| Tours with a finding | 263 |
| Sentences solved by code | 3 (3 tours, no call) |
| Sentences for the model | 458 in 260 tours |
| Findings that could not be located | 0 |

A fake writer made of a dozen text rules got 373 of 461 sentences through the checks; 85 of the other 88 were sentences
its rules did not change. No page got worse in the deterministic grounding check. The export has no source summary,
description or highlights, so the live run can allow a few more numbers and names than this one.

## Tradeoffs

- The model's reading is not measured: the first 10 tours are the measurement. Every before / after is printed.
- A stated fact that only "the source" vouched for ("the oldest chapel in the valley") becomes the page's own claim. That is
  what rule 10 of the writer prompt asks for too.
- The ledger rows of these calls look like any `s1_flag_fix` sentence repair; they are found by tour and time.

## Should know

- Steps, inputs and exit codes: the docstring of `scripts/aa1428/copy_repair_masters.py`. It needs the deploy first.
- Two live tours have a literal "[summary]" in their page text. It is not a finding of these checks and stays.
- The recompose still publishes into a person's lock and is refused there (the version ends in `hitl`). Not changed
  here; its selection now has `human_locked` if someone wants the skip.
- Each applied tour queues an A3 atomize (about 0.01 USD). Wait for those jobs before a deploy.
