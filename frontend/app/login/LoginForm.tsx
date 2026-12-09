"use client";
// app/login/LoginForm.tsx — the staff login form, rendered by app/login/page.tsx (server component).
// AA-816 (C4): "Sign in with company email" (Cognito, cis-admin client) first; the legacy
// username/password form only while the server flag LEGACY_ADMIN_LOGIN_ENABLED is on.
// S242: a one-line note under the button says the code arrives by email and names the sign-in host
// (our custom domain staff-auth.lumiguides.it.com, branded like this page).
// S251 (AA-835 smoke): the page follows the theme like the admin (the stored choice, else prefers-color-scheme, set on
// <html data-theme> by the restore script in app/layout.tsx); it no longer pins data-theme="light". useThemeChoice()
// subscribes the theme store (app/_kit/theme.ts), so an OS switch while the page is open applies too. Nothing renders
// from its value (the server snapshot differs from the client's, so an attribute would not hydrate cleanly).
import { useState, useSyncExternalStore } from "react";
import { useThemeChoice } from "../_kit/useTheme";
import { returnWithHash, signInHrefFor } from "@/lib/staffSession";
import { BTN_RADIUS, FONT_DISPLAY, FONT_SANS, LOGO_SRC } from "../_kit/core/brand";
import { User, Lock, Mail } from "lucide-react";
import { I18nProvider, useT } from "../_kit/core/useI18n";
import type { Lang } from "../_kit/core/i18n";
import { langStore } from "../_kit/i18n";
import { M, LOGIN_ERRORS } from "./messages";
import { Button, Input, K, SPACE, TYPE, space } from "../_kit";

interface LoginFormProps {
  legacyEnabled: boolean;
  cognitoAvailable: boolean;
  /** Host of the Adventure Asia managed-login page (lib/cognito.ts), shown under the button. */
  signInHost: string;
  /** The message key of the `?error=` code the page was opened with, or null. */
  initialError: (typeof LOGIN_ERRORS)[keyof typeof LOGIN_ERRORS] | null;
  /** AA-994: the UI language from the `cis_lang` cookie (read by the server page). */
  initialLang: Lang;
  /** AA-1254: where to land after sign-in (the page asked for, checked on the server), and the sign-in link with it. */
  returnTo: string;
  signInHref: string;
}

// The sign-in page is outside the admin shell, so it renders its own provider on the same store (the language the
// admin chose; no switch here).
export default function LoginForm({ initialLang, ...props }: LoginFormProps) {
  return (
    <I18nProvider store={langStore} initialLang={initialLang}>
      <LoginFormBody {...props} />
    </I18nProvider>
  );
}

/** The address hash of this page (the heading a docs link asked for; the server never sees it), "" on the server. */
function useAddressHash(): string {
  return useSyncExternalStore(
    (onChange) => {
      window.addEventListener("hashchange", onChange);
      return () => window.removeEventListener("hashchange", onChange);
    },
    () => window.location.hash,
    () => "",
  );
}

/** S309 UAT F9: a docs link opened while signed out (/admin/docs?path=…#doc-<slug>) reaches this page with the heading
 *  only in the address hash; it rides with the page asked for, so the sign-in lands on that heading. */
function useReturnTarget(pageReturn: string, pageHref: string): { returnTo: string; signInHref: string } {
  const returnTo = returnWithHash(pageReturn, useAddressHash());
  return { returnTo, signInHref: returnTo === pageReturn ? pageHref : signInHrefFor(returnTo) };
}

