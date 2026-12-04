"use client";
// app/security/SecurityPanel.tsx — AA-1366: the Security page body (rendered by app/security/page.tsx).
// States, from GET /api/auth/security/status (always 200 with a kind):
//   signin_needed -> "Confirm it's you" (a fresh sign-in through /api/auth/security/start);
//   ready         -> account, authenticator (set up / replace / remove), password; "Done" ends the step-up session.
// The authenticator set-up: QR code + setup key -> 6-digit code (verify) -> password (first time only) -> turn on.
// A replace (new phone) is complete when its code is verified (the server answers done: true); set up vs replace is
// decided by the server at totp/start, not by this page.
// The QR code arrives as one SVG path from the BFF (lib/securityQr.ts); nothing is injected as HTML. Passwords and
// codes live only in this component's state and the request body of the step that needs them. S303 follow-up: every
// password input is a PasswordField (app/_kit/PasswordField.tsx) with a show / hide toggle.
import { useCallback, useEffect, useState } from "react";
import { KeyRound, ShieldCheck } from "lucide-react";
import { I18nProvider, useT } from "../_kit/core/useI18n";
import type { Lang } from "../_kit/core/i18n";
import { langStore } from "../_kit/i18n";
import { useThemeChoice } from "../_kit/useTheme";
import { Badge, Button, Field, Input, K, Modal, PageFrame, RADIUS, SPACE, Section, TYPE, mono } from "../_kit";
import { PasswordField } from "../_kit/PasswordField";
import { readPasswordPolicy, type PasswordPolicy } from "@/lib/passwordRules";
import { FormError, PasswordFields, usePasswordForm } from "./PasswordRules";
import { logoutNavigationTarget, LOGIN_PATH } from "@/lib/staffLogout";
import { SECURITY_MESSAGES as M, reasonMessage, type SecurityMessageKey } from "./messages";

type Status =
  | { kind: "loading" }
  | { kind: "signin_needed" }
  | { kind: "unavailable" }
  | {
      kind: "ready"; email: string | null; name: string | null; totpEnabled: boolean; totpPreferred: boolean;
      signedInWith: string[]; expiresAt: number; allowed: boolean; reason: string | null;
      /** The pool's password rules (S304 follow-up), or null when the CIS API could not read them. */
      passwordPolicy?: unknown;
    };

interface Answer {
  ok: boolean; reason?: string | null; rolledBack?: boolean | null; message?: string | null; recorded?: boolean; done?: boolean;
  /** password_rules: the rules the refused password broke (lib/passwordRules.ts RefusedRule). */
  failedRules?: string[];
}

async function post(path: string, body: Record<string, unknown> = {}): Promise<Answer & Record<string, unknown>> {
  try {
    const res = await fetch(`/api/auth/security/${path}`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
    });
    const data = (await res.json().catch(() => ({}))) as Answer & Record<string, unknown>;
    return { ...data, ok: res.ok && data.ok === true };
  } catch {
    return { ok: false, reason: "failed" };
  }
}

async function readSecurityStatus(): Promise<Status> {
  try {
    const res = await fetch("/api/auth/security/status", { cache: "no-store" });
    const data = await res.json();
    return data && typeof data.kind === "string" ? (data as Status) : { kind: "unavailable" };
  } catch {
    return { kind: "unavailable" };
  }
}

type CallbackStatus = "backend" | "no_access" | "stale" | null;
type Notice = { tone: "success" | "danger"; key: SecurityMessageKey; extra?: string | null };

// The notice a return from the step-up callback (/security?status=...) opens with.
const CALLBACK_NOTICES: Readonly<Record<string, SecurityMessageKey>> = {
  backend: "backendDown",
  no_access: "noAccess",
  stale: "staleSignIn",
};

function callbackNotice(callbackStatus: CallbackStatus): Notice | null {
  return callbackStatus ? { tone: "danger", key: CALLBACK_NOTICES[callbackStatus] } : null;
}

