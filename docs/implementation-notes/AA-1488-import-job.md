# AA-1488: the import runs as a job (backend)

## Decisions

- **The slow step.** Measured on a laptop with invented tours: 1,200 tours in CIS, a workbook of 400 rows, the model gates
  mocked. A preview took 19.6 s, 15.4 s of it in `near_duplicate.Checker.check`: each row compared with every tour in CIS,
  pure Python on the event loop, so the API answered nobody else meanwhile. Reading the workbook took 0.07 s, the
  queries about 1 s together. Three counts were repeated for each pair (the days of a duration, the words of an
  itinerary, the union of two word sets); each is now done once. The same preview takes 8.2 s (comparison 4.6 s) and
  gives the same verdicts. The time of the model gates (8 rows at a time) is not in these numbers: read it on Dev.
- **A job, because cheap was not enough.** 400 rows plus the model gates can still pass 29 s.
- **One kind, `tour_import`**, for the preview and the save: `concurrency=2`, `max_attempts=2`, `expected_seconds=300`.
  It does not hold a deploy: a released job runs again without harm.
- **The answer lives in `shared.job.result`**, not in S3. The save writes it in the transaction of its tours, so it exists
  exactly when they do. S3 would need a delete right and a lifecycle rule the task role does not have.
- **Net prices.** Only `content.write` reads the answer, as before; the Jobs page shows other roles the counts. A preview
  has an end date, the setting `cis.content.upload.preview_keep_hours` (24): refused by the read from that hour, taken
  off the row by the next import or the daily `retention_job` run. An error text is the first line only: asyncpg adds the
  refused row to a constraint error.
- **Never twice.** The batch id is the job id. A second attempt first looks for the answer the first one left. Two jobs
  for one file are stopped by the import key, as two synchronous saves are.
- **The same request finds its job** (file, tabs, match list, preview or save): a running one always, a finished save while
  its import stands, a finished preview never, since CIS may have changed.

## Changed

- `services/ingestion/import_jobs.py`, `import_run.py`, `import_steps.py`, `services/jobs/tour_import_job.py`,
  `api/routers/admin_pipeline/tour_imports.py`: new.
- `POST /admin/ingest-s3` uses `import_run.py`, so both ways give one answer.
- `process_file` takes the batch id, the steps and a callback inside its transaction.
- `sku.set_one` writes the canonical tour id in the audit row. With an upper-case id in the address the undo of an import
  did not see the change and could remove the tour.

## Tradeoffs

- A preview of 400 rows is about 2 MB of JSON on a job row for a day.
- The worker looks for work every 5 seconds, so a small file waits a few seconds longer than before.

## Should know

- `POST /admin/ingest-s3` stays for the page until its own change is live, and for tabs left open. Then it can go.
- The worker now opens the workbook (up to `cis.content.upload.max_file_mb`), two at once at most: watch its memory after
  the first large imports.
