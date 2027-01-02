# UI kit: the app shell

The kit draws the shell of the staff and agency apps; an app passes its menu, brand and texts as data. The canonical code
is in `frontend/app/_kit/core` of this repo; Booking and AA-Partner get byte-identical copies through the kit sync (root
ADR 0016). See it in the kit gallery (admin Platform > UI kit), entries **Side navigation**, **App shell**, **Top bar
(phone)** and **Bottom bar (phone)**.

**Status:** `ShellFrame` is in use in all four apps. `AppShell` and its parts (`SideNav`, `ShellTopbar`, `BottomBar`) are
in use in the **CIS admin** (`app/_kit/AdminShell.tsx`, its data in `app/_kit/useAdminShell.tsx`, the worked example) and in
Booking; the agency app still renders its own sidebar, top bar and bottom bar.

## AppShell (`core/AppShell.tsx`)

`AppShell` is the `ShellFrame` with the three parts in their slots. Use it, not the parts.

```tsx
<KitLinkProvider component={Link}>
  <AppShell
    appName="CIS admin"
    main="page"
    navScope="cis-admin"
    brand={brand} sections={sections} activeId="review"
    crumb={{ section: t("catalogue"), page: t("review") }}
    searchLabel={t("searchPlaceholder")}
    tools={<NotificationsBell />}
    theme={themeStore} density={densityStore}
    account={{ name, detail: role, initials: "M", actions: [
      { id: "settings", label: t("settings"), icon: <Settings size={15} />, href: "/admin/settings" },
      { id: "sign-out", label: t("signOut"), icon: <LogOut size={15} />, onSelect: signOut },
    ] }}
    bottomItems={[{ id: "review", href: "/admin/review", label: t("review"), icon: <Check size={20} />, count: 12 }]}
    palette={(c) => <AdminPalette open={c.paletteOpen} onClose={c.closePalette} />}
  >
```

It takes the props of `ShellFrame` (the palette, banner and footer slots, `drawerBelow`, `scroll`, `main`), of `SideNav` and
of `ShellTopbar` below, with these names of its own:

| Prop | What it does |
|---|---|
| `appName` | The product's name in the browser tab. Required. |
| `sidebarTop`, `sidebarFoot`, `navLabel` | `top`, `foot` and `label` of the SideNav. |
| `bottomItems` | The phone's bottom bar. Without them there is none. Give an item the id it has in the sidebar: `activeId` marks both. |
| `testIds` | One object for the parts: `side`, `nav`, `collapse`, `bar`, `menu`, `crumb`, `search`, `theme`, `account`, `bottom`. |

An app that needs something no other app has uses a slot, not a new prop.

## ShellTopbar (`core/ShellTopbar.tsx`, `core/AccountMenu.tsx`, `core/appShell.ts`)

| Prop | What it does |
|---|---|
| `crumb` | "section / page"; a phone shows the page only. null outside the menu. |
| `searchLabel` | The words in the search box, which opens the palette; the Ctrl K hint shows from 1200 px. Pass `palette` too. Without it there is no search. |
| `tools` | The app's own buttons (apps menu, assistant, bell), between the switches and the account. |
| `theme`, `density` | The app's `createThemeStore` and `createDensityStore` store. Without `density` there is no such switch; it hides below 1024 px. |
| `langSwitch` | false when the app sets the language elsewhere. |
| `phoneSwitches` | `"bar"` (default), or `"account"`: below 768 px the language and theme switches are in the account menu, and the page name has their room in the bar. |
| `account` | `name` ("" shows a placeholder while it loads), `detail`, `initials`, `actions`, `extra`. |

An **action** is a link (`href`, with `open` as on a sidebar item) or something the app runs (`onSelect`). Signing out is
the app's own code. Only actions are in the menu (`role="menu"`); what is not one, such as a language form or legal links,
goes in `extra`.

Keys: opening the menu moves the focus to its first action; the arrow keys, Home and End move; Esc and a pick give the
focus back to the button; Tab goes on to the phone's switches and to `extra`, then out, which closes the menu. In the theme
switch the arrow keys choose the theme.

## BottomBar (`core/BottomBar.tsx`)

Below 768 px: a few sidebar items with a 20 px icon, and a Menu button that opens the drawer. While it is on the page,
`--kit-bottom-inset` is 60 px on a phone, which SettingsPage and Combobox read. The app removes its own rule when it adopts
the bar. The page still needs its own room at the bottom.

## SideNav (`core/SideNav.tsx`, `core/sideNav.ts`)

