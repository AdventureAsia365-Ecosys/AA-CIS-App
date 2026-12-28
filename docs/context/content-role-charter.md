# Content role charter

> Detail page of [CONTEXT.md](../../CONTEXT.md), next to [Staff roles and permissions](staff-roles.md). It says what
> the content staff member does in CIS and Booking, which pages she opens, what she may change, and what waits for the
> business owner. The code is the authority: `api/core/staff_authz.py` (CIS capabilities and route policy),
> `frontend/lib/rbac.ts` (pages), the CIS custom role and the preset rows (CIS 532), the Booking custom role (bk-092).

## Who

The team (S308): the tech lead (administrator), the business owner (approves prices and tour content, decides
payouts) and one staff member who writes tours and content and looks after B2B bookings. This page is about the
staff member. Agencies always see AA tour content and AA net prices (root ADR 0019 d7); nothing here changes that.

## The preset

The Staff page preset **Content + B2B desk** (`content_b2b_desk`) gives her, in one audited change:

| App | Role | What it is |
| --- | --- | --- |
| CIS | `custom_content_writer` "Content writer" (custom role, based on Content) | The CIS "Content" custom role without publishing, without tour lifecycle (go live, retire, trip pages, AA content for agencies), without Tenant QA writes, without paid wave reruns, without live atom edits, without agency takedowns and without reading other agencies' plans, costs or pieces (`tenant.read`, `tenant_content.read`). Plus Photos (per photo) and Places / Place cards. |
| Booking | `custom_b2b_desk` "B2B desk" (custom role, cloned from Sales) | Sales without `bill.read`: the B2B desk, trip cases, customers, supplier requests and operations, never supplier bills, payouts or supplier bank accounts. Booking refuses the supplier bank account list (even masked) to a role without `bill.read` or a `supplier_bank.*` capability, and its supplier page hides the Bills and Bank accounts tabs from it. |
| CRM | none | No CRM staff role. |

The older preset `content_ops` is now labelled **Content only** (CIS Content Lead, no Booking, no CRM); it is unchanged
otherwise. Neither preset ever sets the owner flag.

## Her jobs

1. Write and improve tours: upload source sheets, run the S1 rewrite (its result waits in the Review Queue for an
   approver, see below; up to a daily AI limit per person, by default 10 tours and 10 USD a day, reset 00:00 UTC =
   07:00 in Vietnam: over it the start is refused with "Today's AI limit is reached. It resets at 00:00 UTC."), edit draft versions and hand-made tours in the content workspace, label claims in the Review
   Queue, reject or dismiss a version. A Review Queue row her own held S1 run created is closed only by an approver:
   she cannot dismiss or supersede it (403 "This version waits for an administrator or a content lead"); she
   withdraws her own submission with a reject, which records her and the reason.
2. Make the tour complete: assign or reject photos one by one or a folder at a time (Photos page), check places
   (Places page, read only) and mark place cards verified or rejected (Place cards page, the status only). Since
   AA-1402 the cards to check come as a small weekly sample (`GET /admin/content-quality/place-cards/sample`, which
   her preset may read). The Place cards page opens on it for everyone who gives verdicts (AA-1314, "This week (n left)").
   Until TL-10 is decided, the tech lead labels the sampled cards there (each verdict carries the sample id, and a
   reject says whether the place itself is wrong, identity, or a fact) and she keeps the plain verify / reject on the
   same list, without a sample id: for her a card is left while it is "Not reviewed". Both views verify or reject the
   selected cards of the loaded page after a confirm, one request a card. She never rebuilds, the tech lead decides a rebuild
   from the exception a bad group raises.
3. Look after B2B bookings in Booking: the B2B desk (agency quotes and bookings), trip cases, customers, supplier
   requests and the operational supplier bookings.

## Pages she opens

- CIS: My work, Upload, S1 rewrite, Review Queue, Master content (read), Content workspace, Supply content, Facts
  (read), Reference prices (read), Photos, Places (read only), Place cards, Docs.
- Booking: the B2B desk, trip cases, customers, operations and supplier requests, the catalogue (read), pricing (read,
  to quote).
- Never: CIS Platform, Tenants, AI & spend, Jobs, Settings registry; Booking supplier bills and payouts, supplier bank
  accounts, agency billing, profit.

## What she may change