export default function SecurityPanel({ initialLang, callbackStatus }: { initialLang: Lang; callbackStatus: CallbackStatus }) {
  return (
    <I18nProvider store={langStore} initialLang={initialLang}>
      <SecurityBody callbackStatus={callbackStatus} />
    </I18nProvider>
  );
}

/** The notice of an answer: success (or "not recorded"), or the refusal's message. */
function noticeOf(a: Answer, okKey: SecurityMessageKey): Notice {
  if (a.ok) return { tone: a.recorded === false ? "danger" : "success", key: a.recorded === false ? "errNotRecorded" : okKey };
  return { tone: "danger", key: reasonMessage(a.reason, a.rolledBack), extra: a.reason === "password_rules" ? a.message : null };
}

function needsSignIn(a: Answer): boolean {
  return !a.ok && (a.reason === "signin_needed" || a.reason === "session_expired");
}

function SecurityBody({ callbackStatus }: { callbackStatus: CallbackStatus }) {
  const t = useT(M);
  useThemeChoice();
  const [status, setStatus] = useState<Status>({ kind: "loading" });
  const [notice, setNotice] = useState<Notice | null>(() => callbackNotice(callbackStatus));

  const [tick, setTick] = useState(0);
  const load = useCallback(() => setTick((n) => n + 1), []);
  useEffect(() => {
    let live = true;
    void readSecurityStatus().then((next) => { if (live) setStatus(next); });
    return () => { live = false; };
  }, [tick]);

  const show = (a: Answer, okKey: SecurityMessageKey) => {
    setNotice(noticeOf(a, okKey));
    if (needsSignIn(a)) load();
  };

  const end = async () => {
    await post("end");
    window.location.href = "/admin";
  };

  return (
    <PageFrame width={720} title={<span style={{ display: "inline-flex", alignItems: "center", gap: SPACE.sm }}><ShieldCheck size={22} /> {t("title")}</span>}
      documentTitle={t("title")} description={t("description")}
      breadcrumbs={[{ label: t("back"), href: "/admin" }, { label: t("title") }]}
      style={{ minHeight: "100vh", background: K.bg }} testId="security-page">
        {notice && <NoticeBox notice={notice} />}
        <StatusView status={status} load={load} show={show} onEnd={end} clearNotice={() => setNotice(null)} />
    </PageFrame>
  );
}

function NoticeBox({ notice }: { notice: Notice }) {
  const t = useT(M);
  const say = (key: SecurityMessageKey) => (t as unknown as (k: string) => string)(key);
  const danger = notice.tone === "danger";
  return (
    <div role={danger ? "alert" : "status"} data-testid="security-notice"
      style={{ padding: SPACE.md, borderRadius: RADIUS.md, border: `1px solid ${danger ? K.danger : K.success}`,
        color: danger ? K.danger : K.ink, fontSize: TYPE.small }}>
      {say(notice.key)}{notice.extra ? ` ${notice.extra}` : ""}
    </div>
  );
}

/** One view per status kind (loading, unavailable, sign-in needed, ready). */
function StatusView({ status, load, show, onEnd, clearNotice }: {
  status: Status; load: () => void; show: (a: Answer, ok: SecurityMessageKey) => void; onEnd: () => void; clearNotice: () => void;
}) {
  const t = useT(M);
  switch (status.kind) {
    case "loading":
      return <p style={{ color: K.muted }}>{t("loading")}</p>;
    case "unavailable":
      return (
        <Section title={t("title")}>
          <p style={{ marginTop: 0 }}>{t("unavailable")}</p>
          <Button onClick={() => void load()}>{t("retry")}</Button>
        </Section>
      );
    case "signin_needed":
      return (
        <Section title={t("signInTitle")} testId="security-signin">
          <p style={{ marginTop: 0, fontSize: TYPE.body }}>{t("signInBody")}</p>
          <Button variant="primary" onClick={() => { window.location.href = "/api/auth/security/start"; }}>{t("signInButton")}</Button>
        </Section>
      );
    case "ready":
      return <Ready status={status} reload={load} show={show} onEnd={onEnd} clearNotice={clearNotice} />;
    default:
      return null;
  }
}

