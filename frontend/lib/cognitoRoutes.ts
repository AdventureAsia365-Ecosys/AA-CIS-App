// frontend/lib/cognitoRoutes.ts
// AA-816 (C4) — the handlers behind the Cognito auth routes. The route files under app/api/auth/
// are one-liners that pick a client; the paths of the two callbacks are fixed by Terraform
// (identity_variables.tf: /api/auth/callback/cognito and /api/auth/callback/cognito-breakglass).
import "server-only";
import { NextRequest, NextResponse } from "next/server";
import {
  CognitoAuthError,
  allowedOriginForRequest,
  clearOAuthTx,
  clearStaffSessionCookies,
  completeSignIn,
  readRefreshCookie,
  refreshStaffTokens,
  setStaffSessionCookies,
  staffClient,
  startSignIn,
  type StaffClientKind,
  type StaffTokens,
} from "./cognito";
import { adminVerifyCache, verifyStaffToken } from "./auth-server";
import { isTransientStatus, loginErrorFor } from "./loginErrors";
import { isStaffSubject } from "./rbac";
import { tabsForRole } from "./roleTabs";
import {
  POST_LOGIN_PATH,
  REFRESH_SKEW_S,
  ROLE_COOKIE,
  STAFF_TOKEN_COOKIE,
  USER_COOKIE,
  isCognitoToken,
  safeNextPath,
  signInReturnPath,
  tokenExp,
  tokenExpiresSoon,
} from "./staffSession";
import { redirectToPath } from "./redirect";
import { SECURITY_PAGE, checkStaff, recordSecurityEvent, setSecurityCookies } from "./cognitoSelfService";

// AA-911: relative Location (lib/redirect.ts): behind the ALB request.url names the server's bind address.
function toLogin(_request: NextRequest, error?: string): NextResponse {
  const query = error ? `?${new URLSearchParams({ error }).toString()}` : "";
  return redirectToPath(`/login${query}`);
}

function noStore(response: NextResponse): NextResponse {
  response.headers.set("Cache-Control", "no-store");
  return response;
}

/** GET /api/auth/signin/<client> — starts the authorization code + PKCE flow. */
export async function handleSignIn(request: NextRequest, kind: StaffClientKind): Promise<NextResponse> {
  const origin = allowedOriginForRequest(request, kind);
  // A host that is not on the allowlist (e.g. a Vercel preview) has no registered callback URL.
  if (!origin) return toLogin(request, "cognito_host");
  if (!staffClient(kind).secret()) return toLogin(request, "cognito_config");
  // AA-1254: the page asked for before sign-in rides in the sealed transaction (checked again at the callback).
  const next = request.nextUrl.searchParams.get("next");
  const returnTo = next ? signInReturnPath(next) : undefined;
  const { authorizeUrl, setTxCookie } = await startSignIn(kind, origin, "signin",
    returnTo && returnTo !== POST_LOGIN_PATH ? returnTo : undefined);
  const response = NextResponse.redirect(authorizeUrl, { status: 303 });
  setTxCookie(response);
  return noStore(response);
}

/**
 * GET /api/auth/security/start — AA-1366: the Security page's step-up sign-in (cis-admin only): a fresh managed-login
 * sign-in with the self-service scope. Works without an everyday session, so an administrator refused with
 * mfa_required can still reach the authenticator set-up from the sign-in page.
 */
export async function handleSecurityStart(request: NextRequest): Promise<NextResponse> {
  const origin = allowedOriginForRequest(request, "cis-admin");
  if (!origin) return toLogin(request, "cognito_host");
  if (!staffClient("cis-admin").secret()) return toLogin(request, "cognito_config");
  const { authorizeUrl, setTxCookie } = await startSignIn("cis-admin", origin, "security");
  const response = NextResponse.redirect(authorizeUrl, { status: 303 });
  setTxCookie(response);
  return noStore(response);
}

function toSecurity(status?: string): NextResponse {
  const query = status ? `?${new URLSearchParams({ status }).toString()}` : "";
  return redirectToPath(`${SECURITY_PAGE}${query}`);
}

/**
 * AA-1366: the callback half of the step-up. The tokens go to the Security cookies only (never the everyday session:
 * that keeps its own cookies untouched). The CIS API must know the person (an active staff row); it is asked without
 * the administrator MFA check, so the page also works for an administrator who still has to enrol.
 */
