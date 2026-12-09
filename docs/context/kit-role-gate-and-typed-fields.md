# UI kit: RoleGate and typed fields (DateField read-back, CountrySelect)

Reference for three kit patterns of the S300 UI audit (P2-07 RoleGate and read-only rendering, P2-09 typed fields).
The canonical code is in `frontend/app/_kit/core` of this repo; Booking, AA-Partner and TripPlanner get byte-identical
copies through the kit sync (root ADR 0016). See them in the kit gallery (admin Settings > UI kit, and the gated
`/kit-gallery` route of the visual job): entries **Role gate** and **Typed fields**.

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
