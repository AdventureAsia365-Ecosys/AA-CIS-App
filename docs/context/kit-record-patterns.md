# UI kit: RecordLayout, FactList, KitLink looks and CenteredCard

Reference for the kit's record page patterns. The canonical code is in `frontend/app/_kit/core` of this repo; Booking,
AA-Partner and TripPlanner get byte-identical copies through the kit sync (root ADR 0016). See every state in the kit
gallery (admin Platform > UI kit): entries **RecordLayout**, **FactList**, **KitLink looks** and **CenteredCard**.

## RecordLayout (`core/RecordLayout.tsx`)

The one frame of a record page (a supplier, a trip, a tenant): facts left, tabs and the open tab in the middle,
people / tasks / tags right.

```tsx
<RecordLayout
  header={<PageHeader title={s.name} back={{ href: "/suppliers", label: "Suppliers" }} actions={…} />}
  band={<ReadinessStrip … />}
  factsSummary={[{ label: "Country", value: s.country }, { label: "Phone", value: s.phone }]}
  facts={<Section title="Contact"><FactList layout="rows">…</FactList></Section>}
  tabs={{ tabs: TABS, active: tab, onChange: setTab, urlParam: "tab", ariaLabel: "Supplier sections" }}
  side={<RecentActivity … />}
  wideTab={tab === "contracts"}
>
  {the open tab}
</RecordLayout>
```

| Window | Normal | `wideTab` |
|---|---|---|
| from 1440 px | facts, tab, side | facts with the side under them, tab |
| from 1024 px | facts with the side under them, tab | one column |
| below 1024 px | one column | one column |

- The two widths are `COLUMN_BREAKPOINTS` in `core/tokens.ts`. The columns are CSS only, so the server HTML is right.
- One column: the facts fold into a short strip (`factsSummary`, two to four facts, and "Show all facts") above the
  tabs, and the side comes after the tab.
- `tabs` takes the kit `Tabs` props. Use `urlParam` when the page keeps the tab in state; leave it out when the page
  already reads the tab from its router (Booking), or its links to `?tab=` on the same page would not switch the tab.
  `variant="links"` is for tabs that are routes.
- `wideTab`: set it while the open tab holds a wide table.

Do not wrap a record page in a CSS container (`container-type`): in some browsers it becomes the containing block of
the `position: fixed` menus and drawers inside a tab.

## FactList and Fact (`core/FactList.tsx`)

Read-only label / value rows in a `<dl>`. `layout`: `grid` (default, label above value, `minColumn` px per column),
`rows` (label left; drawers and side columns), `inline` (the RecordLayout strip).

`Fact`: `label`, the value as children, `wide` (full width), `mono` (codes, ids), `copy` (the text a "Copy <label>"
button copies). An empty value (null, undefined, "") shows a muted dash read as "Not set"; 0 is a value. Long values
wrap. Do not write your own "—".

## KitLink looks (`core/KitLink.tsx`)

`<KitLink href look="inline | back | external">`. No `look` = no style (tabs, rows). `inline` for a link in text or a
fact; `back` for the way back to a list (the PageHeader `back` uses it); `external` opens a new tab, shows an arrow and
says "(opens in a new tab)" to a screen reader. For an action, use `LinkButton`.

## CenteredCard (`core/CenteredCard.tsx`)

One card in the middle: sign-in, an error, an empty first page. `logo`, `title` (the page's `h1`), `description`,
children, `actions`, `footer`; `align="center"` for a message; `fullPage` outside the app shell. A 404 stays
`PageNotFound`; a list with no rows stays `EmptyState`.

## Tests

`frontend/lib/kitRecord.test.mjs` (markup, empty and copy rules, link looks, both languages),
`tests/e2e/visual/kit-record-layout.spec.ts` (columns at 1440, 1100 and 390) and the pixel baselines.
