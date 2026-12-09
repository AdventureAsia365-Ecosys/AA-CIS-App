# UI kit: NeedsYouNow and KpiTile v2 (Today patterns)

Reference for the two kit patterns that a **Today** page is built from (the "Today inbox" decision for staff
landing pages). The canonical code is in `frontend/app/_kit/core` of this repo; Booking, AA-Partner and
TripPlanner get byte-identical copies through the kit sync (root ADR 0016). See them in every state in the kit
gallery (admin Settings > UI kit, and the gated `/kit-gallery` route of the visual job): entries **Needs you now**
and **KPI tiles v2**.

## NeedsYouNow

A card at the top of a Today page. It answers one question: *what is waiting on me, and what do I do first?*

```tsx
import { NeedsYouNow } from "@/app/_kit";

<NeedsYouNow
  rows={data?.rows}                       // undefined while loading
  now={Date.parse(data?.generated_at)}    // when the counts were taken
  sources={[{ id: "cis", label: "CIS", state: "ok", checkedAt: data?.generated_at }]}
  nextJob={{ label: "Content has 25 tasks waiting", href: "/admin/supply-content" }}
  actions={<RefreshButton />}
/>
```

### Rows

Two kinds of row, both from the app's open-items summary (the My work summary grown into the `open_items.v1`
shape). The owning app counts; the kit never recounts, refilters or merges.

| Kind | What it is | Shows | Action |
|---|---|---|---|
| `item` | One named object waiting on the viewer (a tour, a bill, an agency) | type and title; due chip, age ("waiting 3 d"), reason | one link (`action.label`, `action.href`) |
| `queue` | A whole backlog as one row (312 tours without a cover) | count pill, name, "312 waiting · oldest 9 d", due chip | one link (`actionLabel`, default "Open"; point it at the list or at the oldest item) |

A queue with `available: false` (its table is not there yet) says "Not available yet"; it never shows 0.

### Bands

Rows are drawn in six bands, in this order. Inside a band: the earliest due first, then the oldest first; ties
keep the server's order.

| Band | Colour | In the total |
|---|---|---|
| Late | red | yes |
| Due today | amber | yes |
| Decide (`decide`) | purple | yes: approvals and decisions the viewer may give |
| Do (`do`) | blue | yes: work the viewer does |
| Waiting | blue | yes (a queue can opt out with `countsTowardTotal: false`); an app that does not split decide / do |
| Keep an eye on (`watch`) | grey | never |