function LoginFormBody({ legacyEnabled, cognitoAvailable, signInHost, initialError, returnTo: pageReturn, signInHref: pageHref }: Omit<LoginFormProps, "initialLang">) {
  const t = useT(M);
  const { returnTo, signInHref } = useReturnTarget(pageReturn, pageHref);
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError]       = useState("");
  const [loading, setLoading]   = useState(false);
  useThemeChoice();

  const login = async () => {
    // AA-573: guard against a second concurrent submit (rapid double-Enter,
    // or Enter racing the button click) — previously nothing here checked
    // `loading`, so a second call could fire its own /api/auth/login +
    // router.push("/admin/dashboard") while the first was still in flight.
    // Two concurrent client-side navigations to the same route is what the
    // bug report's Network tab captured (2x /login, a stray 307). Mirrors
    // the guard tenant-login/page.tsx already had.
    if (loading) return;
    if (!username || !password) { setError(t("enterCredentials")); return; }
    setLoading(true);
    setError("");

    try {
      const res = await fetch("/api/auth/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ username, password }),
      });

      const data = await res.json();

      if (!res.ok) {
        setError(data.detail || t("invalidCredentials"));
        setLoading(false);
        return;
      }

      // AA-656: no login returns a token any more (the JWT lives only in the httpOnly
      // cis_admin_token cookie). AA-816: the cis_role / cis_user display cookies are set by the
      // server (api/auth/login/route.ts); access is decided from the verified token.

      // AA-573: a full browser navigation instead of router.push(). The
      // client-side App Router transition depends on proxy.ts NOT
      // intervening on the very next request — but middleware's own
      // verifyAdminToken() re-checks the JWT it was just issued via an
      // uncached /auth/verify-admin round trip (the same uncached-round-trip
      // shape AA-551 already fixed for /api/admin/* proxy calls, just a
      // separate instance of it here) and can race/redirect back to /login.
      // router.push() doesn't await/settle on that outcome, so `loading`
      // never got reset — the button was stuck on "Connecting..." forever
      // with no recovery but a manual refresh. window.location.href makes
      // this a real navigation: whatever the server ultimately serves is
      // what renders, and a fresh page load always leaves the old stuck
      // state behind either way.
      // AA-663 — every staff role lands on the one Dashboard (the legacy /upload page is gone).
      // AA-722 — /admin/dashboard is retired as a page but kept as the login landing target: the
      // middleware now redirects it role-aware (admin → /admin/overview, content →
      // /admin/review). Keeping the single target here means the login page needs no role branch —
      // whatever role the session has, middleware picks the right landing page on the next request.
      // AA-1254: the page asked for before sign-in when there is one (returnTo, checked on the server).
      window.location.href = returnTo;
    } catch {
      setError(t("networkError"));
      setLoading(false);
    }
  };

  return (
    <div data-testid="login-page" style={{ minHeight:"100vh", display:"flex", alignItems:"center", justifyContent:"center", background:"var(--bg-primary)", fontFamily: FONT_SANS }}>
      <div style={{ background:"var(--bg-card)", border:"1px solid var(--border)", borderRadius:16, padding:SPACE["3xl"], width:380 }}>
        <div style={{ display:"flex", alignItems:"center", gap:SPACE.md, marginBottom:SPACE["2xl"] }}>
          {/* AA-605 — real Adventure Asia logo (was a gold "AA" tile). */}
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img src={LOGO_SRC} alt="Adventure Asia" width={52} height={33} style={{ width:52, height:"auto", display:"block" }} />
          <div>
            <div style={{ fontFamily: FONT_DISPLAY, fontWeight:600, color:"var(--text-primary)", fontSize:TYPE.h3 }}>{t("title")}</div>
            <div style={{ fontSize:TYPE.caption, color: K.muted }}>{t("subtitle")}</div>
          </div>
        </div>

        {/* AA-816: a plain link (full navigation) to the BFF route that starts auth code + PKCE. */}
        {cognitoAvailable ? (
          <a href={signInHref} data-testid="login-company-signin"
            style={{ display:"flex", alignItems:"center", justifyContent:"center", gap:SPACE.sm, width:"100%", padding:SPACE.md, background:"var(--brand-gold)", border:"none", borderRadius:BTN_RADIUS, color: K.onAccent, fontSize:TYPE.small, fontWeight:600, fontFamily: FONT_SANS, textDecoration:"none", cursor:"pointer" }}>
            <Mail size={14} /> {t("companySignIn")}
          </a>
        ) : (
          <div>
            <Button variant="ghost" size="lg" disabled style={{ width:"100%", gap:SPACE.sm }}>
              <Mail size={14} /> {t("companySignIn")}
            </Button>
            <div style={{ fontSize:TYPE.caption, color: K.muted, marginTop:SPACE.xs, textAlign:"center" as const }}>
              {t("companyOnlyHere")}
            </div>
          </div>
        )}
        {/* AA-816 (S242): say up front what happens next, so the hand-off to the sign-in page is expected. */}
        {cognitoAvailable && (
          <div style={{ fontSize:TYPE.caption, color: K.muted, marginTop:SPACE.sm, textAlign:"center" as const, lineHeight:1.5 }}>
            {t("codeByEmail", signInHost)}
          </div>
        )}
        {initialError && !error && <div role="alert" style={{ fontSize:TYPE.caption, color: K.danger, marginTop:SPACE.sm }}>{t(initialError)}</div>}
        {/* AA-1366: an administrator without an authenticator sets one up on the Security page (a fresh sign-in there). */}
        {initialError === "errMfaRequired" && !error && (
          <a href="/security" data-testid="login-mfa-setup" style={{ display:"inline-block", fontSize:TYPE.caption, color: K.accentDeep, marginTop:SPACE.sm, fontWeight:600 }}>{t("setUpAuthenticator")}</a>
        )}

        {legacyEnabled && (
          <>
            <div style={{ display:"flex", alignItems:"center", gap:SPACE.sm, margin:`${space(5)} 0 ${SPACE.lg}` }}>
              <div style={{ flex:1, height:1, background:"var(--border)" }} />
              <div style={{ fontSize:TYPE.caption, color: K.muted, textTransform:"uppercase" as const, letterSpacing:1 }}>{t("orUsername")}</div>
              <div style={{ flex:1, height:1, background:"var(--border)" }} />
            </div>
            <div style={{ marginBottom:SPACE.md }}>
              <label style={{ fontSize:TYPE.caption, fontWeight:600, color: K.muted, textTransform:"uppercase" as const, letterSpacing:1, display:"block", marginBottom:SPACE.sm }}>{t("username")}</label>
              <div style={{ position:"relative" }}>
                <User size={13} style={{ position:"absolute", left:12, top:"50%", transform:"translateY(-50%)", color: K.muted }} />
                <Input type="text" value={username} onChange={e => { setUsername(e.target.value); setError(""); }}
                  placeholder={t("username")}
                  onKeyDown={e => e.key === "Enter" && !loading && login()}
                  invalid={!!error} style={{ width:"100%", padding:`0 ${SPACE.md} 0 ${SPACE["2xl"]}` }} />
              </div>
            </div>

            <div style={{ marginBottom:space(5) }}>
              <label style={{ fontSize:TYPE.caption, fontWeight:600, color: K.muted, textTransform:"uppercase" as const, letterSpacing:1, display:"block", marginBottom:SPACE.sm }}>{t("password")}</label>
              <div style={{ position:"relative" }}>
                <Lock size={13} style={{ position:"absolute", left:12, top:"50%", transform:"translateY(-50%)", color: K.muted }} />
                <Input type="password" value={password} onChange={e => { setPassword(e.target.value); setError(""); }}
                  placeholder="••••••••"
                  onKeyDown={e => e.key === "Enter" && !loading && login()}
                  invalid={!!error} style={{ width:"100%", padding:`0 ${SPACE.md} 0 ${SPACE["2xl"]}` }} />
              </div>
              {error && <div style={{ fontSize:TYPE.caption, color: K.danger, marginTop:SPACE.xs }}>{error}</div>}
            </div>

            <Button variant="primary" size="lg" onClick={login} disabled={loading} style={{ width:"100%", padding:SPACE.md }}>
              {loading ? t("connecting") : t("login")}
            </Button>
          </>
        )}

      </div>
    </div>
  );
}
