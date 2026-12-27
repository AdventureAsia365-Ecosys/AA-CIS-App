# AA-994: a kit CSV export never holds a formula

## Decisions

- `toCsv` puts an apostrophe before a text that starts with `=`, `+`, `-`, `@`, a tab or a carriage return: Excel and
  Sheets would run it, and exported names come from supplier files and customers. It is the rule `api/services/aws_bills.py`
  `csv_text` and `lib/sheetReconcile.ts` `csvCell` already had; it now holds for every kit table and page export.
- A number stays a number, also one a page passes as text (`-5.20`, `+12%`, a phone number of digits).

## Changed

- `frontend/app/_kit/core/csv.ts` (kit core: Booking and Partner get it with the next kit sync), `lib/kitCsv.test.mjs`.

## Tradeoffs

- A text such as "- see note" shows its apostrophe in the exported file.

## Should know

- `csvCell` in `lib/sheetReconcile.ts` stays: it also guards digits-only texts there, and a guarded cell is not guarded twice.
