# UI kit: RoleGate and typed fields (dates, countries, numbers, search, pickers by name)

Reference for the RoleGate and the typed fields of the S300 UI audit (P2-07 RoleGate and read-only rendering, P2-09 and
P2-10 typed fields).
The canonical code is in `frontend/app/_kit/core` of this repo; Booking, AA-Partner and TripPlanner get byte-identical
copies through the kit sync (root ADR 0016). See them in the kit gallery (admin Settings > UI kit, and the gated
`/kit-gallery` route of the visual job): entries **Role gate**,
**Typed fields**, **Number, percentage, day of the year and search fields**, **Tour picker** and **List of tours**.

## RoleGate

One way to say "only <role> can …" in every app. Before it the CRM said "owner only" five different ways and the
Content studio showed every write button to a viewer, who then got a refusal code back.

> **Security: RoleGate is a display rule only, never an access decision.** It hides and disables controls so that a
> person is not invited to do what the server will refuse. The API stays the authority: it must refuse every write
> (and every read) the role does not allow, whatever the page renders. A `need="see"` gate hides content; it does not
> protect it, so content a role may not see must not be fetched for that role at all.

```tsx
import { RoleGate, WriteOnly } from "@/app/_kit";

// Readable, not changeable: the values stay visible, the fields are disabled, Save is hidden.
<RoleGate allowed={me.role === "owner"} role="the agency owner" holder={owner?.name}
  action={{ href: `mailto:${owner?.email}` }}>
  <TravelSettingsForm />                      {/* its Save button sits inside <WriteOnly> */}
</RoleGate>

// Not readable: a locked panel in place of the content.
<RoleGate allowed={me.role === "owner"} need="see" role="the agency owner"
  action={{ label: "Open the summary", href: "/settings" }}>
  <AccessLog />
</RoleGate>
```

| Prop | Meaning |
|---|---|
| `allowed` | `true` when the signed-in role may do it; `null` / `undefined` while the role is not known yet |
| `need` | `"change"` (default): readable, not changeable. `"see"`: not readable |
| `role` | Who may do it, in the reader's words and language ("the agency owner", "an owner or editor") |
| `holder` | The person who holds that role today, when the app knows; named in the note |
| `action` | One way forward: `{ href }` (a link) or `{ onClick }` (a request form); `label` defaults to "Ask <holder>" or "Ask the owner" |
| `fields` | `"disabled"` (default) disables every field; `"live"` keeps them usable (filters) and only hides `WriteOnly` |

What it renders:

| State | Shows |
|---|---|
| `allowed` true | The content as it is |
| `need="change"`, not allowed | One lock note (icon, "Only the agency owner can change this. You can read it.", who holds the role, the action), then the content in a native `<fieldset disabled>` and a `ReadOnlyProvider`, so `<WriteOnly>` controls are gone |
| `need="see"`, not allowed | A centred locked panel (icon, "Only the agency owner can see this.", who holds the role, the action) |
| role not known yet | `change`: the content read-only, no note (no write button flashes). `see`: nothing (the page shows its own loading state) |

`RoleLockNote` is the note on its own, for a page that draws its own read-only view.

With `need="change"` the gate keeps one element tree in every state (its wrapper, the read-only provider and a
fieldset that is disabled only when locked), so the content is not remounted when the role answer arrives: effects do
not run twice and text typed meanwhile stays. An open gate keeps the app's own read-only hint (a read-only session stays
read-only).

## DateField read-back

The kit `DateField` (`YYYY-MM-DD` value, kit day format on screen, day-first typing) now:

- reads a typed day back in words under the box while the person types ("Reads as Tue, 3 Nov 2026"), or says why the
  text is not a day. The line is announced politely and joined to the box's `aria-describedby`; it goes on blur or
  Enter. The rule is `dateReadBack(draft, lang, min, max)`;
- keeps the calendar button at the box's edge (the box grows to its wrapper; set the field width on `wrapperStyle`);
- takes the kit control look, states and Field aria by default, like `Input` (`size="sm"` for 36 px). A Tailwind app
  passes `className` and keeps its own look.

Lint rule 16 `no-native-date-input` (staged, `DATE_FIELD_RULES`) refuses `type="date"` in page code. CIS turns it on
with no use left; each consumer turns it on in its adoption PR with its remaining uses frozen in
`eslint-suppressions.json` (the count only shrinks).

## CountrySelect

