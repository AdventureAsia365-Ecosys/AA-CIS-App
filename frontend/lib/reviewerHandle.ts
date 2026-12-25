// lib/reviewerHandle.ts
// AA-1217 (S300 UI audit P0-07) — the reviewer handle the admin BFF sends upstream as `x-reviewer-id` (a free-text name
// the API keeps in a human edit's `edit_diff`; `reviewed_by` is the verified staff id). It is the verified staff name
// (verify-admin display_name, else e-mail, else username), never text typed into a browser prompt. An HTTP header holds
// only Latin-1, so the name is folded to printable ASCII (Vietnamese letters lose their marks, d-stroke becomes d).

const MAX = 120;   // technical-constant: storage length

/** The verified name as a header-safe handle, else `fallback` (a browser-sent handle) folded the same way; "" when
 *  nothing printable is left. Pure. */
export function reviewerHandle(name: string | null | undefined, fallback?: string | null): string {
  return fold(name) || fold(fallback);
}

function fold(name: string | null | undefined): string {
  if (!name) return "";
  return name
    .normalize("NFKD")
    .replace(/[\u0300-\u036f]/g, "")
    .replace(/\u0111/g, "d")
    .replace(/\u0110/g, "D")
    .replace(/[^\x20-\x7e]/g, "")
    .replace(/\s+/g, " ")
    .trim()
    .slice(0, MAX);
}
