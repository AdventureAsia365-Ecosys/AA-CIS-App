# UI kit: form hook and settings page (useKitForm, SettingsPage)

Reference for the kit's one form pattern (S300 UI audit P2-05 / M7). `useKitForm` holds the state of a form;
`SettingsPage` and `SettingsSection` are the frame of a settings page with one Save. The canonical code is in
`frontend/app/_kit/core` of this repo; Booking, AA-Partner and TripPlanner get byte-identical copies through the kit sync
(root ADR 0016). See them in the kit gallery (admin Settings > UI kit, and the gated `/kit-gallery` route of the visual
job): entry **Settings page**. First pages: AA-Partner CRM Settings > Team and Settings > Mailbox.

## useKitForm

```tsx
import { Field, Input, SettingsPage, SettingsSection, useKitForm } from "@/app/_kit";

const form = useKitForm({
  initial: { host: view.host },
  validate: (v) => ({ host: v.host.trim() ? undefined : t("hostNeeded") }),
  onSubmit: async (v) => {
    const res = await save(v);
    return res.ok ? { ok: true, message: t("saved") } : { ok: false, errors: { host: t("hostRefused") } };
  },
});

<SettingsPage title="Mail">
  <SettingsSection title="Mail server" form={form}>
    <Field label="Server" required error={form.errors.host}><Input {...form.field("host")} /></Field>
  </SettingsSection>
</SettingsPage>
```

| Option | Meaning |
|---|---|
| `initial` | The saved values (plain JSON-like values). A new `initial` reaches the fields the person has not changed |
| `validate(values)` | The error of each field; pure, it runs on every render |
| `onSubmit(values, saved)` | Sends the values (`saved`: what they differ from, for an API that takes only the changes). `{ ok: true, values?, message? }` or `{ ok: false, errors?, message? }` |
| `isDirty(values, saved)` | What counts as unsaved; any differing field by default |

| Result | Meaning |
|---|---|
| `field(name)`, `check(name)` | The props of an Input / Select / Textarea, and of a Checkbox (the control's `name` is how the focus finds it) |
| `set(name, value)`, `touch(name)` | For a control that is not a native one |
| `errors`, `values`, `dirty`, `submitting`, `message` | What to draw |
| `submit()`, `discard()` | Send; back to the saved values |
| `formProps`, `leaveDialog` | For a form drawn by hand (an invitation with its own button): spread the props on `<form>`, render the dialog in it |

Rules:

- **Errors.** A field is checked when it is left, all of them on submit. A submit with an error sends nothing and focuses
  the first invalid field in page order. The server's refusal of a field shows at that field until it changes;
  `message` is for what belongs to no field. An `onSubmit` that throws or rejects counts as a refusal: the section says
  "Could not save" in the page's language, the typed values stay unsaved, and the other changed forms are still sent.
- **After a save** the sent values are the saved ones, or `values` when given (empty fields for a one-shot form). What was
  typed during the save stays, unsaved.
- **Leaving with unsaved changes asks** (`useLeaveGuard`): a link to another page and Back / Forward (where the browser
  has the Navigation API) with the kit confirm, closing or reloading with the browser's own dialog. Several dirty forms
  ask once. A page opened from code (`router.push`) is not caught.
- **The browser's validation is off** (`noValidate`): the page's `validate` says it in the page's language.

## SettingsPage and SettingsSection

- **One width**: the narrow column of PageFrame (880px). `title` / `description` draw the kit PageHeader; `header` takes
  the app's own heading; leave them out when the frame around it draws one.
- **One Save.** A section with `form` has no button of its own. The footer (Save, Discard) shows while a form on the page
  has unsaved changes. Save checks every changed form first and sends nothing while one has an error; then it sends each
  form on its own, top to bottom, and each section shows its own result. Enter in a one-line field saves too.
- **An action is not a save.** Invite, connect, test and remove keep their own button, in a section without `form`, or in
  the section's `actions`.
- **The footer covers nothing.** It is sticky and takes its own room, so the last field ends above it; a focused control
  or form message under it is scrolled clear, also when the footer grows because its text wraps. An app with a bar fixed to the bottom of a phone screen sets `--kit-bottom-inset` to the
  bar's height in its `globals.css` (CIS: 60px, the BottomNav).
- A read-only session (`useReadOnly`) has no footer and sends nothing: Enter in a field and `submit()` do nothing.

## useUnsavedClose

The same question, in the same words, for an editor that closes inside the page: a modal, a drawer or a panel.

```tsx
const { ifClean, unsavedDialog } = useUnsavedClose(changed, { saving });
const close = () => ifClean(onClose);
// <Drawer open onClose={close} ...> ... <Button onClick={close}>Cancel</Button> ... {unsavedDialog}</Drawer>
```

- **Every way to close goes through `ifClean`**: Escape, the backdrop, the x, Cancel, and opening another record in the
  same editor. After a successful save call `onClose` itself. `unsavedDialog` is drawn once; it also holds the leave
  guard's question, so do not add `useLeaveGuard` beside it.
- **`changed` means different from what was opened or last saved**, not "touched": a value put back closes at once. In the
  CIS admin `lib/draftChanged.ts` compares two drafts (spaces around a text and the order of picks do not count).
- **Nothing is asked** while a save runs (`saving`) or while the editor is closed (`open: false`, for an editor that stays
  mounted).
- The question takes the focus on "Stay on this page" and gives it back. Enter and Escape there both stay.
- An editor whose only input is one pick, a filter or a search does not need it.
- In the CIS admin, an editor whose text lives in its parts (table rows, tabs, a form in a drawer) collects them with
  `app/admin/_components/useUnsavedParts.ts` and asks once for all.

## Checks

- `frontend/lib/kitForm.test.mjs`, `frontend/lib/unsavedClose.test.mjs`: the pure rules and the server render. The second
  also scans the CIS admin: a file with a dialog and a typed field uses `useUnsavedClose` or is listed with the reason.
- `tests/e2e/visual/kit-settings.spec.ts`: focus, the footer, the leave guard, 1440 and 390.
- `tests/e2e/admin-routes/unsaved-close.spec.ts`: the CIS admin editors that use `useUnsavedClose`.
- The pixel baselines of the entry and its `settings-invalid` state ([kit pixel baselines](kit-pixel-baselines.md)).
