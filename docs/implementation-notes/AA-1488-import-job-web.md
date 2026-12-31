# AA-1488: the import page waits for a job (frontend)

Follows `AA-1488-import-job.md` (the API). Merge after the API is deployed.

## Decisions

- **Every preview and save is a job**: the first check, the check with other tabs or a match list, and the save. One way
  to do it, and a small file ends within a few looks (after 0.7 s, 1 s, 1.5 s, then every 2 s).
- **A reload finds the jobs of the browser tab.** `importStore.ts` keeps names and ids in `sessionStorage`, never a row or a
  price. A card comes back with its preview or its result; a closed Duplicate Review stays closed. "Start again"
  forgets them.
- **A check with other tabs or a match list is kept next to the last preview** (`next` in the store) from the moment it
  starts. A reload waits for it; when it failed, the page says why and shows the last preview with its own tabs.
- **A lost connection is not a failed import.** Ten looks in a row without an answer end the wait with a sentence that
  the import may still run; a deploy is shorter than that. Trying a save again answers the same job, so nothing is
  written twice.

## Changed

- `importJob.ts` (start and follow), `importStore.ts` (what a reload needs): new. `importApi.ts` keeps the limits and the
  upload of the file.
- `useImport.ts`: `previewAgain` for the tab and match list panels, and the restore of the cards.
- `FileCard.tsx`: one line with the running step and the rows done, in English and Vietnamese.

## Tradeoffs

- After a reload the browser no longer has the file. "Try again" reads the uploaded copy.
- A new browser tab does not see the jobs of another one; a finished save is in Recent imports.

## Should know

- Nothing on the page calls `POST /admin/ingest-s3` any more. It can go once no old page is open.
- A file that is read again with other tabs or a match list cannot be saved until the answer is there (`rechecking`): the
  check can now take minutes, and Save would have taken the choice of the last preview. Its count leaves the Save button.
