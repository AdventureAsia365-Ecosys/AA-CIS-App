# UI kit: LegalDocument

The one layout of a legal page (privacy notice, terms, data page) in every app. The canonical code is
`frontend/app/_kit/core/LegalDocument.tsx`; Booking, AA-Partner and TripPlanner get it through the kit sync (root ADR
0016). See it in the kit gallery (admin Platform > UI kit), entry **LegalDocument**.

```tsx
<LegalDocument title="Privacy notice" status="Draft" meta="Draft v0.7 · last updated 12 November 2026"
  notice={<DraftBanner />} intro={<p>…</p>} inBrief={[{ section: "rights", text: "You can ask to see …" }]}>
  <LegalSection id="collect" title="1. What we collect">…</LegalSection>
  <LegalSection id="ai" title="2. AI features"><LegalAiFacts facts={facts} /><p>…</p></LegalSection>
</LegalDocument>
```

- It is server markup: no client code, so it works in a server component, and it is in the `tokens` profile that
  TripPlanner gets.
- **Contents** come from the titled `LegalSection` children. They must be direct children (not in a fragment or in
  another component). From 1024 px a rail stays in view on the left; below it is a folded "On this page" list. A page
  with one titled section has no contents.
- **Section ids are public link targets** (`/terms#ai`). Do not rename one.
- **"In brief"** holds sentences of the page itself, word for word, each linked to its section. The consumer apps test
  this. It never adds a promise.
- **`LegalAiFacts`** shows the AI features. Its data is generated from the AI Use Register (root
  `docs/architecture/ai-use-register.md`, "Public summary"); never type it into a page.
- `title`: leave it out when the page shows its own `h1`. `size="reading"`: 16 px text for a public page. `wide`: the
  text column takes the whole width (a page that is mostly a table). `stickyTop`: the height of a fixed app bar.
- Text column 720 px. Print is black on white without the contents.

Tests: `frontend/lib/kitLegalDocument.test.mjs` and the pixel baselines.