An unknown band from a newer server reads as Waiting, so no row is hidden. A band heading shows the items the band
stands for (the sum of its rows' counts: a queue row of 312 adds 312). A band shows `perBand` rows (default 5)
and folds the rest behind "Show N more". Queues with nothing waiting fold into one line at the end ("Nothing waiting
in N queues"), which opens to list them.

### Sources and the "all clear" rule

`sources` lists every place the rows were read from: the app itself, and later another app's count (counts only,
never money or names). Each source is a chip with the time it answered ("CIS · checked 14:04"). A failed source
keeps its last rows and says "could not refresh, last checked 13:40", with a Retry button named after it.

- The header total is a floor while a source is missing: "At least 321 waiting on you", and the badge shows `321+`.
- A zero is **All clear** only when every source answered. With a source missing, a zero reads "Nothing from the
  sources that answered; Booking did not answer." and the body says it is not an all clear yet.
- With no `sources`, the page itself is the one source and has answered.
- A zero with rows still shown (watch rows, or queues with `countsTowardTotal: false`) is not an all clear either: it
  reads "Nothing counted is waiting on you. The rows below are shown but not in the total."

### Loading and layout shift

While `rows` is `undefined` the card shows a skeleton of `reserveRows` rows (default 4) at the real row height
(56 px). The loaded body keeps at least that height, so content under the card does not jump when the rows arrive
(the CLS < 0.1 target). Every row has the same fixed height; long titles end in an ellipsis.

### Empty state

When nothing waits, the card points at the next useful job (`nextJob`), for example "Next: Content has 25 tasks
waiting". Show it on both the all-clear and the not-yet-confirmed state.

### Headings and accessibility

The card's heading is an `h2` and each band an `h3`. When the card sits under an existing `h2` section of the page,
pass `headingLevel={3}` (bands become `h4`). Each row action's accessible name names its row ("Open: Tours without a
cover photo"), so a screen reader's links list tells the rows apart; the visible label is its title when cut.

### Due dates

A due instant is itself. A calendar day (`"2026-12-09"`) is due at the end of that day in the viewer's time zone,
the zone every other time on the row is shown in; the sort and the due chip use the same rule (`dueInstant`). Today
pages load their rows in the browser (`rows` undefined on the server), so server and client never disagree.

### Links

The kit core imports no router. By default a link is a plain `<a href>`. Set the app's router link once with
`<KitLinkProvider component={NextLink}>` near the root (client navigation and prefetch); a single block can pass its
own with `linkAs`.

### Rules for pages

- One action per row, and it opens the owning page. Never approve, pay or send from the row itself: approvals go
  through the drawer with the change diff, and an irreversible action through the confirm dialog.
- Count with the same `WHERE` as the list page the row opens (the My work parity rule), so the two numbers match.
- Read "late" and "due" windows from settings, never from constants in the page.
- No money and no customer or agency names in a cross-app row.

## KpiTile v2

Every v1 call site keeps working and keeps its structure: all additions are optional. The one visible change for a
v1 call site is the number format: a number `value` is now grouped ("1234" becomes "1,234") with at most 2 decimals.
A string or node value is drawn as given.

| Prop | What it does |
|---|---|
| `value` (number) | Written with digit grouping in the UI language ("4,859"; Vietnamese "4.859"). `decimals` caps the decimals (default 2); `unit` follows the number ("%", "d", "USD"). A string or node is drawn as given. |
| `href` | The tile opens the list its number counts. The `info` text becomes the link's description (`aria-describedby` on a hidden node, read by screen readers) and its title (no InfoTip button inside a link). |
| `delta` | `{ value, label?, good?: "up" \| "down" \| "none", percent? }`: an arrow, the signed change, the direction in words for screen readers. Green when it moved the good way, red the bad way, grey when flat or `good: "none"`. |
| `target` | `{ value, editHref? }`: "Target 5,000 · 97% of target" with a thin bar. The app reads the target from its settings; "Edit target" appears only when the app passes `editHref` (for a person allowed to change the setting). The edit link sits outside the tile link. |
| `trend` | Sparkline points, oldest first, drawn by the kit Sparkline (first chart slot; the drawing is hidden from screen readers and a hidden sentence says the trend). `null` keeps the room while loading; fewer than two points draw nothing. |
| `reserveHint` | Keeps the line under the value in every state, empty when there is nothing to say. Set it when the hint, or the "not enough data" words, only arrive with the data. |
| `notEnoughData` | `true` or a sentence: the value is "—" and the tile says "Not enough data yet" (or the sentence). Use it instead of a 0 that is not a real zero, for example a margin before any supplier cost exists. |
| `tone` | The tile's tone (visual refresh v2): the 3px edge on top and the tint of the `icon` tile. Default `valueTone`, else the accent. See [visual refresh v2](kit-visual-refresh.md). |

No layout shift when the value arrives: the line under the value (hint, delta) is drawn in both states or in
neither. It is there when the tile has a `hint` (shown as given while loading, as in v1), a `delta` (a skeleton bar
until the number comes) or `reserveHint`. A hintless v1 tile has no such line, loading or loaded. The sparkline keeps
its room while `trend` is `null`.

## Tests

- Unit: `frontend/lib/kitNeedsYouNow.test.mjs` (rules, totals and trust, due and age, rendering, KpiTile v2, link
  provider, Vietnamese catalogue).
- Visual: `tests/e2e/visual/needs-you-now.spec.ts` on the kit gallery at 1440 and 390 px (skeleton height equals
  the reserved room, fixed row height, no sideways scroll, Retry, keyboard toggle, no nested links), with screenshots
  in the visual job artifact.
