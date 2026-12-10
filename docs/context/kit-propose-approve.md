# UI kit: propose and approve (ProposeDrawer, PendingBand)

Reference for the kit's one maker-checker style (S300 UI audit P2-08, Booking pricing batch B5 pattern P1, decision
D4 of S309). A change that a second person must approve is proposed in a `ProposeDrawer` and waits in a `PendingBand`
on top of its section until someone decides it. The canonical code is in `frontend/app/_kit/core` of this repo; Booking,
AA-Partner and TripPlanner get byte-identical copies through the kit sync (root ADR 0016). See both in the kit gallery
(admin Settings > UI kit, and the gated `/kit-gallery` route of the visual job): entry **Propose and approve**.

Before it, Booking pricing said "a second person approves this" five ways: "Save as pending" (rules, FX, discounts,
rate cards, assortment rules), "Save" with a "Submit for approval now" checkbox (policy parameters), "Propose" (holiday
events), "Create" (season calendars) and "Ask to change" (a calendar's default season). Pending rows sat in the
history tables with an orange chip, each page with its own Approve / Reject / Withdraw buttons.

> **Display rules only.** The drawer and the band hide what the viewer may not do, so nobody is invited to do what the
> server refuses. The API stays the authority: it refuses a proposal from a role that may not make one, an approval by
> the person who proposed it, and a withdrawal by anyone but the maker.

## ProposeDrawer

```tsx
import { ProposeDrawer } from "@/app/_kit";

<ProposeDrawer
  open={open} onClose={close}
  title="Propose a pricing rule" objectLabel="Channel" object="Agency sales"
  intro="Prices use it from its start day, once a second person approves it."
  change={{ before: inForce, after: draft, fieldLabels }}        // "What changes" (a ChangeDiff)
  reason={{ required: true }}                                     // default: an optional reason field
  whoCanApprove="Another pricing manager or the business owner."  // or approvers={[…]} to let the maker pick
  onSubmit={({ reason, approver }) => create.mutate({ ...body, note: reason })}
  busy={create.isPending} error={errorText} dirty={dirty}
  gate={{ allowed: canWrite, role: "a pricing manager" }}         // optional RoleGate (AA-1240)
>
  …the fields of the change…
</ProposeDrawer>
```

Top to bottom it draws: the title ("Propose …"), the object band, one intro sentence, the fields (children), "What
changes" (the kit `ChangeDiff` of `change`, then the page's own `preview` node, e.g. a price example), the reason,
who approves, the API error, and a fixed footer **Cancel / Submit for approval**.

| Prop | Meaning |
|---|---|
| `title`, `object`, `objectLabel`, `intro` | What is proposed and on what |
| `change` / `preview` | The preview of the change: a before / after table, or the page's own node (both may be given) |
| `reason` | The reason field: on by default (optional); `{ required: true }`, a `label`, an `initial` text; `false` hides it when the page has its own note field |
| `approvers`, `approverRequired` | People the maker may name ("Who approves", "Anyone who may approve" first unless required). Only when the API stores a named approver |
| `whoCanApprove` | The "who can approve" line in the app's words; a kit sentence otherwise |
| `onSubmit({ reason, approver })` | The trimmed reason ("" when none) and the named approver (null = anyone) |
| `busy`, `error`, `dirty` | The mutation state, its error, and whether typed changes would be lost |
| `gate` | `{ allowed, role, holder, action }`: the body goes inside a RoleGate (need "change") |
| `onSaveDraft`, `draftLabel` | When the API keeps drafts: a "Save as draft" button beside Submit (it replaces a "Submit for approval now" checkbox) |
| `submitLabel` | Only when "Submit for approval" is wrong for the case |

Rules:

- **Submit is a write control.** It is not drawn while the gate is locked or still pending, nor in a read-only
  session (`useReadOnly`). It is off while busy, while a required reason is empty and while a required approver is not
  picked.
- **Closing with typed changes asks first** (the kit confirm "Discard this proposal?", never `window.confirm`). A
  reason typed beyond its `initial` text counts as a change.
- **Enter in a one-line field submits** (a hidden submit button inside the form; the footer button is outside it).
- The kit holds no list of roles or people. `approvers`, `whoCanApprove` and the gate's `role` come from the app.

## PendingBand

```tsx
import { PendingBand } from "@/app/_kit";

<PendingBand
  objectLabel="Pricing rule"
  items={rows.filter((r) => r.status === "pending").map((r) => ({
    id: r.id, title: ruleSummary(r), by: r.created_by?.name, at: r.created_at, reason: r.note,
    mine: r.can_withdraw, canApprove: r.can_approve, canReject: r.can_reject,
  }))}
  reasons={{ reject: { maxLength: MAX_REASON } }}                 // the API's limit (kit default 2000)
  onWithdraw={(i) => withdraw.mutateAsync(i.id)}
  onApprove={(i) => approve.mutateAsync(i.id)}
  onReject={(i, why) => reject.mutateAsync({ id: i.id, reason: why })}
/>
```

One band per section, on top of it. Nothing is drawn when no proposal waits. Each row shows what is proposed, who
proposed it ("Proposed by you" for `mine`), when, the reason, and who it waits for (the named `approver`, else "a
second person").

| Row action | Shown when | What happens |
|---|---|---|
| Withdraw | `mine` and `onWithdraw` | Confirm "Withdraw this proposal?" naming it (with a reason field when `reasons.withdraw` is set), then `onWithdraw(item, reason)` |
| Approve | `canApprove`, not `mine` (or `mine` with `selfApprove`: "Approve (self)"), and `onApprove` | Confirm "Approve this change?" (a self-approval says it is flagged), then `onApprove` |
| Reject | `canReject` (default `canApprove`), not `mine`, and `onReject` | Confirm with a required reason, then `onReject(item, reason)` |
| Open | `onOpen` | The page opens the proposal (its drawer or row) |

`canReject` stands apart from `canApprove` for an API that still rejects a row it no longer approves (Booking: a row
whose day has passed answers Approve with 409 but takes Reject), so nobody is invited to do what the server refuses.
`selfApprove` is for an API that lets the maker approve their own row and flags it (Booking: the business owner,
AA-1189); Reject stays a second person's. `reasons` sets the reason fields to the API's rules: `reject` takes its
length limit and words (the kit confirm's default is 2000 characters, so an app with a shorter limit must pass it or
the API answers 422 after the confirm has closed), `withdraw` asks for a reason on Withdraw too (required unless
`required: false`). `consequences` replaces the kit's consequence sentence of a confirm with the app's rule ("Its day
stays taken: enter the corrected row with another day"; `selfApprove` for a self-approval). All three decisions end a pending row for good, so each sits behind a confirm (the safe-write rule: confirm what
cannot be undone, Undo for what can). They are write controls: a read-only session sees the rows and no action. A row
of someone else's proposal that the viewer may not decide shows no action. More than `max` rows (default 3, a display
fold) fold behind "Show all n". The handler may return a promise: the row's buttons are off until it settles. The
page passes the last error in `error`.

## Gallery and pixels

Entry `propose-approve` (a band with four proposals: the maker's own with Withdraw, two that the viewer may decide,
one waiting for a named approver; the fold) and two opened states: `propose-open` (the drawer with the object band, a
date field, the before / after table, a required reason and an approver list) and `pending-withdraw` (the Withdraw
confirm). See [kit pixel baselines](kit-pixel-baselines.md).
