# AA-1482: the tables of the new SKU format (migration only)

## Decisions

- Two new tables in `silver_aa_internal`, class expand: `tour_sku_alias` (the old SKUs a tour still answers to) and
  `tour_sku_proposal` (the newest dry run, one row per live tour).
- Both key a tour by `COALESCE(source_group_id, tour_id)`, the key the SKU rules already use, so a new version of a tour
  keeps its aliases. No foreign key: a source group is not a unique column of `raw_tours`.
- One old SKU belongs to one tour (primary key), and one new SKU is proposed for one tour (partial unique index).

## Changed

- `api/migrations/NEXT_cis_aa1482_tour_sku_alias_proposal.sql` (numbered at ship).

## Tradeoffs

- The proposal is stored, not worked out on each read, so the list the tech lead reviews is the list a later apply uses.

## Should know

- Nothing reads the tables until the code PR (`AA-1482.md`). The settings of the format ship there.
