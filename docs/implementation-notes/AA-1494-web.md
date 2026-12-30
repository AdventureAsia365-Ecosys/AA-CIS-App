# AA-1494 — Import tours: the history, the report and the undo on the page

Session S329 (lane l1), agent Claude Code. The API side is in the note of the same issue without the suffix.

## Decisions

- **The server pages, searches and filters** (20 per page). A column sort orders the page shown, as in every kit table with
  `serverPagination`.
- **Tabs under the file name, the person in a column**: the 18 imports of one workbook differ in the first cell.
- **The undo is a drawer, not a confirm box**: it reads the count first and lists every tour that stays with its reason. The
  button carries the number, and that number is what the server checks. After a refusal the list is read again.
- **A replaced tour links to its old version**, where a person can make it live again.
- The undo shows only to `content.write`, and only while the server says `open`. The report shows to every reader.
- The report goes through `downloadFile` (AI & spend); `lib/downloadHeaders.ts` lets the BFF forward its file name.

## Changed

- `app/admin/upload/`: `RecentImports.tsx`, `importWindow.ts`, `page.tsx`; new `UndoImport.tsx`, `importHistory.ts`,
  `ImportHistory.messages.ts` (EN and VI).
- `lib/downloadHeaders.ts`, `lib/auditEvents.messages.ts` (`tour_import.undone`).

## Tradeoffs

- A refusal shows the server's English sentence in both languages, as the other pages do.

## Should know

- Against an API of before the undo the table still lists the last imports, without the new columns' content and actions.
- Looked at on 1280 px and 390 px with a mocked API (local, not committed).