type Ready = Extract<Status, { kind: "ready" }>;

function amrLabel(amr: string[]): SecurityMessageKey[] {
  const out: SecurityMessageKey[] = [];
  if (amr.includes("email_otp")) out.push("amrEmail");
  if (amr.includes("pwd")) out.push("amrPassword");
  if (amr.includes("otp")) out.push("amrTotp");
  return out;
}

function Ready({ status, reload, show, onEnd, clearNotice }: {
  status: Ready; reload: () => void; show: (a: Answer, ok: SecurityMessageKey) => void; onEnd: () => void; clearNotice: () => void;
}) {
  const t = useT(M);
  const [removing, setRemoving] = useState(false);
  const [justEnrolled, setJustEnrolled] = useState(false);
  const locked = !status.allowed;
  const policy = readPasswordPolicy(status.passwordPolicy);

  return (
    <>
      <AccountSection status={status} locked={locked} onEnd={onEnd} />
      <TotpSection status={status} locked={locked} policy={policy} reload={reload} show={show} clearNotice={clearNotice}
        justEnrolled={justEnrolled} setJustEnrolled={setJustEnrolled} onRemove={() => setRemoving(true)} />
      <Section title={t("passwordSectionTitle")} testId="security-password">
        {status.totpEnabled ? (
          <PasswordForm locked={locked} policy={policy} clearNotice={clearNotice} onDone={(a) => show(a, "passwordChanged")} />
        ) : (
          <p style={{ margin: 0, fontSize: TYPE.small, color: K.muted }}>{t("passwordNeedsTotp")}</p>
        )}
      </Section>

      <RemoveDialog open={removing} onClose={() => setRemoving(false)}
        onDone={async (a) => { show(a, "removeDone"); if (a.ok) { setRemoving(false); setJustEnrolled(false); reload(); } }} />
    </>
  );
}

function AccountSection({ status, locked, onEnd }: { status: Ready; locked: boolean; onEnd: () => void }) {
  const t = useT(M);
  const say = (key: SecurityMessageKey) => (t as unknown as (k: string) => string)(key);
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const id = window.setInterval(() => setNow(Date.now()), 30_000);
    return () => window.clearInterval(id);
  }, []);
  const minutes = Math.max(0, Math.round((status.expiresAt - now / 1000) / 60));
  return (
    <Section title={t("account")} testId="security-account"
      actions={<Button size="sm" onClick={onEnd}>{t("endSession")}</Button>}>
      <div style={{ display: "grid", gap: SPACE.xs, fontSize: TYPE.small }}>
        <div><strong>{status.name ?? status.email}</strong>{status.name && status.email ? ` · ${status.email}` : ""}</div>
        <div style={{ color: K.muted }}>
          {t("signedInWith")}: {amrLabel(status.signedInWith).map((k) => say(k)).join(" + ") || "—"}
        </div>
        <div style={{ color: K.muted }}>{t("sessionLeft", minutes)}</div>
        {locked && (
          <div role="note" style={{ color: K.amber }}>{t(status.reason === "preview_session" ? "previewSession" : "testAccount")}</div>
        )}
      </div>
    </Section>
  );
}

