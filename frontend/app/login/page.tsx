// frontend/app/login/page.tsx
// AA-816 (C4) — staff login page. A server component so it can read two server-only facts and pass
// them to the client form:
//   - LEGACY_ADMIN_LOGIN_ENABLED (default OFF since AA-816 S2): whether the username/password form is shown at all;
//   - whether Cognito sign-in works on THIS host: only allowlisted hosts (production, localhost in
//     development) have registered callback URLs, and the client secret must be configured. On any other
//     host the company-email button is shown disabled with a note.
// The page never redirects to Cognito by itself (ADR 0006 §7): after a logout, an automatic redirect
// would sign the user straight back in through the managed-login session cookie.
import { cookies, headers } from "next/headers";
import { cognitoSignInAvailable, workforceSignInHost } from "@/lib/cognito";
import { POST_LOGIN_PATH, legacyAdminLoginEnabled, signInReturnPath } from "@/lib/staffSession";
import { langFromCookie } from "../_kit/core/i18n";
import { LANG_COOKIE } from "../_kit/i18n";
import LoginForm from "./LoginForm";
import { LOGIN_ERRORS } from "./messages";

export default async function LoginPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const host = (await headers()).get("host");
  const params = await searchParams;
  const errorKey = typeof params.error === "string" ? params.error : "";
  // AA-1254: the page asked for before sign-in (proxy.ts adds ?next=), kept through the sign-in.
  const returnTo = signInReturnPath(typeof params.next === "string" ? params.next : null);
  // AA-994: the UI language chosen in the admin (cookie `cis_lang`, absent = English), read here so the form renders
  // in it from the first paint.
  const lang = langFromCookie((await cookies()).get(LANG_COOKIE)?.value);
  return (
    <LoginForm
      legacyEnabled={legacyAdminLoginEnabled()}
      cognitoAvailable={cognitoSignInAvailable(host, "cis-admin")}
      signInHost={workforceSignInHost()}
      initialError={Object.hasOwn(LOGIN_ERRORS, errorKey) ? LOGIN_ERRORS[errorKey as keyof typeof LOGIN_ERRORS] : null}
      initialLang={lang}
      returnTo={returnTo}
      signInHref={returnTo === POST_LOGIN_PATH
        ? "/api/auth/signin/cognito"
        : `/api/auth/signin/cognito?${new URLSearchParams({ next: returnTo }).toString()}`}
    />
  );
}