async function completeSecurityStepUp(tokens: StaffTokens): Promise<NextResponse> {
  const who = await checkStaff(tokens.accessToken);
  if (!who.ok) {
    console.warn(`[security] step-up refused by the CIS API: status=${who.status}`);
    const response = toSecurity(who.status === 0 || who.status >= 500 ? "backend" : "no_access");
    clearOAuthTx(response);
    return noStore(response);
  }
  await recordSecurityEvent(tokens.accessToken, "step_up", "ok");
  const response = toSecurity();
  clearOAuthTx(response);
  setSecurityCookies(response, tokens);
  return noStore(response);
}

/** GET /api/auth/callback/<client> — exchanges the code, verifies the staff user, sets the session. */
export async function handleCallback(request: NextRequest, kind: StaffClientKind): Promise<NextResponse> {
  const origin = allowedOriginForRequest(request, kind);
  if (!origin) return toLogin(request, "cognito_host");

  let tokens;
  try {
    tokens = await completeSignIn(request, kind, origin);
  } catch (e) {
    const code = e instanceof CognitoAuthError ? e.code : "token_error";
    console.warn(`[auth] cognito callback refused: client=${kind} reason=${code}`);
    // AA-1366: a step-up whose sign-in was not fresh goes back to the Security page, which asks to confirm again.
    const response = code === "stale_sign_in"
      ? toSecurity("stale")
      : toLogin(request, code === "denied" ? "denied" : "signin_failed");
    clearOAuthTx(response);
    return noStore(response);
  }
  if (tokens.purpose === "security") return completeSecurityStepUp(tokens);

  // The backend decides who this is (admin_users row via iss+sub, first-link by email) and the role
  // (highest cis-* group). A user without a cis-* group, or with an inactive row, is refused here.
  const verified = await verifyStaffToken(tokens.accessToken);
  if (!verified.ok || !isStaffSubject(verified)) {
    console.warn(`[auth] cognito callback: verify-admin refused client=${kind} status=${verified.ok ? "role" : verified.status}`);
    // A backend that did not answer (timeout, 5xx) is not a refusal: say so instead of "no access".
    const response = toLogin(request, loginErrorFor(verified));
    clearOAuthTx(response);
    clearStaffSessionCookies(response);
    return noStore(response);
  }

  // AA-1254: land on the page asked for before sign-in (deep links survive sign-in), else the role's landing page.
  const response = NextResponse.redirect(new URL(signInReturnPath(tokens.returnTo), origin), { status: 303 });
  clearOAuthTx(response);
  setStaffSessionCookies(response, kind, tokens, displayOf(verified));
  return noStore(response);
}

type ApplyCookies = (response: NextResponse) => void;

/** AA-1155: the display cookies of a verified session (role, name, capability list, custom role name). */
function displayOf(verified: {
  role: string; name: string; capabilities: string[]; customLabel: string | null;
  roleTabs?: Record<string, string[]> | null;
}) {
  return { role: verified.role, name: verified.name, capabilities: verified.capabilities,
    roleName: verified.customLabel, tabs: tabsForRole(verified.roleTabs, verified.role) };   // AA-1431
}

type RefreshOutcome =
  // apply() writes the rotated session cookies onto whatever response the caller builds (a no-op when
  // the current access token was still fresh and no refresh happened).
  | { ok: true; expiresAt: number | null; apply: ApplyCookies }
  // transient: Cognito or the backend did not answer. The session is NOT over and its cookies must not be
  // cleared. When Cognito already rotated the refresh token, `apply` writes the new tokens anyway: they
  // come straight from Cognito, the old refresh token is about to stop working, and every later use of
  // the access token is verified again (middleware, BFF). `rotated` says whether that happened.
  | { ok: false; transient: true; reason: string; rotated: boolean; apply: ApplyCookies }
  // terminal: invalid_grant (revoked / expired refresh token), a refusal from verify-admin (401/403),
  // no CIS role, or a token that fails our own checks. The caller clears the session.
  | { ok: false; transient: false; reason: string };

/**
 * Shared refresh core. Skips the Cognito call when the current access token still has more than
 * `skipIfFreshS` seconds left (the keep-alive pings often; middleware only comes here when needed).
 */
