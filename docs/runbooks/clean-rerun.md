# Clean rerun runbook (AA-653)

Reset everything derived from `raw_tours`, then rebuild the platform wave by wave, Bhutan first.
Written S207 (01/10/2026) against Dev `:410`, migration 195.

## 0. Preconditions
- Admin audit fixes live (AA-702): S1 lists active sources only, `v_trip_registry` active only,
  notifications work, External Spend has one key per tenant.
- Jev questions as configured on Jev Decisions (13 enforce, 10 shadow) — see `docs/architecture/at-series-v2-design.md`.
- **RDS manual snapshot** taken right before the reset (`aa-cis-dev-db-pre-rerun-YYYYMMDD`).
- DataForSEO balance checked (External Spend → DataForSEO) and enough for the wave (see §3).

## 1. Reset (once)
Script: [`clean-rerun-reset.sql`](clean-rerun-reset.sql). Part 1 is a read-only count; part 2
deletes in one transaction, child → parent, and only commits when every deleted table is 0 and
`raw_tours` is still 793.

| | Tables |
|---|---|
| **Delete** | publish_log, content_piece, angle_gate_option/request, subject, debate_brand_fit_cache · atom_ranking, atom_embedding, atom_matches, atom_segment_member/alias, route, hub, atom_segment, atomize_day_fingerprint, tour_atoms · review_queue, quality_scores, seo_context (old format only — `:ideas_v3` rows are the S1 SEO cache), tenant_tour_versions, published_tours, generated_content |
| **Reset** | `raw_tours.pipeline_status → 'ingested'` (rows, `source_status`, `lifecycle_stage` untouched) |
| **Keep** | raw_tours/raw_sources/upload_staging · tenants, brand rules, tenant config, competitor cache, facts, destinations · **search_demand, segment_research_log, question_embedding** (paid research cache) · all logs (llm_call_log, dfs_call_log, decision_log, job, pipeline_runs, notifications, audit_log) · Jev + model config · all `tripplanner.*` (no FK into CIS tours) |

## 2. Waves
Order: **Bhutan (34)** → Mongolia 17, Sri Lanka 20, South Korea 30, Taiwan 36, Thailand 43, Laos 50,
Vietnam 1 → Nepal 70, Japan 80 → China 119 → India 236 (active sources, 01/10/2026; total 736).

Each wave:
1. **S1** — S1 Rewrite page, filter the country, "Settings default" model. The server runs the tours; the page shows the run and may be closed (at most `cis.spend.rerun_wave_max_tours` tours per run).
2. **Review Queue** — approve/reject; Master Content shows the wave's masters.
3. **A3 atomize** — Social Content → Atomize, run for the wave's tours (job).
4. **Segment research** — admin research for the wave's places/markets, with the job budget set.
5. **Score / Route / Hub** — recompute; check 02–04 tabs.
6. **Slate** — one test tenant (WanderLux) for the wave; T8–T10 on 2–3 pieces.
7. **Verify pack** (below) + Playwright pass of the touched pages.
8. **Jev** — new verdicts on Jev Decisions; calibrate shadow questions from this wave's data.
9. TripPlanner re-extraction — after the CIS rerun, not per wave (TripPlanner is parked).

### Close the wave (AA-1428)
The system proves the wave itself; the verify pack below is for what only a person can see.
1. Wait until the Jobs page shows no tour job (the place jobs end well after the last atomize).
2. The check runs by itself about 10 minutes later. To run it now: `POST /admin/tour-sync/run`.
3. `GET /admin/tour-sync`: a failing check names the tours and the repair. Repair, wait for the queue, run it again.
4. `POST /admin/waves/{id}/close`. It answers 409 `tour_sync_not_clean` while a tour job is at work, or while the newest
   run did not pass or is older than the last tour job; `jobs` in the answer names what is in the way. What is left on
   purpose: an administrator closes with `{"reason": "..."}` (at least 20 characters), and the reason stays on the wave.

### Verify pack per wave
- Masters: `published_tours` for the country = approved count; 0 masters on superseded sources.
- Atoms: every master has atoms; 0 atoms on a day the source doesn't have (A3-1 gate).
- Segments: no cross-country segment (AA-695); landing questions only in the segment's country.
- Costs: External Spend per stage for the wave vs the estimate below; DFS balance after.
- UI: Dashboard, Master Content, Social Content 01–05, Jobs, Jev Decisions load without errors.

## 3. Cost estimate (from llm_call_log / dfs_call_log, 01/10/2026)
S1 DataForSEO after AA-653 (S1 Rewrite runs an `s1_seo_prefetch` job first):
- a tour with an `:ideas_v3` seo_context row younger than `S1_SEO_REUSE_DAYS` (365) buys nothing;
- places already in `search_demand` (Segment research cache) are used free, PAA included;
- the rest share `keywords_for_keywords` tasks (≤20 seeds, ~6–10 tours per $0.09 task); no separate
  `search_volume` task; SERP $0.002 per tour for PAA.

| Per tour | LLM | DataForSEO |
|---|---|---|
| S1 (generate + judge + fix + nudge + audit) | ~$0.07 | ~$0.01–0.02 (was $0.18) |
| A3 atomize | ~$0.05 | — |
| Segment research | small | mostly cached (search_demand kept) |

- **Bhutan wave:** ≈ $2.4 LLM + ≤ $0.7 DFS + $1.7 atomize ≈ **$5** — measure and update this table.
- **Full catalog (736):** ≈ $90 LLM + ≈ $10–15 DFS for S1 + research. DFS balance $48 covers it.

## 4. Rollback
Restore the pre-rerun snapshot to a new instance and swap the secret, or re-run S1 from raw — no
raw data is touched by the reset.
