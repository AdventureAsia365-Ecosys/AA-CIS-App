// app/admin/tenants/_components/showParam.ts
// AA-1308: writes one key of the address (`?status=`, `?tab=`) without a history entry. The state must be null: Next
// hands the new query to useSearchParams only for a call that does not carry its own history state.

import { searchWithTab } from "../../../_kit";

export function showParam(param: string, value: string) {
  const { pathname, search, hash } = window.location;
  window.history.replaceState(null, "", `${pathname}${searchWithTab(search, param, value)}${hash}`);
}