| Area | She may | She may not |
| --- | --- | --- |
| Tour text | Save drafts, run the S1 rewrite, edit, reject, dismiss, label claims | Publish a version (Review Queue approve or publish, promote, a draft's publish): 403 `approval_required`. An S1 run she starts never auto-publishes: a version that passes every check waits in the Review Queue |
| Tour lifecycle | On a tour never published (S0/A0 only, no Master): trash, restore and set the live version of its source (nothing goes live) | Go live, retire, trip pages, AA content for agencies (`master.admin`). On a tour whose key was ever published: trash it (`master.admin`), restore it (Restore on the Upload page or an upload's Restore decision) or set another version active: 403 `approval_required`, because they switch a Master back on or the live one off |
| Atoms and agency pieces | Read a tour's atoms | Edit or delete a published tour's atom text, run atomize (`atoms.write`); read agencies' pieces, plans or costs (`tenant_content.read`, `tenant.read`); take an agency's published piece down (`a4.unpublish`) |
| Supply content (hotels, activities) | Edit, regenerate a draft, reject | Publish it or take it off Booking (unpublish): 403 `approval_required` |
| Photos | Assign a photo or a folder to a tour or place, reject a photo (`photos.write`) | The bulk jobs: Drive sync and its daily schedule, rendition backfill, destination match (it may rewrite the place covers TripPlanner shows), the import sheet (`photos.bulk`: administrator, content lead) |
| Places | Read coverage, validity, lines and merges | Any fix, backfill, shape, merge, dedupe or relocate (`ops.write`) |
| Place cards | Read, verify, reject, reset to auto-checked. Verifying is a quality decision without a second person: card facts feed every agency's T9 writer seed, so she verifies only facts she checked against a source | Merge, build, rebuild, edit facts (`quality.write`) |
| Prices | Read reference prices; quote from Booking prices | Enter or approve a price (maker-checker: a pricing maker enters, the business owner approves) |
| B2B desk | Quote, book, write trip cases and customers, chase suppliers | Approve a price below the floor, a lower cancellation fee, an allotment (approve class) |
| Money | Customer invoices and manual payments of the trip cases she handles (Sales billing) | Supplier bills, payouts, supplier bank details, agency billing, verifying a payment |

## What waits for the business owner

- **Publishing tour content.** A role without `content.publish` (custom since AA-1393; the built-in Content Team role
  too since AA-1429) never publishes, whatever the two-person switch (`cis.content.publish_two_person`):
  - every person-triggered publish she tries (Review Queue approve or publish, promote, a draft's or a fact draft's
    publish, supply content publish and unpublish) is refused with "Your staff role sends tour content for approval"
    (403 `approval_required`, `api/services/content_publish_gate.py`);
  - so is every lifecycle change that can put a published tour live again, on a tour whose key was ever published:
    PATCH `/admin/tours/{id}/restore`, POST `/admin/raw-tours/{id}/set-active` and the `restore` decision of POST
    `/admin/upload-staging/{id}/decide` (403 `approval_required`, before any write; `refuse_live_change` in
    `api/routers/admin_pipeline/_publish.py`, the same `needs_approval` rule as the publish gate). The route policy
    keeps `content.write` on them, so she still restores or switches versions of a tour that was never published;
  - so is an edit of the source facts of a tour whose key was ever published: PATCH `/admin/tours/{id}/raw` and
    PATCH `/admin/tours/{id}/country` write `silver_aa_internal.raw_tours`, whose country, duration, group size,
    inclusions and exclusions the live view (`catalog._live_tour`, CIS 516) serves at once, with no publish step.
    She gets 403 `approval_required` ("this tour was published, so an administrator or a content lead changes its
    source facts") before any write (the same `refuse_live_change`). An administrator or a content lead makes the
    change; on a tour never published the edit stays hers. A change from a new supplier sheet still reaches a
    published tour as a fact draft (Upload page, decision Merge), which only an approver publishes;
  - an S1 run she starts (POST `/admin/s1/runs`, `/admin/run-tour-async`, `/admin/s1-batch/submit`) is held: the
    server reads her role (never the request body) and sets `hold_for_approval` on the run; when the AI gate passes,
    the version moves to `hitl` and enters the Review Queue as pending (even for a live tour) instead of the S1 auto
    publish. This covers a hand-made tour whose facts she typed and a sheet tour whose source she edited (PATCH
    `/admin/tours/{id}/raw`, a tour never published) and reran.

  An administrator (the business owner or the tech lead) or a content lead approves it in the Review Queue, which runs
  the publish gate. Since AA-1429 (S314, owner meeting 17/12) the built-in Content Team role (`content`, `review.act`
  without `content.publish`) follows the same rule: every role without `content.publish`, built-in or custom, sends
  for approval and has the daily AI limit, so moving her from the custom preset to the standard role changes nothing
  here. Why a code rule and not the switch: turning the switch on changes the rule for everyone (the content lead's
  and the business owner's own edits then need a second person too) and is a maker-checker setting the tech lead and
  the business owner must both act on; she keeps submitting content for approval either way.
- **AI-gated auto-publish is not approval.** The AI gate passing is a quality check, not the business owner's
  approval: a run she starts waits for a person. Tour content still goes live without the business owner in two
  cases, neither started by this role: a run started by an administrator or a content lead (they may publish), and a
  scheduled or wave rerun (`wave.run`, administrator or content lead) of a tour whose source she edited earlier
  (PATCH `/admin/tours/{id}/raw`). **Open decision for the tech lead** (tracked as a follow-up): whether a rerun of a
  tour whose source a "sends for approval" role edited since the last publish should also wait in the Review Queue.
  Until it is decided, the person who starts a wave is the approver of what it publishes. If the tech lead decides
  that AI-gated auto-publish of her own runs is acceptable, that is a recorded exception here and in the
  implementation notes, not a silent change.
- **Recorded live exception: photo assignment.** POST `/admin/photos/{id}/assign` (`photos.write`, one photo or its
  folder) sets a photo's tour or place, or rejects it, at once, also on a published tour or a place TripPlanner shows
  (a place cover can change). It does not wait for the business owner: photos are picked from the company's own
  Drive folders, it changes no text, price or fact, and an approver can undo it the same way. This is a deliberate,
  recorded exception, not an oversight; the bulk photo jobs that can rewrite many covers stay with an administrator
  or a content lead (`photos.bulk`).
- **Decided (tech lead, S311): the upload Replace / Update of a published tour waits for an approver.** A Replace or
  Update decision on an upload whose matched tour was ever published (on sale, paused, retired or policy-held) would
  supersede the live version, switch its Master off and dismiss the tour's pending reviews. For her it answers 403
  `approval_required` before any write, and Duplicate Review does not offer Replace on such a row (a muted note says
  why). Her path for a new sheet version is Merge (the changes wait for an approver as one fact draft) or Keep both
  (the sheet is kept as an extra version, which an approver can make live with Set active). On a tour never published
  she keeps Replace, unless a version of it holds a review row waiting for an approver (403 `held_for_approval`).
  An administrator or a content lead replaces as before; the lifecycle record names who did it, and Set active undoes it.
- **Prices.** She enters none: the B2B desk role (Sales without `bill.read`) holds no `pricing.write` or
  `price_version.write`, so "prices she enters wait for the business owner" is met by absence, not by a maker-checker
  flow. When she starts entering prices she needs a maker-only Booking role (a custom role with the make capability
  and never the approve class; the business owner approves). That role is a follow-up, not part of this preset.
- **Payouts and supplier bank details.** Never part of her role.

## Known gaps (follow-ups)

- Hand-off (AA-1406, S312): she presses **Send for approval** on a saved tour wording draft (Master Content or the
  content workspace; `POST /admin/tours/{id}/draft/send`: a mark on the draft and one audit row
  `tour_version.sent_for_approval`, never a publish). It then waits on the approver's Today as "Sent for your
  approval" (`content_to_publish`, approve band, `content.publish` holders, never their own draft); her own Today
  shows "Sent for approval: yours" (watch). A later save of the draft takes it back until she sends it again. Since
  AA-1407 PR 3 (S313) the same Send for approval is on her fact drafts (tour drawer, content workspace), a hotel or
  service's supply copy draft and an AA content draft (the mark is the audit trail, `content_draft.sent_for_approval`;
  `services/content_generation/send_marks.py`), and on every kind Send is offered only when the draft's checks pass
  (wording: Run checks passed on the saved text; facts: not stale, not a sheet draft of a hand-made tour, the required
  list; supply: newest draft, current facts, cleared photos; AA content: publishable), else 409 `checks_not_passed`
  with the reason shown on the button. **Withdraw** takes a send back (one audit row). An approver who opens a draft
  that changed since it was sent sees a warning before Publish, and each publish audit records `matches_sent`. A tour
  held by a pending elephant-riding policy row counts on no approver's Today (S313 F1). Supply copy and AA content
  drafts also stay in the approvers' own queues (watch on her Today, never counted, never late). Pull only: no bell,
  e-mail or reminder. Since AA-1407 she no longer sees Publish, Approve, Promote, Make current or Unpublish buttons
  the API refuses: each page shows who approves instead (the API's `publish_refusal` on each item, `content_publish`
  on the session hint).
- The Restore and Set active controls of the Upload page still show for the Content writer; on a published tour a
  click answers 403 "this tour was published, so an administrator or a content lead restores it".
- The wave / scheduled rerun of a tour whose source she edited (see "AI-gated auto-publish is not approval").
- A maker-only Booking pricing role, for the day she enters prices (see "Prices").

## Checks

- View as the preset first (Staff page, "View as", owner only, read only): CIS shows the content pages and Photos,
  Places, Place cards (no Sync, no Import sheet); Booking shows the B2B desk, a supplier page without the Bills and
  Bank accounts tabs, and refuses bills, payouts and the supplier bank account list (403).
- Ship order: deploy the CIS code (the "sends for approval" rule) and the Booking code (the bank list rule) before
  anyone applies the preset; CIS 532 only seeds rows, but with the old CIS code the Content writer (`review.act`
  without `content.publish`) still publishes while the two-person switch is off.
- The live preset check (`scripts/ops/staff_preset_check.py`) prints, for the active non-E2E staff accounts, how many
  hold each preset: counts only, no names or e-mails.