function TotpSection({ status, locked, policy, reload, show, clearNotice, justEnrolled, setJustEnrolled, onRemove }: {
  status: Ready; locked: boolean; policy: PasswordPolicy | null; reload: () => void; show: (a: Answer, ok: SecurityMessageKey) => void;
  clearNotice: () => void; justEnrolled: boolean; setJustEnrolled: (v: boolean) => void; onRemove: () => void;
}) {
  const t = useT(M);
  const [enrolling, setEnrolling] = useState(false);
  const on = status.totpEnabled;
  return (
    <Section title={t("totpTitle")} testId="security-totp"
      actions={<Badge tone={on ? "success" : "neutral"}>{on ? t("totpOn") : t("totpOff")}</Badge>}>
      <p style={{ marginTop: 0, fontSize: TYPE.small }}>{on ? t("totpOnBody") : t("totpOffBody")}</p>
      {justEnrolled && (
        <div style={{ marginBottom: SPACE.md }}>
          <Button variant="primary" onClick={() => void signOutEverywhere()}>{t("signOutNow")}</Button>
        </div>
      )}
      {enrolling ? (
        <EnrolFlow policy={policy}
          onCancel={() => setEnrolling(false)}
          onDone={async (a) => {
            show(a, on ? "replaceDone" : "enrolDone");
            if (a.ok) { setEnrolling(false); setJustEnrolled(!on); reload(); }
          }}
          onError={(a) => show(a, "errFailed")} clearNotice={clearNotice} />
      ) : (
        <TotpActions on={on} locked={locked}
          onStart={() => { clearNotice(); setEnrolling(true); }}
          onRemove={() => { clearNotice(); onRemove(); }} />
      )}
    </Section>
  );
}

function TotpActions({ on, locked, onStart, onRemove }: {
  on: boolean; locked: boolean; onStart: () => void; onRemove: () => void;
}) {
  const t = useT(M);
  return (
    <div style={{ display: "flex", flexWrap: "wrap", gap: SPACE.sm }}>
      <Button variant={on ? "secondary" : "primary"} disabled={locked} onClick={onStart}>
        {on ? t("totpReset") : t("totpSetUp")}
      </Button>
      {on && (
        <Button variant="danger" disabled={locked} onClick={onRemove}>{t("totpRemove")}</Button>
      )}
    </div>
  );
}

async function signOutEverywhere() {
  await post("end");
  let target = LOGIN_PATH;
  try {
    const res = await fetch("/api/auth/admin-logout", { method: "POST" });
    const data = await res.json().catch(() => ({}));
    target = logoutNavigationTarget(data.redirect);
  } catch { /* fall back to /login */ }
  window.location.href = target;
}

function QrCode({ size, path, label }: { size: number; path: string; label: string }) {
  return (
    <svg viewBox={`0 0 ${size} ${size}`} width={208} height={208} role="img" aria-label={label} shapeRendering="crispEdges"
      style={{ background: "white", borderRadius: RADIUS.sm, border: `1px solid ${K.line}` }} data-testid="security-qr">
      {/* Black on white in both themes on purpose: authenticator apps scan that contrast reliably. */}
      <rect width={size} height={size} fill="white" />
      <path d={path} fill="black" />
    </svg>
  );
}

