# UI kit: Tabs v2, Callout, PageHeader v2 and PageNotFound

Reference for the kit's navigation and notice patterns. The canonical code is in `frontend/app/_kit/core` of this repo;
Booking, AA-Partner and TripPlanner get byte-identical copies through the kit sync (root ADR 0016). See every state in
the kit gallery (admin Platform > UI kit, and the gated `/kit-gallery` route of the visual job): entries **Tabs v2**,
**Callout**, **PageHeader v2** and **Page not found**.

## Tabs v2 (`core/Tabs.tsx`, `core/tabsUrl.ts`)

Three looks: `track` (default, the grey track), `underline` (under a detail page header) and `links` (sections that
are pages of their own). Two opt-in additions; a strip without them renders the same markup as before.

```tsx
import { Tabs } from "@/app/_kit";

// The open tab survives a reload, Back and a shared link (?tab=validity).
<Tabs tabs={TABS} active={tab} onChange={setTab} urlParam="tab" />

// Seven sections on a narrow page: four show, the rest sit behind "More".
<Tabs variant="underline" tabs={SECTIONS} active={tab} onChange={setTab} overflowAfter={4} ariaLabel="Trip case sections" />

// Sections that are routes: a <nav> of links, the current one with aria-current="page".
<Tabs variant="links" ariaLabel="Place pages" active="cards"
  tabs={[{ key: "places", label: "Places", href: "/admin/places" }, { key: "cards", label: "Place cards", href: "/admin/places/cards" }]} />
```

| Prop | What it does |
|---|---|
| `urlParam` | track / underline. On mount the strip reads `?<param>=` and calls `onChange` with the key it names (an unknown or disabled key is ignored). After the first change it writes the param with `history.replaceState` (no new history entry; other params, the path and the hash are kept). A page that opened on its default tab keeps a clean address until the user picks a tab. |
| `overflowAfter` | Show this many tabs; the rest go behind a "More" button after the strip (a disclosure list, not a tab). The button reads "More: <label>" and looks selected while the active tab is behind it. Escape, an outside click, a pick, a resize, a scroll that moves the button or the focus leaving the button and the list (Tab out) closes it; the arrow keys move through it only while the focus is in the button or the list (no page-wide key handler). A limit that would hide a single tab hides none. |
| `variant="links"` | Each tab needs `href`. The links render through the app's `KitLinkProvider` (next/link in CIS), or `linkAs`. `onChange` is optional. No tab roles: Tab moves through the links. |

Accessibility: the tablist keeps only tabs (the "More" button sits beside it, so axe `aria-required-children` stays
clean), one tab stop with arrow-key roving as before, `aria-current="page"` on the current link.

First pages: CIS Places and Photos (`urlParam="tab"`). Booking `SavedTabs` and the AA-Partner `FilterTabs` fold into
`Tabs` after the kit sync reaches those repos.

## Callout (`core/Callout.tsx`)

The one in-page notice. Not for a failed card read (`LoadError`, with Retry) or a whole route (`RouteError`).

```tsx
<Callout tone="danger" role="alert" onDismiss={() => setError(null)}>{error}</Callout>
<Callout tone="warning" title="Held by policy" actions={<Button size="sm">Open the rule</Button>}>Two stops need a review.</Callout>
<Callout>Imports run every night at 02:00.</Callout>
```

| Prop | Values |
|---|---|
| `tone` | `info` (default), `success`, `warning`, `danger`, `neutral`, `accent`: the kit tone colours (Badge `TONE`), both themes. |
| `role` | `note` (default, read in place), `status` (announced politely: a save result), `alert` (interrupts: an error that just happened). Use `alert` only for a notice that appears after an action or a failed read. |
| `title`, `actions`, `onDismiss` | A bold first line; one or two kit buttons or links; a close button named "Dismiss". |

First pages: the error notice of CIS Places and Photos (was a hand-built danger Section with a Dismiss link).

## PageHeader v2 (`core/primitives.tsx`, `core/PageHeaderParts.tsx`)

The page name comes from the app's information architecture, so the nav, the top bar crumb and the `h1` say the same
words (S300 audit K-7 / X-5).

- The app shell wraps every page in `PageIaProvider` with the current route's nav label and group in the UI language
  (CIS: `app/_kit/AdminShell.tsx` from `lib/adminIa.ts` through `adminNav.pageTitle` / `pageSection`).
- A `PageHeader` without `title` shows that label; the browser tab's section is the nav group. An explicit `title`
  still wins (a detail page shows the item's name).
- `back={{ href, label }}` puts "Back to <label>" above the title of a detail page, instead of an in-page crumb
  trail. `breadcrumbs` still works for the pages that keep one.

```tsx
<PageHeader description="The places each tour stops at, by country." />          // h1 = the nav label
<PageHeader title={tour.title} back={{ href: "/admin/supply-content", label: ia?.title ?? "Supply copy" }} />
```

The product name is one constant per app (CIS: `frontend/lib/productName.ts`, "CIS admin"): the browser tab, the
sign-in title and the sidebar brand line read it.

First pages: CIS AA Catalogue batch 4 (Places, Place cards, Photos, Facts, Reference prices, Supply copy and its detail,
AA content, SEO Intelligence, Catalogue settings). `lib/kitNavPatterns.test.mjs` fails if one of them passes a
`title` or a crumb trail again.

## PageNotFound (`core/PageNotFound.tsx`)

The 404 page of every app: one `h1` ("Page not found"), one sentence, the start page and an optional way back.

```tsx
// app/not-found.tsx
export default function NotFound() {
  return <PageNotFound homeHref="/" frame />;
}
```

`message` replaces the sentence ("This tour does not exist or was removed."), `back` adds a link to a list, `frame`
wraps it in the kit `PageFrame`. First page: CIS `app/not-found.tsx`. Booking's 404 adopts it after the kit sync.
