# AA-1428 — S1 copy guards: the page's own voice, and excluded meals (slice 2, S314)

Slice 1 (day parsing) is `AA-1428.md`.

## Decisions

- **Root cause: the writer prompt.** `w_system_prompt` speaks of "the source" or "the supplier" in most of its rules, the
  fact sheet has headings such as NOT IN THE SOURCE, rule 9 forbids a superlative "the source does not make", and no
  rule said that the reader never sees the sheet. The model attributed each claim to "the source" to stay faithful. It
  is not the repair prompts: the S1 train makes no model repair. New rule 10: state the fact itself, never name the
  source, the supplier, the operator or the sheet, never say that a fact is missing. Prompt version `s1_generate` v5.
- **Validate refuses the wording under FORBIDDEN_WORD** (`services/quality/source_wording.py`): words that may never
  reach a reader. The code is hard, has its review severity, a reviewer's tick for a false positive and its labels. No
  taxonomy or route-table change.
- **What each check does is a setting** (review): `cis.quality_modes.a1_source_wording` (enforce, shadow, off; default
  enforce) and `cis.quality_modes.a1_meal_promise` (redraft, shadow, off; default redraft), seeded by the migration-only
  PR of this slice. One reader, `services/quality/copy_guard_modes.py`, for validate, the redraft route, the meta call,
  the S1 contract, the reviewer's marks and the queue's reasons. shadow: recorded in `quality_shadow` (and a warn in the
  contract), no redraft, no hold, no mark. An unreadable setting is the default. The forbidden words themselves, which
  share the code, do not follow the setting.
- **"Not provided" is a fact, not a leak** (review): "Meals: not provided" tells the traveller what they do not get. The
  empty-fact pattern covers stated, specified, given, listed and mentioned only.
- **Code never copies an empty fact from the source** (review): the S1 train drops the writer's fact lines and adds the
  source's own, so "Meals: Not specified" in a source day would fire the check on every draft, paid for twice and held
  each time. `source_fact_lines` takes the empty fact out and keeps the rest of the line.
- **One redraft, then a person.** FORBIDDEN_WORD has no redraft on the S1 train (its route row is a code strip). The
  router asks `copy_guards.wants_redraft` too: the first draft goes back once with the sentences quoted, a second draft
  that still has them goes to the hitl exit.
- **An excluded meal is a warning, not a block** (`services/quality/meal_promise.py`). The rule found 3 tours, all right,
  and no false one; three is too few for the D5 bar a hard code needs (0.70 with the Wilson bound; 3 of 3 gives 0.44).
  It asks for the same one redraft and is recorded in `quality_shadow` as INCLUSION_CONTRADICTED, the code and class the
  taxonomy has for it (its detector mode setting is `shadow`).
- **The meta call checks both**, so its one retry can fix a meta alone: two of the three meal tours had it there.
- **Never on a tenant (T2) rewrite**: the live Masters still hold the wording, so every rewrite of them would fail.
- **`validation_feedback` is dropped** from both `TourRunRequest` models and the ingestion payload. Nothing ever sent a
  value or read it. Inside a run, validate's feedback already reaches the writer as `state["feedback"]`. A body or a
  queued payload that still carries the key is accepted and the key ignored.

## Changed

- `services/quality/source_wording.py`, `services/quality/meal_promise.py`, `services/content_generation/copy_guards.py`
  (new), `services/quality/copy_guard_modes.py` (the same file as in the migration-only PR). `graph.validate_node`,
  `s1_train.route_after_judge`, `s1_writer_v2` (rules 8 and 10, `meta_problems`, `source_fact_lines`).
- `final_contract.py` (report mode), `review_days.py` (the reviewer's marks), `_shared._derive_field_failures` (the
  queue names the field and the sentence).
- `scripts/aa1428/copy_guards_report.py` (new): the read-only dry run.
- The S1 harness golden and the fence parity fixture: only the writer call's prompt sha moved. The release-0 prompt pins
  (`aa919_release0_prompts.json`): only the 20 A1 system prompts moved.

## Measured (the 929 live tours exported from Dev on 16/12/2026, $0, no model)

| Guard | Tours | Sentences | False positives |
|---|---|---|---|
| Source wording | 261 | 445 (435 distinct) | 0 |
| Excluded meal | 3 | 6 | 0 |

Read: every distinct sentence with "source", "supplier", "operator", "provider", "brochure", "fact sheet", "overview" or
"not stated" (about 470), and the meal sentences of every tour whose exclusions name a meal (59 leave one out for the
whole tour). Passed, as they should: "the source of the river", "water source", "spring sources", "food source", "local
sources", "the operator's office", "outside the operator's control", "local food supplier". Passed among the meals:
qualified exclusions ("not mentioned in the itinerary", "in <city>", "on the train", "that are not in your travel
plan"), a meal the source day gives ("a buffet lunch will be served"), and "Lunch is at a recommended restaurant".

Same counts after the review fixes. Of the 1,685 fact lines code copies from the 7,181 source days of these tours, none
fires the check and none is an empty fact today.

## Repair of the live tours (not in this PR)

- `s1_recompose` cannot do it: it guarantees the narrative is unchanged, byte for byte.
- `grounding.repair` can: one `s1_flag_fix` call that gets the source and the quoted sentences and returns only those. It
  needs a store half (a new version, a dry run, a publish), and `s1_recompose_store` has one to copy. Estimate from the
  text sizes (about 2,600 tokens in, 0.5k to 2k out with thinking): 0.001 USD per tour on Haiku 5.5, 0.01 to 0.02 on
  Sonnet 5.5. A full rewrite is about 0.06. For 263 tours: under 1 USD, 3 to 6 USD, or 16 USD. It also leaves the other
  sentences, the day structure and most of the atoms as they are.

## Tradeoffs

- The wording check is a list of patterns. After "the source of <x>" in the same field, a weak verb ("the source gives")
  is not read as pipeline wording.
- "Birds listed include" and "described as the oldest" pass. They are stiff, not wrong.
- A page that says "rice and curry lunch" while the exclusions list meals, and whose source says "enjoy a rice and curry
  lunch", passes: the source contradicts itself.

## Should know

- Nothing unpublishes a live tour. The checks act on its next run, re-validation, edit or approve. A reviewer who edits
  one of the 261 sees the sentences marked.
- `s1_recompose` skips these tours until they are repaired: their page today is worse than its stored verdict.
- The migration-only PR of this slice registers the prompt version and the two settings: apply it before this code
  deploys.
- **Two change-control components move, one per PR, and the orchestrator accepts each** (a lane never does): this PR
  moves `prompt_registry` to `b9a8564d827f6ede` (the `s1_generate` v5 entry of `prompt_versions.json`), the
  migration-only PR moves `gates`. Accepting one does not clear the other. Until then
  `tests/unit/test_aa1052_change_control.py` fails two tests here. Accept after main, with the migration-only PR in it,
  is merged into this branch: `python -m services.quality.change_control --accept prompt_registry --evidence ... --refs
  AA-1428`. The evidence must say that v5 was not measured with a model (an `eval:` run id only if the eval has run).
- To stop a check that misfires: Platform › Settings, set it to shadow (a second person approves, evidence required).
- A tour held while the check was on enforce keeps its stored code after a switch to shadow, until it is validated again.
- The prompt change was not measured with a model. After the deploy, run the R2 eval the runbook asks for, or count the
  guard on the next regenerated tours.