async function refreshSession(request: NextRequest, skipIfFreshS: number): Promise<RefreshOutcome> {
  const current = request.cookies.get(STAFF_TOKEN_COOKIE)?.value;
  const rt = readRefreshCookie(request);
  if (!rt) return { ok: false, transient: false, reason: "no_refresh_token" };
  if (current && !tokenExpiresSoon(current, skipIfFreshS)) {
    return { ok: true, expiresAt: tokenExp(current), apply: () => {} };
  }

  let tokens;
  try {
    tokens = await refreshStaffTokens(rt.kind, rt.refreshToken);
  } catch (e) {
    const code = e instanceof CognitoAuthError ? e.code : "token_error";
    // Cognito not reachable (network / timeout / 5xx): the old refresh token is still valid, keep it.
    if (code === "unreachable") {
      return { ok: false, transient: true, reason: code, rotated: false, apply: () => {} };
    }
    return { ok: false, transient: false, reason: code };
  }

  const verified = await verifyStaffToken(tokens.accessToken);
  if (current) adminVerifyCache.delete(current);
  if (verified.ok && isStaffSubject(verified)) {
    return {
      ok: true,
      expiresAt: tokenExp(tokens.accessToken),
      apply: (response) =>
        setStaffSessionCookies(
          response, rt.kind, tokens, displayOf(verified), rt.sessionEnd, rt.refreshToken,
        ),
    };
  }
  if (!verified.ok && isTransientStatus(verified.status)) {
    // The display cookies (cis_role / cis_user) are left as they are: only the backend can say who
    // this is, and it did not answer. setStaffSessionCookies needs a display value, so the current
    // cookies are written back unchanged.
    const display = {
      role: request.cookies.get(ROLE_COOKIE)?.value ?? "",
      name: request.cookies.get(USER_COOKIE)?.value ?? "",
    };
    return {
      ok: false,
      transient: true,
      reason: `verify_${verified.status}`,
      rotated: true,
      apply: (response) =>
        setStaffSessionCookies(response, rt.kind, tokens, display, rt.sessionEnd, rt.refreshToken),
    };
  }
  return { ok: false, transient: false, reason: verified.ok ? "role" : `verify_${verified.status}` };
}

/** GET /api/auth/refresh?next=/admin/... — used by proxy.ts on a page navigation. */
export async function handleRefreshNavigation(request: NextRequest): Promise<NextResponse> {
  const next = safeNextPath(request.nextUrl.searchParams.get("next"));
  const outcome = await refreshSession(request, REFRESH_SKEW_S);
  if (outcome.ok) {
    const response = redirectToPath(next);
    outcome.apply(response);
    return noStore(response);
  }
  console.warn(`[auth] refresh refused (navigation): reason=${outcome.reason} transient=${outcome.transient}`);
  if (outcome.transient) {
    // Keep the session. With rotated tokens, go back to `next`: middleware verifies the fresh token
    // again and, if the backend is still down, fails closed to /login?error=backend without clearing
    // anything. Without a rotation the cookie still holds the expired token, so going back to `next`
    // would only bounce here again: show the backend error instead.
    const response = outcome.rotated
      ? redirectToPath(next)
      : toLogin(request, "backend");
    outcome.apply(response);
    return noStore(response);
  }
  const response = toLogin(request, outcome.reason === "no_refresh_token" ? undefined : "session_expired");
  clearStaffSessionCookies(response);
  return noStore(response);
}

/**
 * POST /api/auth/refresh — the staff shells' keep-alive (SessionKeepAlive). Answers:
 *   - { mode: "cognito", expiresAt } after refreshing when the access token has under 3 min left;
 *   - { mode: "legacy" } for a legacy (HS256) session: nothing to keep alive;
 *   - { mode: "none" } when there is no staff session cookie at all (a tenant on /portal, or a Cognito
 *     session whose 12 h / 1 h window has ended: both cookies expire at the session end). The client
 *     tells the two apart by whether it saw a Cognito session before;
 *   - 503 { mode: "cognito", error: "unavailable" } when Cognito or the backend did not answer: the
 *     session is kept (rotated tokens are still written) and the client retries in a minute;
 *   - 401 when the session is over.
 */
export async function handleRefreshKeepAlive(request: NextRequest): Promise<NextResponse> {
  const current = request.cookies.get(STAFF_TOKEN_COOKIE)?.value;
  if (!isCognitoToken(current) && !readRefreshCookie(request)) {
    return noStore(NextResponse.json({ mode: current ? "legacy" : "none" }));
  }
  const outcome = await refreshSession(request, 180);
  if (outcome.ok) {
    const response = NextResponse.json({ mode: "cognito", expiresAt: outcome.expiresAt });
    outcome.apply(response);
    return noStore(response);
  }
  console.warn(`[auth] refresh refused (keep-alive): reason=${outcome.reason} transient=${outcome.transient}`);
  if (outcome.transient) {
    const response = NextResponse.json({ mode: "cognito", error: "unavailable" }, { status: 503 });
    outcome.apply(response);
    return noStore(response);
  }
  const response = NextResponse.json({ mode: "cognito", error: "session_expired" }, { status: 401 });
  clearStaffSessionCookies(response);
  return noStore(response);
}
