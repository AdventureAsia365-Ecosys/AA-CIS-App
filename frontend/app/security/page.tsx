// frontend/app/security/page.tsx
// AA-1366 (root ADR 0006d) — the self-service Security page of the CIS staff app: change password, set up / replace /
// remove an authenticator app (QR code + setup key, then a 6-digit code). Outside the admin shell on purpose: an
// administrator refused with mfa_required (no admin page opens) reaches it from the sign-in page to enrol. Every
// action runs on a fresh step-up sign-in kept in /api/auth/security cookies (lib/cognitoSelfService.ts); this page
// itself holds no secret. Links: the account menu (the admin shell) and the mfa_required notice on /login.
import { cookies } from "next/headers";
import { langFromCookie } from "../_kit/core/i18n";
import { LANG_COOKIE } from "../_kit/i18n";
import SecurityPanel from "./SecurityPanel";
import { PRODUCT_NAME } from "../../lib/productName";

export const metadata = { title: `Security · ${PRODUCT_NAME}` };

export default async function SecurityPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const params = await searchParams;
  const status = typeof params.status === "string" ? params.status : "";
  const lang = langFromCookie((await cookies()).get(LANG_COOKIE)?.value);
  return <SecurityPanel initialLang={lang} callbackStatus={status === "backend" || status === "no_access" || status === "stale" ? status : null} />;
}
