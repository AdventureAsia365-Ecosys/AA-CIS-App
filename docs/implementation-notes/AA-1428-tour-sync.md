# AA-1428 — a tour change reaches everything made from it (tour sync, S314)

When the text of a live tour changes (S1 rewrite, sentence repair, import, staff edit), its atoms, Segments, places,
photos, caches and marks must follow. PR 1 closes the gaps found in code; PR 2 adds the check that proves it.

## Decisions

- **The atoms follow the version the tour serves.** An `a3_atomize` job carries a snapshot of its text. It now compares
  its version with `published_tours.generated_content_id` before the first read and again inside the transaction of every
  write, holding the published row (`FOR SHARE`): a publish either committed before (the run stops) or waits a few
  milliseconds and queues its own job after. The job ends succeeded with `atomize.status = "superseded"`: nothing went
  wrong, the served version has its own job. A read that was paid and came too late still gets its ledger row.
- **One day is one transaction.** The day's atoms, the retirement of the others and the fingerprint used to be separate
  statements on one connection. The served-version lock needed a transaction, so a crash can no longer leave half a day.
- **A staff delete is a mark on the atom, not a new column.** `tour_atoms.human_seam_notes` (a JSON list no code used)
  gets one `{"kind": "staff_deleted"}` entry on PATCH and loses it on the undo, so this PR needs no migration. The
  pipeline keeps deleting and reviving atoms as before. Deletes from before the mark are read from the `source_fanout`
  job each one queued, while that job is kept.
- **One membership per atom.** The segment stage removes the row of the Segment an atom left in the same transaction as
  the new one. Old rows heal when their tour is read again; `scripts/aa1428/double_segment_atoms.py` cleans the rest
  (counts and DRY RUN first, pin, restore file). No migration deletes anything.
- **A segment run writes only on what it planned on.** It reads, asks Jev for seconds or more, then writes, and two runs
  can work on one tour (an atomize and the recompute of a staff delete). The write transactions now go one after another
  (one advisory lock, held for the write only) and each reads the tour's atoms and memberships again first; changed ones
  mean a new plan, at most 4, then a retryable error. No row locks: whoever changes an atom after that read runs a
  segment stage afterwards. The catalogue-wide lock also covers a merge that moves the members of another tour.
- **The tour recompute and the catch-up clear the brand-fit scores of the Segments they changed**, in the same
  transaction. Only the atomize job did, after its segment stage.
- **A failed later step fails the attempt.** Segments, brand-fit cache, card links and the place job were best effort
  and hidden in a succeeded job. The next attempt skips the days already read and repeats the steps for the same
  Segments; after the last attempt the job is failed on the Jobs page with the steps named and the atoms kept.
- **One shared purge of the trip pages.** A text publish, a new tour graph and moved photos queue one coalesced job
  (3 minutes after the last change, at most 20 after the first, `shared/jobs/coalesce.py`). TripPlanner answers 400 to a
  reason it does not know, so the notice on the wire is the accepted `tenant_text` with `tenant_id` null (the whole
  catalogue tag) and the reason `approval_setting`; the job's payload and result name the real cause.
- **Photo places are re-checked by the rules that gave them.** A new part `recheck` of `photo_match`. A photo keeps a
  place that its own file name still shows, even when the tour no longer stops there: the place is a fact about the
  photo. Only a place nothing confirms is cleared. Questions stay with the `places` part.
- **The run the system starts by itself respects `cis.photos.place_match_on_sync`.** Off, it gives a photo only a place of
  its own tour; a place the search of the country gives is counted as `wait` and left to a run a person starts.
- **A place cover whose photo left is emptied** in `fill_destination_covers`, so every caller does both halves.

## Changed

- `services/acp_contract/served_version.py` (new), `a3_atomize.py`: the served version, the staff marks, `_write_day`.
- `services/export/a3_follow_steps.py` (new), `handler.py`, `services/jobs/a3_atomize_job.py`: failed steps, repeat,
  superseded; the publish closes only review rows that name a version of the AA tour; the purge after a publish.
- `services/acp_contract/segment_members.py` (new), `segment_matching.py`: one membership, written on unchanged inputs;
  `services/recompute/stages.py`, `segment_catchup.py`: the brand-fit scores.
- `services/jobs/tripplanner_purge_job.py`, `shared/jobs/coalesce.py` (new): `catalog_text`.
- `services/photos/place_recheck.py` (new), `photo_match_job.py`, `sync.py`, `tour_graph_job.py`, `photo_sync_job.py`,
  `admin_photo_folders.py` (part `recheck`; the admin run is never mistaken for the automatic one).
- `services/content_generation/s1_recompose_store.py`: the open `raw_tour` mark goes to the repaired version.
- `api/routers/admin_atoms.py`: the staff mark, and a delete or its undo also queues the tour's place job
  (`services/places/enqueue.after_atom_curation`): a place could keep resting on a deleted atom.

## Tradeoffs

- The debounce and the wait of the shared jobs are technical constants equal to the ones of the recompute and place jobs
  (3 and 20 minutes), not settings: 20 minutes stays below the hour the deploy gate looks ahead for a scheduled job.
- The TripPlanner browse Lambda keeps the places of a country up to 30 minutes of its own, so a page opened right after a
  purge can still show an old stop until then. A purge 30 minutes later would hold every deploy for 30 minutes.
- The legacy whole-tour atomize (an itinerary without day headings) writes random atom ids, so a staff delete there
  cannot be recognised in a re-read. No live tour uses that path today.

## Should know

- A staff edit of an atom's text is still replaced by the next read of its day, as before: only deletes are kept.
- A job that fails for a later step keeps its atoms and fingerprints. Retry on the Jobs page repeats the steps for $0 of
  atomize cost.
- The browse Lambda and TripPlanner need no change for this PR. A dedicated reason (`catalogue_changed`) can replace
  `approval_setting` on the wire once TripPlanner accepts it.