function EnrolFlow({ policy, onCancel, onDone, onError, clearNotice }: {
  policy: PasswordPolicy | null; onCancel: () => void; onDone: (a: Answer) => void; onError: (a: Answer) => void; clearNotice: () => void;
}) {
  const t = useT(M);
  const say = (key: SecurityMessageKey) => (t as unknown as (k: string) => string)(key);
  const [setup, setSetup] = useState<{ setupKey: string; qr: { size: number; path: string } } | null>(null);
  const [code, setCode] = useState("");
  const [verified, setVerified] = useState(false);
  const pw = usePasswordForm(policy, false);
  const [busy, setBusy] = useState(false);
  const [copied, setCopied] = useState(false);
  const [fieldError, setFieldError] = useState<SecurityMessageKey | null>(null);

  useEffect(() => {
    let live = true;
    void post("totp/start").then((a) => {
      if (!live) return;
      if (a.ok && typeof a.setupKey === "string" && a.qr && typeof a.qr === "object") {
        setSetup({ setupKey: a.setupKey, qr: a.qr as { size: number; path: string } });
      } else {
        onError(a);
        onCancel();
      }
    });
    return () => { live = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- one secret per opening of the flow
  }, []);


  const verify = async () => {
    clearNotice();
    setFieldError(null);
    if (!/^\d{6}$/.test(code.replace(/\s+/g, ""))) { setFieldError("errCodeFormat"); return; }
    setBusy(true);
    const a = await post("totp/verify", { code });
    if (!a.ok) {
      setBusy(false);
      setCode("");
      if (a.reason === "code_refused" || a.reason === "code_format") setFieldError(reasonMessage(a.reason));
      else if (a.reason === "state_changed" || a.reason === "start_again") { onError(a); onCancel(); }
      else onError(a);
      return;
    }
    setBusy(false);
    // A replace is complete once its code is verified; a first set-up continues with the password.
    if (a.done) onDone(a);
    else setVerified(true);
  };

  const turnOn = async () => {
    clearNotice();
    if (!pw.check()) return;
    setBusy(true);
    const { current, next } = pw.value;
    const a = await post("totp/finish", { newPassword: next, ...(current ? { currentPassword: current } : {}) });
    setBusy(false);
    // A refusal about the password (rules, wrong or unknown current password, too many attempts) stays next to the
    // fields: the verified code is still good, so the person fixes the password and presses the button again.
    if (!a.ok && !a.rolledBack && pw.refused(a.reason, a.failedRules)) return;
    onDone(a);
  };

  if (!setup) return <p style={{ color: K.muted, fontSize: TYPE.small }}>{t("loading")}</p>;
  return (
    <div style={{ display: "grid", gridTemplateColumns: "minmax(0, 1fr)", gap: SPACE.lg }} data-testid="security-enrol">
      {!verified && (
        <>
          <div>
            <h3 style={{ margin: `0 0 ${SPACE.xs}`, fontSize: TYPE.body }}>{t("scanTitle")}</h3>
            <p style={{ margin: `0 0 ${SPACE.sm}`, fontSize: TYPE.small, color: K.muted }}>{t("scanBody")}</p>
            <QrCode size={setup.qr.size} path={setup.qr.path} label={t("qrAlt")} />
            <p style={{ margin: `${SPACE.sm} 0 ${SPACE.xs}`, fontSize: TYPE.small, color: K.muted }}>{t("manualKey")}</p>
            <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: SPACE.sm }}>
              <code data-testid="security-setup-key" style={{ fontFamily: mono, fontSize: TYPE.small, wordBreak: "break-all" }}>{setup.setupKey}</code>
              <Button size="sm" variant="ghost" onClick={() => {
                void navigator.clipboard?.writeText(setup.setupKey.replace(/\s+/g, "")).then(() => setCopied(true), () => setCopied(false));
              }}>
                <KeyRound size={13} /> {copied ? t("copied") : t("copyKey")}
              </Button>
            </div>
          </div>
          <div>
            <h3 style={{ margin: `0 0 ${SPACE.xs}`, fontSize: TYPE.body }}>{t("codeTitle")}</h3>
            <div style={{ display: "flex", flexWrap: "wrap", alignItems: "flex-end", gap: SPACE.sm }}>
              <Field label={t("codeLabel")} hint={t("codeHint")} error={fieldError ? say(fieldError) : undefined} style={{ minWidth: 0, flex: "1 1 200px" }}>
                <Input value={code} inputMode="numeric" autoComplete="one-time-code" maxLength={7}
                  onChange={(e) => setCode(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter") void verify(); }} />
              </Field>
              <Button variant="primary" disabled={busy} onClick={() => void verify()}>{t("verify")}</Button>
              <Button variant="ghost" disabled={busy} onClick={onCancel}>{t("cancel")}</Button>
            </div>
          </div>
        </>
      )}
      {verified && (
        <div>
          <h3 style={{ margin: `0 0 ${SPACE.xs}`, fontSize: TYPE.body }}>{t("passwordTitle")}</h3>
          <p style={{ margin: `0 0 ${SPACE.sm}`, fontSize: TYPE.small, color: K.muted }}>{t("passwordBody")}</p>
          <div style={{ display: "grid", gridTemplateColumns: "minmax(0, 1fr)", gap: SPACE.sm, maxWidth: 420 }}>
            <PasswordFields form="totp" value={pw.value} onChange={pw.onChange} errors={pw.errors} policy={policy}
              currentLabel={t("currentPasswordOptional")} currentHint={t("currentPasswordHint")} currentRequired={false} />
            <FormError error={pw.errors.form} policy={policy} testId="security-totp-form-error" />
            <div style={{ display: "flex", gap: SPACE.sm }}>
              <Button variant="primary" disabled={busy} onClick={() => void turnOn()}>{t("turnOn")}</Button>
              <Button variant="ghost" disabled={busy} onClick={onCancel}>{t("cancel")}</Button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

function PasswordForm({ locked, policy, clearNotice, onDone }: {
  locked: boolean; policy: PasswordPolicy | null; clearNotice: () => void; onDone: (a: Answer) => void;
}) {
  const t = useT(M);
  const pw = usePasswordForm(policy, true);
  const [busy, setBusy] = useState(false);
  // The Save button stays enabled: pressing it with something missing shows every inline error at once.
  const save = async () => {
    clearNotice();
    if (!pw.check()) return;
    setBusy(true);
    const a = await post("password", { currentPassword: pw.value.current, newPassword: pw.value.next });
    setBusy(false);
    if (!a.ok && pw.refused(a.reason, a.failedRules)) return;
    if (a.ok) pw.reset();
    onDone(a);
  };
  return (
    <div style={{ display: "grid", gridTemplateColumns: "minmax(0, 1fr)", gap: SPACE.sm, maxWidth: 420 }}>
      <p style={{ margin: 0, fontSize: TYPE.small, color: K.muted }}>{t("passwordSectionBody")}</p>
      <PasswordFields form="password" value={pw.value} onChange={pw.onChange} errors={pw.errors} policy={policy}
        disabled={locked} currentLabel={t("currentPassword")} currentRequired />
      <FormError error={pw.errors.form} policy={policy} testId="security-password-form-error" />
      <div><Button variant="primary" disabled={busy || locked} onClick={() => void save()}>{t("savePassword")}</Button></div>
    </div>
  );
}

function RemoveDialog({ open, onClose, onDone }: { open: boolean; onClose: () => void; onDone: (a: Answer) => void }) {
  const t = useT(M);
  const say = (key: SecurityMessageKey) => (t as unknown as (k: string) => string)(key);
  const [current, setCurrent] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<SecurityMessageKey | null>(null);
  const confirm = async () => {
    setError(null);
    if (!current) { setError("errCurrentNeeded"); return; }
    setBusy(true);
    const a = await post("totp/remove", { currentPassword: current, confirm: true });
    setBusy(false);
    setCurrent("");
    if (!a.ok && a.reason === "current_password_wrong") { setError("errCurrentPassword"); return; }
    if (!a.ok && a.reason === "rate_limited") { setError("errRateLimited"); return; }
    onDone(a);
  };
  return (
    <Modal open={open} onClose={onClose} title={t("removeTitle")} testId="security-remove"
      footer={
        <div style={{ display: "flex", justifyContent: "flex-end", gap: SPACE.sm }}>
          <Button variant="ghost" onClick={onClose} disabled={busy}>{t("cancel")}</Button>
          <Button variant="danger" onClick={() => void confirm()} disabled={busy}>{t("removeConfirm")}</Button>
        </div>
      }>
      <p style={{ marginTop: 0, fontSize: TYPE.small }}>{t("removeBody")}</p>
      <PasswordField label={t("currentPassword")} required error={error ? say(error) : undefined} testId="security-remove-current"
        autoComplete="current-password" value={current} onChange={(e) => setCurrent(e.target.value)} />
    </Modal>
  );
}
