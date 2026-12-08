# Content role charter

> Detail page of [CONTEXT.md](../../CONTEXT.md), next to [Staff roles and permissions](staff-roles.md). It says what
> the content staff member does in CIS and Booking, which pages she opens, what she may change, and what waits for the
> business owner. The code is the authority: `api/core/staff_authz.py` (CIS capabilities and route policy),
> `frontend/lib/rbac.ts` (pages), the CIS custom role and the preset rows (CIS 532), the Booking custom role (bk-094).

## Who

The team (S308): the tech lead (administrator), the business owner (approves prices and tour content, decides
payouts) and one staff member who writes tours and content and looks after B2B bookings. This page is about the
staff member. Agencies always see AA tour content and AA net prices (root ADR 0019 d7); nothing here changes that.

## The preset

The Staff page preset **Content + B2B desk** (`content_b2b_desk`) gives her, in one audited change:

| App | Role | What it is |
| --- | --- | --- |
| CIS | `custom_content_writer` "Content writer" (custom role, based on Content Lead) | The CIS "Content" custom role without publishing, without tour lifecycle (go live, retire, trip pages, AA content for agencies), without Tenant QA writes, without paid wave reruns, without live atom edits and without agency takedowns. Plus Photos and Places / Place cards. |
| Booking | `custom_b2b_desk` "B2B desk" (custom role, cloned from Sales) | Sales without `bill.read`: the B2B desk, trip cases, customers, supplier requests and operations, never supplier bills, payouts or bank details. |
| CRM | none | No CRM staff role. |

The older preset `content_ops` is now labelled **Content only** (CIS Content Lead, no Booking, no CRM); it is unchanged
otherwise. Neither preset ever sets the owner flag.

## Her jobs

1. Write and improve tours: upload source sheets, run the S1 rewrite, edit draft versions and hand-made tours in the
   content workspace, label claims in the Review Queue, reject or dismiss a version.
2. Make the tour complete: pick and assign photos (Photos page, Drive sync), check places (Places page, read only)
   and mark place cards verified or rejected (Place cards page, the status only).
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
| Tour text | Save drafts, rewrite, edit, reject, dismiss, label claims | Publish a version (Review Queue approve or publish, promote, a draft's publish): 403 `approval_required` |
| Tour lifecycle | Nothing | Go live, retire, trash, restore, trip pages, AA content for agencies (`master.admin`) |
| Atoms and agency pieces | Read | Edit or delete a published tour's atom text, run atomize (`atoms.write`); take an agency's published piece down (`a4.unpublish`) |
| Photos | Sync, assign, match to places, backfill renditions | — |
| Places | Read coverage, validity, lines and merges | Any fix, backfill, shape, merge, dedupe or relocate (`ops.write`) |
| Place cards | Read, verify, reject, reset to auto-checked | Merge, build, rebuild, edit facts (`quality.write`) |
| Prices | Read reference prices; quote from Booking prices | Enter or approve a price (maker-checker: a pricing maker enters, the business owner approves) |
| B2B desk | Quote, book, write trip cases and customers, chase suppliers | Approve a price below the floor, a lower cancellation fee, an allotment (approve class) |
| Money | Customer invoices and manual payments of the trip cases she handles (Sales billing) | Supplier bills, payouts, supplier bank details, agency billing, verifying a payment |

## What waits for the business owner

- **Publishing tour content.** A custom role publishes only when it holds `content.publish` itself, whatever the
  two-person switch (`cis.content.publish_two_person`); the Content writer role does not, so every publish she tries
  is refused with "Your staff role sends tour content for approval". Her saved draft stays ready and an administrator
  (the business owner or the tech lead) or a content lead publishes it. The built-in Content role keeps the older rule
  (it publishes through `review.act` while the switch is off).
- **Prices.** She enters none today. When she starts entering prices, she needs a maker-only role (a custom role with
  the make capability and never the approve class); the business owner approves.
- **Payouts and supplier bank details.** Never part of her role.

## Checks

- View as the preset first (Staff page, "View as", owner only, read only): CIS shows the content pages and Photos,
  Places, Place cards; Booking shows the B2B desk and refuses bills, payouts and bank pages.
- The live preset check (`scripts/ops/staff_preset_check.py`) prints, for the active non-E2E staff accounts, how many
  hold each preset: counts only, no names or e-mails.
