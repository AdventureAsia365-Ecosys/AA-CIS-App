# Business owner's answers to the Jev review (reviewed calibration input, recorded 2026-12-02)

Source: the Jev review Google Sheet for the business owner (2026-09-30), tab "Hoi chi Thu", column D, last edited
2026-10-01 (link in root `docs/calib/README.md`; Jira PR-13). Until today the answers lived only in that sheet and in root audit
files. This page records them as a **reviewed calibration input**: the business owner gave them, the tech lead
reviewed them on 2026-12-02 and compared them with what the system enforces today.

Live values below were read on 2026-12-02 from `GET /admin/decisions/summary?days=30` and `GET /admin/decisions/log`
(CIS admin, Dev). The questions' floors are already editable on the admin Decisions page
(`PUT /admin/decisions/questions/{key}`, `threshold_version` increments on each change).

## The six questions and the answers

| # | Question (as asked) | Our proposal at the time | Business owner's answer (verbatim, no diacritics in the sheet) |
|---|---|---|---|
| Q1 | Keyword floor: 0.30 or 0.15? | Keep 0.30 (200 labelled pairs, 55/55 correct); lower to 0.15 at the first false reject | "thu tao 4 gio (basket): uu tien 1 > 0.5 luc nao cung dung, >0.3 -> =0.5, >0.15 -> =0.3, < 0.15 loai" |
| Q2 | Generic questions do not score: still the rule you want? | Apply platform-wide | "cau hoi chung chung la nhung cau hoi ve visa, thoi tiet tung mua?..." |
| Q3 | Country scope per Segment's tours instead of the whole export: OK? | A Nepal question does not count for a Bhutan moment | "Phai xem so ngay o Bhutan neu hon 50% tong so ngay tour phai co bhutan, duoi 2 ngay thif khong tinh" |
| Q4 | Landing question re-scoring: what would you change? | ~200 same-kind pairs, judge question = the exact Jev wording | "chua ro cau hoi nay" |
| Q5 | Does your writing step check every sentence against the source? How? | We add numbers by rule, other sentences by Jev | "Buoc nay su dung jev hieu qua o locall nhung chua tinh duoc hieu qua khi production phai tim phuong phap thay the, Opus hoac Luna" |
| Q6 | Who contacts TypeSafe about a DPA / zero retention? | Needed before real tenants' content goes to Jev | "Cau tra loi o tren" |

Reading of each answer (English):

- **Q1.** Four baskets instead of one floor: p > 0.50 = priority 1, always used; 0.30 < p ≤ 0.50 = used with weight
  0.5; 0.15 < p ≤ 0.30 = used with weight 0.3; p < 0.15 = dropped.
- **Q2.** "Generic" means questions such as visa rules and seasonal weather.
- **Q3.** A country counts for a tour by its share of days: more than 50 % of the tour's days in Bhutan means the
  tour must carry Bhutan; fewer than 2 days in a country means that country does not count.
- **Q4.** The question was not clear to her. Dropped; no change.
- **Q5.** Jev worked well for sentence checks in her local runs, but its value in production is not proven; look for
  a replacement method (Opus or Luna).
- **Q6.** "The answer is above", read as Q5: no DPA work with TypeSafe now. Recorded as an interim default on
  2026-12-02 (root `docs/legal/register.md` §(c)): agency content does not go to Jev.

## Answer vs what the system enforces today

