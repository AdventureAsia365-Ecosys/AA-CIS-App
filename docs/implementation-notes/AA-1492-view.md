# AA-1492 (view): Booking reads no net price

The writer, import and publish part is in `AA-1492.md` (the code PR).

## Decisions

- **The view decides by the wording itself**, not only by the saved reason `net_price`: a tour whose price nobody parsed
  has no saved row, and that was the gap. The pattern is the one of `services/reference_price/parse.py`.
- **Any space or hyphen joins the words** ("not-for-publishing"), also a non-breaking one; "not public", "non-publishable"
  and "internal only" count too. "Not published - price on request" does not: 485 cells of the staff file say it, and
  they hold no price.
- **A net row always has a status.** Booking parses the text itself when `reference_status` is NULL; `needs_review` makes
  it keep no amount, and the text is NULL too.
- **The net text stays hidden after a confirmation.** The issue asks for "until a person confirms a selling reference";
  the confirmed amount is served, the supplier's net text is not, because confirming a selling price does not make the
  net price public.
- **Accepting the parse of a net text is not a selling reference.** Only a value a person entered or imported (origin
  `staff` / `import`) is served for a net row; a net parse accepted before this change goes back to `needs_review`.
- **v1 leaves a net row out.** It has no status column, and Booking still falls back to it when v2 is not readable.

## Changed

- Migration `NEXT_cis_aa1492_net_price_views.sql` (contract, catalog recipe): `catalog.v_tour_price_reference_v2` and
  `_v1`, same columns, owner and grant.
- `tests/integration/test_aa1492_net_price_views.py`; conftest skips the file like 365 and 403.

## Tradeoffs

- "FYI only", "commission" and any agent wording in a price cell count as net. A public price that carries such a word
  waits for a person; the reverse error would show a net price.

## Should know

- Booking drops the text and amount of these tours at its next catalogue sync (15 minutes), and staff see "no reference"
  until someone enters a selling price on the CIS Reference prices page.
