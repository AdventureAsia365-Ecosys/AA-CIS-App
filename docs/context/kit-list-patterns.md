# UI kit: list patterns (FilterBar, FilterChips, DataTable states)

Reference for the kit patterns a list page is built from: the filter bar with its phone sheet and active-filter chips,
a segmented filter kept in the URL, and the DataTable's no-match state, groups, phone card fields and light chrome.
The canonical code is in `frontend/app/_kit/core` of this repo; Booking, AA-Partner and TripPlanner get byte-identical
copies through the kit sync (root ADR 0016). See them in the kit gallery (admin Settings > UI kit, and the gated
`/kit-gallery` route of the visual job): entries **Filter bar**, **Active filter chips**, **Table states** and **Table with selection**.

## FilterBar

One filter bar per list. Every filter is a URL query key (`useUrlFilters`), so a filtered list survives a reload and a
link to it can be shared. Changing a filter drops the `page` key.

A change shows at once, before the router has moved the URL: `get` and `params` of every `useUrlFilters` on the page
return the last query written, and the next change builds on it, so two quick clicks both count (`urlFilters.ts`). A
link, back or forward wins over a change that is still on its way.

```tsx
import { FilterBar } from "@/app/_kit";

<FilterBar
  testId="upload-history-filters"
  search={{ key: "upload_q", placeholder: "Search filename…" }}
  selects={[{ key: "country", label: "Country", allLabel: "All countries", options, width: 180 }]}
  segments={[{
    key: "uploaded", label: "Uploaded",
    options: [{ value: "", label: "All time" }, { value: "week", label: "Last 7 days" }],
  }]}
  dateRange={{ fromKey: "from", toKey: "to", label: "Created" }}
/>
```

| Prop | What it does |
|---|---|
| `search` | The search box (row 1), debounced into the URL. It never folds into the sheet and never makes a chip. When the search key changes from outside the box (a table's Clear filters, back/forward) the box shows the new value. |
| `selects` | A labelled select per filter (row 2). Set `width` when the options load after the page. |
| `segments` | One choice of a few, drawn as the kit `SegmentedControl` and kept in the URL like a select. Give one option the value `""` ("All"): it is the default, chosen while the key is not in the URL, and it is not a filter. |
| `dateRange` | Two date fields; one chip for the range. |
| `children` + `extraKeys` | The page's own controls (wrap each in `FilterField`) and the URL keys they own: they count as filters and "Clear filters" clears them. |
| `extraChips` | Chips for those keys: a label, and `valueLabel` when the raw value is an id. |
| `chips` | `"auto"` (default): chips on a phone only, where the controls sit in the sheet. `"always"`: on every width. `"never"`. |
| `tools` | Buttons at the right of row 1 (Export CSV on a list without a DataTable toolbar). |
| `layout="toolbar"` | Inside a DataTable toolbar (`toolbarExtra`). |

**Phone (below 768 px).** Row 2 folds into a **Filters (n)** button (n = active filters, the search box excluded).
It opens a sheet (the kit Drawer, full width on a phone) with the same controls stacked at full width, a muted
**Clear filters** and **Show results**. The controls write the URL as they change, so closing the sheet loses nothing.
The active filters show under the bar as chips.

**Clear filters** is a muted text button, never red: clearing filters loses no data. It is drawn on every width and
disabled while no filter is set, so the bar never changes width.

Every select is named by its visible label (the label wraps the control), so axe `select-name` passes on any page
that uses the bar instead of a bare `<select>`.

## FilterChips

The active filters as removable chips plus "Clear filters". FilterBar draws them; a page that keeps its own filter
state can draw them too. The chip rules (`filterState.ts`): a chip per active select, segment, date range and
`extraChips` key, in the bar's order; a select shows the option's label, and a value no option has (an old link) shows
raw so it can still be removed.

Markup: a list named "Active filters"; each chip is one button whose visible text is "Label: value" and whose name is
"Remove Label: value" (the visible words are inside the name).

## DataTable states

| Prop | What it does |
|---|---|
| `filtered`, `noMatchTitle`, `noMatchDescription`, `onClearFilters` | **No match**: the page filtered the rows (its own bar, a server query) and none is left, or the table's own search box hides every row. The body says "No rows match" (or the page's words) with **Clear filters**, which clears the search box and calls `onClearFilters`. A list with nothing at all keeps the empty state (`emptyTitle`). |
| `groupBy`, `groupLabel` | One `<tbody>` per group headed by a `<th scope="rowgroup">` (the group's name and row count) on the wide table, a labelled group of cards on a phone. Groups come in the order of their first row on the page; rows keep their order inside a group. With paging, a group can continue on the next page. |
| column `meta: { priority: n }` | **Phone card fields**: when any column has a priority, a card shows the title column, then only the columns with a priority (1 first), then the unlabelled ones (`hideLabelOnCard`, an actions cell). Keep it to about four fields. A column without a priority stays on the wide table. |
| `phoneCard` | The page draws the whole card body; the selection checkbox and the row click stay the kit's. |
| `columnPicker` | **Light chrome**: when every row fits one page at the smallest page size, the table draws no pager and no Columns button (and no toolbar when nothing is left in it). `columnPicker` forces the button on or off. |
| `caption` | A visually hidden `<caption>` and the name of the table's region (the scroll box; the card list on a phone). |

## DataTable sorting, paging and selection

- **Sort**: a sortable header is a button (Tab, Enter; Shift+Enter adds a second sort). A header that is a function keeps
  its own controls and gets a "Sort by ..." button after it. A list the server sorts must keep its rows while the next
  answer loads (`placeholderData`), or the header leaves the page and the focus is lost; in the CIS admin use
  `keepWhileSorting` (`frontend/lib`).
- **Page size**: `pageSize` holds from the first render. A size that is not in `pageSizeOptions` is added to the pager.

| Prop | What it does |
|---|---|
| `enableSelection`, `bulkActions` | A box per row and "select all": in the header, and on a phone as "Select all (n)" above the cards (two rows or more). It covers every row that passes the search, on all client pages; with `serverPagination`, the loaded page. |
| `selectedIds`, `onSelectedIdsChange` | The page owns the selection (`getRowId` values); give both or neither. An id with no loaded row is kept but is not in `selectedRows`. Use it to untick rows after a run or to clear the ticks when the page shows another list. |

The column meta keys the kit reads (`align`, `hideLabelOnCard`, `priority`) are declared on TanStack's `ColumnMeta` in
`DataTable.tsx`. An app adds its own keys with the same module augmentation; a key declared twice must keep the same
type.

## Where they are used first

- **Import tours** (`/admin/upload`): "Recent imports" (search and an "Imported" segment), and **Rewrite**
  (`/admin/s1-rewrite`): "Tours ready for rewrite" (country and source-file selects), use the FilterBar; both tables
  show the kit empty and no-match states.
- **Master content** (`/admin/master-content`): search, country, score and version are FilterBar filters and the status
  tab is the `status` key, all in the URL; the empty list shows the kit no-match state.
- **Tours missing data** (`/admin/tours`): country, missing item and page live in the URL; a country name sets the
  country filter; "Export CSV" holds every tour of the filter, not only the page shown.
- **Content workspace** (`/admin/content-workspace`): a search that hides every hand-made tour shows the no-match
  state; a phone card shows the name, State, Supplier and Country.