```tsx
<KitLinkProvider component={Link}>
  <ShellFrame
    drawerBelow={768}
    sidebar={
      <SideNav
        navScope="cis-admin"
        brand={{ href: "/admin/work", name: "Adventure Asia", detail: "CIS admin", label: "Adventure Asia CIS admin, go to My work" }}
        sections={[
          { id: "home", label: null, items: [{ id: "work", href: "/admin/work", label: t("work"), icon: <House size={16} /> }] },
          { id: "catalogue", label: t("catalogue"), items: [
            { id: "review", href: "/admin/review", label: t("review"), icon: <Check size={16} />, count: 12, countLabel: t("waiting", "12") },
          ] },
        ]}
        activeId="review"
      />
    }
  >
```

**The app hands over finished data.** Labels are translated, sections hold only what this person may open, and the app
picks the one `activeId` by its own rule (the longest match in CIS, `?tab=` in Booking). Core knows no route, role, session
or router.

| Prop | What it does |
|---|---|
| `brand` | The logo link: `name` and `detail` are the two lines. `label` is the link's accessible name and starts with both. |
| `sections` | See below. A section `id` is stable and independent of the language, because the stored fold state uses it: `navGroupId(<English label>)` keeps what people have folded today. |
| `activeId` | One item, or null. Its section is open on arrival. |
| `navScope` | The app's fold state (`cis-admin`, `booking`, `agency`). |
| `top`, `foot` | Slots for what one app has: under the brand (an agency card), above Collapse (a staff card). A part the icon rail has no room for carries `data-kit-nav="label"`. |
| `drawerBelow` | The same value as the ShellFrame's: 768 (default) or 900. |
| `forceRail` | Always the icon rail up to 1199 px. Collapse and `[` are off there, so the stored choice does not change unseen. |
| `label` | Names the sidebar and its menu. Only for a page with two of them. |
| `testIds`, `sideProps` | The app's existing test ids and `data-*` hooks. |

### Sections and items

| Field | What it does |
|---|---|
| section `label` | null draws no title and never folds (a one-item group named like its item). |
| section `atBottom` | Last, pushed to the bottom under a line (Settings). It scrolls with the list. |
| item `open` | `page` (default): the app's own link. `app`: a full load in this tab, for another app's page. `tab`: a new tab, and the name says so. The last two show an arrow. |
| item `count` | Work waiting: a gold pill, a mark on the icon in the rail, added up on the folded section. 0 and null show nothing; above 99 it reads "99+". |
| item `countLabel` | The number in words, number first ("12 waiting"). It follows the label in the accessible name. Without it the number itself does. |
| item `trailing` | A quiet number or a state icon after the label, in place of the arrow. It is not read out: name a number with `countLabel`, a state in the label. |

Use `count` for work to do and `trailing` for a size ("312 tours").

### Rules

- **Use `phoneSwitches="account"`** when a page name is longer than two short words. With one tool of 36 px about 170 px are
  left for it at 390 px, and about 60 px with the switches in the bar. More tools take their width from it.
- **The crumb's section, the search box and the account name leave a phone** in CSS, so the server's HTML is right there.
- **Set `KitLinkProvider` around the shell**, not only around the page. Without it every menu link is a full page load.
- **The SideNav is the only child of the `sidebar` slot**: the ShellFrame paints that child.
- **The rail keys on `<html data-sidebar>`**, which each app's layout script sets before the first paint. Do not key CSS on
  `data-collapsed`: it is a hook for the browser tests.
- A followed link closes the phone drawer, and the drawer has a close button.
- `[` folds the sidebar and stands in the `?` list. It is off where there is nothing to fold.
- The widths (236, rail 68, drawer 264) and breakpoints are layout constants of the kit, not settings.

## KitLink

`KitLinkProps` takes `onClick` (it runs beside the navigation), `role` (a link in a menu) and any `data-*`. An app's own link
component must pass them on; `next/link` does.

## A list that must not fold

A section with a title folds; one without has no title and no name for a screen reader. A short list that must stay in view
with its title (the Apps of CIS, `app/_kit/SidebarApps.tsx`) goes in `sidebarFoot`: `role="group"` named by its title,
rows with `data-kit-nav="row"`, what the rail hides with `data-kit-nav="label"`. It is pinned above Collapse, so it takes
its height from the menu.

## Tests

- `frontend/lib/kitAppShell.test.mjs`: the data rules, the names, the markup and the CSS keys.
- `tests/e2e/visual/kit-side-nav.spec.ts`: the gallery entry in a browser, 1440 and 390, with axe.
- `tests/e2e/visual/kit-app-shell.spec.ts`: the account menu's keys and focus, what the width changes, and the phone's switches.
- `tests/e2e/admin-routes/shell.spec.ts`: the CIS shell itself on the built admin with the stub API, with every page name at 390 px.
- Pixel baselines: entries `side-nav`, `app-shell`, `phone-bar`, `bottom-bar`, states `side-nav-rail`, `account-menu-open`,
  `phone-account-menu-open` (`kit-pixel-baselines.md`).