| # | Her answer | Enforced today (live, 2026-12-02) | Gap |
|---|---|---|---|
| Q1 | 4 baskets: > 0.50 always; 0.30–0.50 weight 0.5; 0.15–0.30 weight 0.3; < 0.15 drop | `a3_keyword_belongs` (the question asked; stage `a3_research`): **enforce**, reject ≤ **0.45**, accept ≥ 0.85, threshold v2 (S223). A reject means the keyword's volume is not bought or credited; grey and accept are bought and credited in full (no weights). `a1_keyword_about_tour` (S1 SEO ideas): **enforce**, accept ≥ 0.80, reject ≤ **0.40**, v2 (S246); 0 verdicts in the last 30 days | **Yes.** Today drops everything up to 0.45, she drops only < 0.15. Last 60 days of `a3_keyword_belongs`: 1,266 rejected verdicts, of which 413 sit at 0.30–0.45 and 647 at 0.15–0.30 (she would keep both with a weight), 206 below 0.15. 128 grey verdicts at 0.45–0.50 are credited in full (she would weight them 0.5). No weighting exists anywhere: demand is all or nothing |
| Q2 | Generic = visa, seasonal weather | `a3_question_about_here`: **enforce**, reject ≤ 0.30 (a confident "names nothing particular to these countries" drops the question). `a3_question_foreign` is **off** since 2026-10-21 (AA-803) | **Partly.** Visa and weather questions that name the country often pass. Last 60 days, verdict rows whose question contains visa / weather / best time / season / climate / monsoon: about 131 dropped, about 59 kept (grey). Substring counts, overlapping, not de-duplicated |
| Q3 | Country counts by day share: > 50 % of days must count, < 2 days never counts | A Segment's scope is the set of its tours' `raw_tours.country`: one country per tour, from the tour's source row (`atom_ranking.LANDING_SEGMENTS_SQL`). Day-level countries are not used | **Yes.** A multi-country tour (for example Nepal + Bhutan) carries only its source country, so a Bhutan place on a Nepal-row tour is judged against "Nepal"; a 1-day side trip into a neighbour is ignored either way. The number of multi-country tours is not measured yet |
| Q4 | Question not clear | `a3_landing_belongs`: enforce, reject ≤ 0.40, v2 (agent labels, S204/S223) | None: dropped, nothing to change |
| Q5 | Jev in production unproven; find a replacement (Opus or Luna) | Master content: `a1_claim_supported` enforce, accept ≥ 0.85, no reject ceiling; numbers, meals and clock times by deterministic rules (AA-803). Agency (T-series) drafts: Jev runs only for allow-listed tenants, and `shared.jev_tenant_allowlist` is **empty** today, so agency drafts are checked by the gateway's LLM judges (Claude and GPT-6 Luna routes), the two-step claim instrument (AA-1048) and the AI reader panel | **No gap in direction:** production checks for agency text already run without Jev. Open work is measurement, not a new method: the blog re-measure (AA-1169) and the claim instrument (AA-1048) |
| Q6 | (see Q5) | Allowlist empty: no agency content reaches Jev | None. Interim default recorded in the root register |

## Follow-up proposals (not yet issues; the tech lead decides)

Lesson rule: a threshold proposal must say "zone → what the system does → how quality changes" first.

1. **Q1 — measure the basket on stored verdicts ($0).** Replay the last `a3_keyword_belongs` verdicts in her four
   bands and compute each place's demand score twice: today (all or nothing at 0.45) and weighted (1 / 0.5 / 0.3 / 0).
   Report how many Segments change rank and which keywords enter (read-only, aggregate, through the ECS exec runner).
   *Zone → action → quality:* raising what is kept (0.15–0.45) means buying volume for keywords our labelled sample
   found wrong 99 % of the time at ≤ 0.45 (S223): about 1 cent each, and their demand would be credited to the wrong
   place unless it is down-weighted. Her weights are the down-weighting.
2. **Q1 — if the replay supports it: weighted demand credit.** Replace the single reject floor of
   `a3_keyword_belongs` with band weights, each band edge and weight an admin setting (no hard-coded values). The
   buy decision and the credit weight become separate: buy at p ≥ 0.15, credit volume × weight. Then the same
   question for `a1_keyword_about_tour` (which keyword ideas the S1 writer sees), where a wrong accept can steer the
   writer into a promise the source lacks, so its accept floor stays 0.80 unless a relabel shows ≥ 95 % precision.
3. **Q2 — generic-question rule.** Mark visa, weather, season and "best time to visit" questions as generic with a
   deterministic, admin-editable term list, so they never count for a Segment's demand ($0, exact). Alternative:
   add her examples to the `a3_question_about_here` criteria (new `question_hash`, every pair re-asked once, about
   0.40 USD at the current rate). Measure the kept/dropped split before and after.
4. **Q3 — country by day share.** Derive each tour's countries from its itinerary days (each day place keeps its own
   ISO country), apply her rule (a country with > 50 % of the days always counts, one with < 2 days never counts,
   others count), and use that set as the Segment scope instead of the source-row country. First measure how many
   active tours have days in more than one country ($0 query). The two numbers (50 %, 2 days) become admin settings.
   Open point to confirm with her: a country with 2 days or more but ≤ 50 % (counted in this proposal).
5. **Q5 — no new work item.** Keep agency-text checks on the gateway judges; report the AA-1169 re-measure and the
   AA-1048 instrument result to her in the weekly report.

## Status

- Q1–Q6 recorded here; this page is the reference for any later change to the keyword or scope questions.
- Interim defaults that follow from these answers (agency content not sent to Jev) are in root
  `docs/legal/register.md` §(c), dated 2026-12-02, each changeable by the business owner.
