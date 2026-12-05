# AA-1376 — Review Queue: the review as a full-width workspace (S305 UX rework, lane review-ux)

The per-day editor (AA-1375 / AA-1376, fixes in `AA-1376.md`) worked, but the tech lead found the drawer hard to read
and hard to use on a 1440 px screen: a 760 px drawer, day text in ~200 px columns, the same day text twice (a
highlighted preview and a narrow textarea), the source day folded into an empty right half, cut severity badges, a tiny
"Save edits" at the top and "Publish to Master" far below, no step order, and the long Source check competing with the
days. This lane reworks the UI only; the API is unchanged.

## Decisions

- **A page route, not a wider drawer.** A queue row opens `/admin/review/[id]` (`ReviewWorkspace.tsx`). Why not the
  drawer at ~92vw with a full-screen toggle: the kit Drawer takes a pixel width and lives in kit core (a `vw` width or a
  toggle is a kit change and a Kit Sync to Partner / Booking); a drawer closes on Escape or a backdrop click, which
  would drop unsaved edits; a page gives a deep link the reviewer can share, browser Back, and the split frame's sticky
  header and bottom bar for free. The queue keeps its filters in state, so Back to the queue opens it fresh (the same
  as today's menu link).
- **Header data without an API change.** GET findings has no tour name or country, so the page reads the queue row
  (`GET /admin/review-queue?status=all&tour_id=…`, the existing list route) for the name, the country and the AI text
  of the review's version. If the row cannot be found the name falls back to the version's `aa_name` and the confirm
  step says the changes cannot be shown.
- **One editor per day with the highlights inside it** (`HighlightTextarea.tsx`): the kit Textarea on top with a
  transparent background over a mirror layer that draws the marks under the same characters (same font, size, line
  height, padding, border width and wrapping). The textarea grows with its text, so neither scrolls and they stay
  aligned. No contenteditable editor (none in the kit; caret and IME handling would be ours to own).
- **Highlights follow the words while the person types** (`lib/reviewWorkspace.relocateSpans`): each span (code points
  of the checked text) is found again in the edited text, nearest to where it was, one occurrence per span (two
  flagged "stunning" with one rewritten keeps the other marked). A finding whose words are gone is struck through
  with "Changed: save the draft to check it again" — the API re-checks on save, the page never decides a finding is
  fixed.
- **Severity labels in full words**: "Must fix", "Needs your confirmation", "Check against the source" (they replace
  "Confirm" / "Check"; the badge never shrinks).
- **Finding navigation**: every finding in reading order (whole itinerary, text before Day 1, each day heading then
  text, then the other fields in tab order); previous / next in the header and the J / K keys when the focus is not in
  a text field and no dialog is open. J / K and the header buttons scroll the words into view with a ring and never
  move the focus (pressing J again must not type a "j"); clicking a finding in a list also focuses the editor and
  selects the words.
- **One sticky bottom bar in step order**: the four steps (Fix → Save draft → Confirm → Publish) with their state,
  "Why you edited" at full width, Save draft, "Review and publish". The button after an unfinished step stays disabled
  and the reason is written next to it (`publishBlock`: unsaved, no draft, must fix, confirm, checks).
- **The confirm step is a dialog** (`PublishDialog.tsx`, kit Modal with a pinned footer): the before / after of every
  changed day and plain field (the review's version from the queue row against the saved draft, word diff, removed
  words struck through in red, added words in green), then the confirmations, each with where its findings sit
  ("In Day 2, Day 4"), then Publish to Master (disabled with the reason until every box is ticked). With publishing on
  a person's confirmation switched off the dialog runs the saved draft's checks instead, as the drawer did.
- **Days first**: the other fields and the Source check moved behind their own tabs (Days / Other fields / Source
  check, with finding counts); the automatic review's notes fold into a closed `<details>`.
- **Leaving with unsaved edits** asks: the browser's own prompt on reload or close, a kit ConfirmModal on Back to the
  queue (no native dialog, AA-1217).
- **Layout**: side by side from 1024 px (source 5 : editor 7); below that the panes stack and the source day folds
  under the editor; on a phone the header scrolls away (the bottom bar stays) and the bar drops the step list and the
  help line (screen readers keep it).
- **A closed review is read only; a publish ends on a published state** (review fix pass): the page opens editable
  only while the review is pending (`workspaceAccess` in `lib/reviewWorkspace.ts`). Why: a publish marks the review
  `superseded` and adds an approved row, and GET findings then answers the closed review with the version's AI text
  (`text_from = version`); reloading that into the form hid the published edits and a Save draft would have started a
  new draft from the stale AI text. Now a successful publish shows "Published to Master" (what went live, Back to the
  queue) and does not fetch the review again; a closed review opened by its link (an approved or rejected row of the
  "all" filter, or a superseded one) shows a "This review is closed" note, its editors are read only and the action
  bar is hidden. Not a redirect to the queue with a toast: each admin page has its own ToastProvider, so the toast
  would not survive the navigation.

## Changed

- New: `app/admin/review/[id]/page.tsx`, `ReviewWorkspace.tsx` (data + composition), `WorkspaceHeader.tsx`,
  `DaysTab.tsx`, `DayEditor.tsx`, `HighlightTextarea.tsx`, `ActionBar.tsx`, `PublishDialog.tsx`, `PlainFields.tsx`,
  `useReviewActions.ts`, `useWorkspaceEdits.ts` (edit state, real changes only), `useFindingNav.ts` (finding order,
  select, J / K), `workspace.messages.ts` (EN + VI); `lib/reviewWorkspace.ts` + `lib/reviewWorkspace.test.mjs`. Every
  function stays under the TypeScript complexity limit of 10 (code-health ratchet), hence the small components.
- Removed: `ReviewEditor.tsx`, `ReviewDays.tsx` (the drawer editor); `page.tsx` drops the Drawer, rows open the page
  (`rowTestId` "review-row" for the visual run); `days.messages.ts` keeps only the words still used.
- Registries: `lib/adminIa.test.mjs` (UNLISTED `/admin/review/[id]`), `tests/e2e/visual/pages.ts` (`review-item`,
  `openFirst` on the queue's first row) and `lib/visualPages.test.mjs`; `lib/kitAiNotice.test.mjs` now checks the
  staff AI notice on `DaysTab.tsx`.
- Docs: `docs/context/pipeline-stages.md` (the Review Queue bullet describes the page), `docs/calibration/
  a1_claim_supported.md` (where the Source check lives).

## Tradeoffs

- **Mirror alignment depends on identical text metrics**: both layers share one style object; a future kit change to
  the Textarea's padding or border would shift the marks. The textarea's own style wins over the kit's here, so the
  risk is limited to fonts; the screenshots at 1440 / 1280 / 390 in both themes show the marks on the words.
- **Before / after is the AI version against the saved draft**, not against what is live on Master: it shows what the
  reviewer changed. A day heading line that differs is part of its day's block (a renamed day is one change).
- **The diff is word based** with a common head / tail shortcut (an appended word costs nothing) and falls back to
  "all removed, all added" past 400k comparison cells (a rewrite too large for a word diff to help anyway; a display
  cap, not a policy value, so not a setting).
- **Two requests per page** (findings + the queue row by tour) instead of an API change; the row is cached by react
  query and only needed for the header and the diff.
- No new setting, threshold, env var, route on the API, job kind or migration.

## Should know

- **Stray text on a published tour** (the tech lead's test publish of 05/12 left a word at the end of a day of a live
  tour): once published, the review leaves the queue and this page opens it read only (closed note, no action bar). Remove the word on the Master
  edit path: Master Content → the tour → Rewrite tab (`TourDraftEditor`, AA-1146; the same editor sits in the Content
  workspace tour page) → delete it at the end of that day → Save draft (with a reason) → check the diff → Run checks →
  Publish. That writes its own audited human version; the new confirm step here is what stops it next time.
- Screenshots (local `next dev`, mocked API, invented tour): root repo
  `docs/audits/2026-12-05-S305-session/l14-review-ux/` (before = the drawer, after = the page, the J navigation, edits
  in progress, the confirm dialog). Live screenshots on Dev are a step after deploy (staff pages have no pre-merge
  capture, AA-911).
- Builds on the AA-1376 fixes already on main (heading title edit, `part`, `heading_prefix`).
- Tests: `lib/reviewWorkspace.test.mjs` (span follow, finding order, steps, word and day diff, access: only a pending
  review is editable or publishable); the existing
  `lib/reviewDays.test.mjs` is unchanged.