The one country picker. The value is the ISO 3166-1 alpha-2 code ("VN"); options show names in the UI language (the
browser's `Intl.DisplayNames`), sorted by name.

```tsx
import { CountrySelect, Field } from "@/app/_kit";

<Field label="Nationality"><CountrySelect value={c} onChange={(e) => setC(e.target.value)} /></Field>
<CountrySelect value={d} onChange={…} allowed={settings.destinations} />        // only what this field accepts
<CountrySelect value={f} onChange={…} placeholder="All countries" />             // a filter
```

- Every country, or only `allowed`: a list from the app's own settings or API, never a literal array in a page.
- A stored value the field does not offer stays as a last, disabled option ("Japan (not offered here)", or
  "VNM (not a country code)" for an old free-text value). Nothing is relabelled silently.
- A stored value written another way ("vn", " VN ") selects its country: the select is handed the canonical code, so an
  uncontrolled form submits "VN" instead of the empty placeholder.
- The pure rules are in `core/country.ts` (`countryChoices`, `countryName`, `countryCode`, `COUNTRY_CODES`).

## NumberStepper

A number in a text box with minus and plus buttons. Pure rules: `core/numberFields.ts` (`parseNumberText`, `stepValue`).

```tsx
import { Field, NumberStepper, parseNumberText } from "@/app/_kit";

<Field label="Free cancellation" hint="Before the trip starts.">
  <NumberStepper value={days} onChange={setDays} min={limits.min} max={limits.max} unit="days" />
</Field>
```

| Prop | Meaning |
|---|---|
| `value`, `onChange(value)` | The text in the box, `""` when empty. A page swaps `<Input>` without touching its state |
| `min`, `max` | Inclusive limits, a number or a decimal string; unset means no limit. From the page's settings or API |
| `step` | What one press adds or takes away, above 0 (default 1) |
| `decimals` | Digits accepted after the point (default 0) |
| `unit` | Text after the box ("days") |
| `wrapperStyle`, `wrapperClassName` | The row of box, unit and buttons. `style` and every other `Input` prop go to the box |

- What is typed is passed up as typed. Text that is no number, has too many decimals or is out of range is marked
  invalid and is **never clamped or rounded**. A step does stay inside the limits: it lands on the limit it would pass.
- The arithmetic is exact in decimals (0.1 + 0.2 is "0.3"), also for numbers a float cannot hold.
- The decimal mark is a point in both languages. "12,5" is marked invalid, because "1,000" could be read two ways.

**Do** check the value with `parseNumberText(value, { min, max, decimals })` before saving and send its `value`.
**Do** say the range in the Field's hint. **Don't** write a policy limit in the page: `min` and `max` come from the API.
**Don't** treat `onChange` as "valid": it also carries text that is marked invalid.

Accessibility: role `spinbutton` with its value and limits; named by the Field's label alone; the hint, the unit and the
reason a value is not accepted are its description. ArrowUp and ArrowDown step. The buttons are named "Increase
<label>" and "Decrease <label>", are not Tab stops (the arrow keys do the same) and leave the focus where it is.

## PercentField

A `NumberStepper` with the unit "%" and two decimals.

```tsx
<Field label="Deposit"><PercentField value={percent} onChange={setPercent} min={0} max={limits.maxPercent} /></Field>
```

Props: those of `NumberStepper` without `unit`; `decimals` defaults to 2.

**The value is the percentage as typed**: "12.5" means 12.5 %, never 0.125. **Do** convert in the page when the API
stores a fraction or basis points. **Don't** pass a fraction in. It sets no limits of its own: pass `min` and `max`.

Accessibility: as `NumberStepper`; "%" is part of the description.

## MonthDayField

A day of the year without a year (a season start, a yearly cut-off): a month select and a day select.

```tsx
<Field label="High season starts"><MonthDayField value={start} onChange={setStart} /></Field>
```

| Prop | Meaning |
|---|---|
| `value`, `onChange(value)` | `"MM-DD"`, or `""` when empty |
| `size`, `disabled`, `invalid`, `aria-describedby`, `aria-required` | Reach both selects |
| `name` | A hidden input holds the page's value for a native form |
| `id`, `style`, `className`, `data-*`, `aria-label` | Go to the group around the selects |

- The day list has the chosen month's days. 29 February can be chosen; the page decides what it means in a common year.
- `onChange` fires only when both parts are chosen or both are cleared. A month that has no such day clears the day.
- A stored value that is no day ("02-30") stays visible as "02-30 (not a day)" and is marked invalid.

**Don't** forget that with one part chosen **the page still holds its old value**: the empty part is marked invalid, and
a Save at that moment sends the old value. **Do** use `DateField` for a day with a year.

Accessibility: a group named by the Field's label, with the selects "Month" and "Day". Month names come from the browser
in the UI language, after hydration (numbers before, like `CountrySelect`).

## SearchField

A search box with an icon and a clear button.

```tsx
<SearchField aria-label="Search suppliers" value={q} onChange={setQ} />                    // filter loaded rows
<SearchField aria-label="Search tours" value={q} onChange={setQ} onSearch={loadTours} />   // ask the API
```

| Prop | Meaning |
|---|---|
| `value`, `onChange(value)` | The text; fires on every key |
| `onSearch(term)` | Fires when typing pauses, and at once on Enter and on clear |
| `debounceMs` | That pause (default 300 ms) |
| `wrapperStyle`, `wrapperClassName` | The box with its icon and button. Every other `Input` prop goes to the box |

**Do** keep `FilterBar`'s own search on list pages (it lives in the URL). **Do** drop late answers in the page: the field
debounces, it does not cancel requests. **Don't** use a placeholder as the only name.

Accessibility: a native search input; the clear button is named "Clear search" and gives the focus back to the box.
Escape clears the text and stops there, so a Drawer around it stays open; on an empty box Escape goes through. A kit
`Modal` hears Escape first and closes.

## Combobox

Pick one thing by typing its name; the page's own search fills the list. Pure rules: `core/combobox.ts`.

```tsx
<Field label="Supplier">
  <Combobox value={supplier} onChange={setSupplier} search={findSuppliers} getKey={(s) => s.id} getLabel={(s) => s.name} />
</Field>
```

| Prop | Meaning |
|---|---|
| `value`, `onChange(value)` | The picked option, or `null`. Changing the text after a pick sends `null` |
| `search(term, signal)` | Returns the options. Pass `signal` to the fetch (`apiGet(path, { signal })`); an older answer is dropped either way |
| `getKey`, `getLabel`, `renderOption` | The option's key, its text in the box, and its row (phrasing content only; the label by default) |
| `minChars` | Letters needed before a search (default 0: an empty box lists the first options) |
| `debounceMs` | The pause before a search (default 300 ms) |
| `maxLength` | The most letters the box takes and a search sends: the API's own limit |
| `disabled`, `placeholder`, `invalid`, `size`, `id`, `aria-*`, `ref` | Reach the box |
| `testIds` | `{ box, list, status, option }` |
| `wrapperStyle`, `wrapperClassName` | The box with its list (width) |

- The list opens on typing, on a press in the box and with the arrow keys, not on focus alone. It lies over the page, at
  most 320 px or half the screen high, and opens above the box when the room under it is too small.
- Too few letters, searching, no result and a failed search with Retry are said inside the list.

**Do** act on `value`, never on the text. **Do** use `Select` for a short list that is already loaded. **Don't** put it in a
kit `Modal` yet: the Modal hears Escape first and closes with the list still open. A `Drawer` is fine.

Accessibility: an ARIA 1.2 combobox with a listbox, named by its Field. The arrows wrap, Enter picks (or retries a failed
search) and never sends the form while the list is open, Escape closes the list and stops there. Keys of an input method
(Vietnamese, Japanese) are left alone. The state of the search is announced politely.

## TourPicker

A `Combobox` over tours, with one look in every app. The app gives the search and the words; the kit calls no API.

```tsx
import { TOUR_SEARCH } from "../../_components/tourSearch";   // CIS admin: active tours by name, length or code

<Field label="Tour"><TourPicker {...TOUR_SEARCH} value={tour} onChange={setTour} /></Field>
```

`TourOption`: `id`, `title`, and when the app has them `country`, `length` ("5 days"), `fromPrice` (`{ amount, currency }`),
`badge` (`{ tone, label }`) and `note`. A field that is left out draws nothing; a missing price is never "0". An app's own
fields may travel with the option (`TourPicker<MyTour>`).

**Don't** pass `note` (a supplier name) on an agency page, and never a quality score. **Don't** ask anybody to type or paste a
tour id: `lib/noUuidInputs.test.mjs` refuses it.

## TourListPicker

Several tours, each found by name: a `TourPicker` that is empty again after a pick, then the count and one chip per tour. A
press on a chip takes its tour off the list, and the focus goes to the neighbour (to the box after the last one).

```tsx
<Field label="Tours" error={tooMany}>
  <TourListPicker {...TOUR_SEARCH} tours={tours} onAdd={(tour) => add(tour)} onRemove={(id) => remove(id)} />
</Field>
```

- The page owns the list and its order: `tours` is `{ id, title }[]`. A pick of a tour already on it changes nothing.
- The kit has no limit on the count. The page says "too many" with the Field's `error`.
- `testIds` takes `chips` beside the parts of the Combobox. A long list of chips scrolls inside itself.

**In the CIS admin** a page that keeps ids as text uses `admin/_components/TourIdList.tsx`. It reads the names of stored ids
from `GET /admin/tour-options` (any status; UUIDs only, 40 a call, because the web ACL refuses a query string over 2,048
bytes) and shows the id when there is no name. Choose the search by the id the page stores: `TOUR_SEARCH` gives the tour id (batches), `TOUR_KEY_SEARCH` the catalogue key
`raw_tours.source_key` (AA content, which the CRM matches on). The two differ for a tour that has a source group.
