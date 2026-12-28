# AA-1110: the business owner's shorter CIS menu

## Decisions
- The tech lead chose on 28/12/2026 to hide eight technical pages from the business owner only: Jobs, Infra limits,
  Delivery, Web Vitals, API Docs, Data model, Product map, UI kit.
- A separate setting (`cis.platform.business_owner_hidden_tabs`) instead of an `admin` or pseudo-role entry in
  `cis.platform.role_tabs`: that value may never list admin (an administrator could hide a page from everybody), and a
  stored value would need a data change.
- A list of hidden pages, not of shown pages: a new business page shows to her without a settings change.
- The API adds an `admin` list to her own session answer, so the web code that already narrows by role needed no change.

## Changed
- `api/core/role_tabs.py`: `has_owner_menu`, `hidden_for_business_owner`, `session_matrix`; read by verify-admin and
  `GET /admin/session`. Shape check registered in the settings registry.
- CIS 579: the setting row; compiled defaults.
- Links to a page outside the person's menu do not show: the bell, the notifications page, the Ecosystem status page and
  the job links of seven pages (`frontend/app/_kit/PageLink.tsx`).
- Live check 28/12/2026: the alert cards and the change list of Ecosystem status still linked Delivery and Data model,
  because the server sends those addresses. They go through `PageLink` too now; a change keeps its text without a link.
- The not-allowed page no longer names Roles & permissions as the place where the pages are set.

## Tradeoffs
- It hides pages; it is not an access rule. Her API rights are the ones of her role.
- She holds the settings right, so she can change the list herself.

## Should know
- A platform owner is never narrowed, also when the row carries both markers.
- The Dev-only E2E business owner gets the same menu, so the page can be tested without her account.
- A change reaches her menu within a minute and the page gate within five (the verify answer is cached per sign-in).
- A person who is both platform owner and business owner is not narrowed: check her two markers after the deploy.
- A bad or unreadable value serves the compiled default.
