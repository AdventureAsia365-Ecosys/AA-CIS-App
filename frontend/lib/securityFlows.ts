// frontend/lib/securityFlows.ts
// AA-1366 (root ADR 0006d) — the self-service Security page's Amazon Cognito steps, as pure functions over an injected
// `call(operation, body)` (the server-only wiring is lib/cognitoSelfService.ts). Every call uses the staff member's
// own step-up access token (scope aws.cognito.signin.user.admin, never held by the everyday session); no AWS
// credential, no admin API.
//
// The one invariant these flows keep (AA-CIS-Infra identity.tf, root ADR 0006c): a staff member never ends up with a
// usable password WITHOUT an authenticator. MFA is optional on the WORKFORCE pool, so a password alone would sign in
// (amr ["pwd"]), bypassing "staff sign in with an e-mail code, administrators with password + authenticator code".
//   - enrol (no authenticator yet): verify the code, set the chosen password, turn the authenticator on; if turning it
//     on fails, the chosen password is replaced at once by a random one nobody knows (the person keeps the e-mail
//     code). A person whose password nobody knows (after a remove, a rolled-back enrolment or the terminal tool's
//     undo) cannot set a new one here: ChangePassword needs the previous password whenever the user has one, and the
//     pool allows no self-service reset (account recovery admin_only). That ends as "password_unknown" (the tech
//     lead's staff-totp-enroll tool sets it up), never as a wrong-password refusal;
//   - change password: only while the authenticator is on;
//   - remove: the password is first replaced by a random one nobody knows (this also proves the current password),
//     then the authenticator is turned off; if that fails, the old password is put back (authenticator still on);
//   - reset (new phone): the new authenticator replaces the old one the moment its first code is verified (Cognito
//     drops the old one then); the setting is only re-applied afterwards and the password stays.
// No imports: testable with node --test.

export type CognitoCall = (operation: string, body: Record<string, unknown>) => Promise<Record<string, unknown>>;

/** An error answer of the Cognito user API: `type` is the exception name (CodeMismatchException, ...). */
export class CognitoApiError extends Error {
  readonly type: string;
  readonly status: number;
  constructor(type: string, message: string, status: number) {
    super(message || type);
    this.type = type;
    this.status = status;
  }
}

/** What the page can tell the person (keys of the page's messages). */
export type SecurityReason =
  | "code_refused"            // the 6-digit code was not accepted
  | "current_password_wrong"  // ChangePassword: the current password is not right
  | "password_unknown"        // first enrolment: the account has a password nobody knows (needs the tech lead's tool)
  | "password_rules"          // the new password breaks the pool's password rules (message from Cognito)
  | "rate_limited"            // too many attempts: wait a few minutes
  | "session_expired"         // the step-up session ended (token expired or revoked): confirm it's you again
  | "failed";                 // anything else (Cognito did not answer, an unexpected error)

export interface SecurityStatus {
  email: string | null;
  totpEnabled: boolean;
  totpPreferred: boolean;
}

/** The audit events of the Security page (CIS API api/core/staff_security.py EVENTS). */
export type SecurityEvent =
  | "step_up" | "password_changed" | "totp_enrolled" | "totp_reset" | "totp_removed" | "totp_code_refused" | "password_refused";
export type SecurityOutcome = "ok" | "refused" | "failed" | "rolled_back";

export type FlowResult =
  | { ok: true }
  | { ok: false; reason: SecurityReason; cognitoError?: string; message?: string; rolledBack?: boolean };

/** The exception name of a Cognito error type ("com.amazonaws...#CodeMismatchException" -> "CodeMismatchException"). */
export function errorName(type: string): string {
  const hash = type.lastIndexOf("#");
  const colon = type.indexOf(":");
  let name = hash >= 0 ? type.slice(hash + 1) : type;
  if (colon >= 0 && hash < 0) name = name.slice(0, colon);
  return name.trim();
}

// Cognito exception name -> reason, for the exceptions whose meaning does not depend on the step.
const FIXED_REASONS: Readonly<Record<string, SecurityReason>> = {
  CodeMismatchException: "code_refused",
  EnableSoftwareTokenMFAException: "code_refused",
  ExpiredCodeException: "code_refused",
  InvalidPasswordException: "password_rules",
  PasswordHistoryPolicyViolationException: "password_rules",
  LimitExceededException: "rate_limited",
  TooManyRequestsException: "rate_limited",
  TooManyFailedAttemptsException: "rate_limited",
};

export function reasonOf(error: unknown, context: "code" | "password" | "other" = "other"): SecurityReason {
  if (!(error instanceof CognitoApiError)) return "failed";
  const name = errorName(error.type);
  const fixed = Object.hasOwn(FIXED_REASONS, name) ? FIXED_REASONS[name] : undefined;
  if (fixed) return fixed;
  if (name === "NotAuthorizedException") {
    // On ChangePassword this is the wrong current password; anywhere else the token itself is refused.
    return context === "password" && !/token/i.test(error.message) ? "current_password_wrong" : "session_expired";
  }
  if (name === "InvalidParameterException") return context === "code" ? "code_refused" : "failed";
  return "failed";
}

function refused(error: unknown, context: "code" | "password" | "other"): FlowResult {
  const reason = reasonOf(error, context);
  const out: FlowResult = { ok: false, reason };
  if (error instanceof CognitoApiError) {
    out.cognitoError = errorName(error.type);
    // Cognito's own wording of its password rules is the most precise message for the person.
    if (reason === "password_rules") out.message = error.message;
  }
  return out;
}

/**
 * The audit event and outcome of a finished step (pure): a refused code is always totp_code_refused, a refused
 * password always password_refused; anything else keeps the step's own event with outcome failed / rolled_back.
 */
export function auditOf(result: FlowResult, event: SecurityEvent): { event: SecurityEvent; outcome: SecurityOutcome } {
  if (result.ok) return { event, outcome: "ok" };
  if (result.reason === "code_refused") return { event: "totp_code_refused", outcome: "refused" };
  if (result.reason === "current_password_wrong" || result.reason === "password_rules" || result.reason === "password_unknown") {
    return { event: "password_refused", outcome: "refused" };
  }
  if (result.reason === "rate_limited") return { event, outcome: "refused" };
  return { event, outcome: result.rolledBack ? "rolled_back" : "failed" };
}

/** Audit reason codes (closed set): each value is a constant of this table, never a string read from a result. */
const AUDIT_REASONS: Readonly<Record<string, string>> = {
  code_refused: "code_refused",
  current_password_wrong: "current_password_wrong",
  password_unknown: "password_unknown",
  password_rules: "password_rules",
  rate_limited: "rate_limited",
  session_expired: "session_expired",
  failed: "failed",
  preference_reapply_failed: "preference_reapply_failed",
};

/** Cognito exception names an audit row may name; any other name is recorded as "other". */
const AUDIT_COGNITO_ERRORS: Readonly<Record<string, string>> = Object.fromEntries(
  [
    ...Object.keys(FIXED_REASONS), "NotAuthorizedException", "InvalidParameterException", "ResourceNotFoundException",
    "UserNotFoundException", "SoftwareTokenMFANotFoundException", "InternalErrorException", "ForbiddenException",
  ].map((name) => [name, name]),
);

/**
 * The detail of an audit row (pure): the step, and for a failure its reason code and Cognito exception name, each
 * taken from a fixed table. Nothing the person typed (a password, a code) and no free text (Cognito's message) can
 * reach the row or the signed body sent to the CIS API.
 */
export function auditDetail(step: string, reason?: string | null, cognitoError?: string | null): Record<string, string> {
  const detail: Record<string, string> = { step };
  if (reason) detail.reason = Object.hasOwn(AUDIT_REASONS, reason) ? AUDIT_REASONS[reason] : "failed";
  if (reason && cognitoError) {
    detail.cognito_error = Object.hasOwn(AUDIT_COGNITO_ERRORS, cognitoError) ? AUDIT_COGNITO_ERRORS[cognitoError] : "other";
  }
  return detail;
}

// ── Reads ──────────────────────────────────────────────────────────────────────────────────────────────────────────
export async function readStatus(call: CognitoCall, accessToken: string): Promise<SecurityStatus> {
  const user = await call("GetUser", { AccessToken: accessToken });
  const attrs = Array.isArray(user.UserAttributes) ? (user.UserAttributes as { Name?: unknown; Value?: unknown }[]) : [];
  const email = attrs.find((a) => a.Name === "email")?.Value;
  const mfa = Array.isArray(user.UserMFASettingList) ? (user.UserMFASettingList as unknown[]) : [];
  return {
    email: typeof email === "string" ? email : null,
    totpEnabled: mfa.includes("SOFTWARE_TOKEN_MFA"),
    totpPreferred: user.PreferredMfaSetting === "SOFTWARE_TOKEN_MFA",
  };
}

// ── Authenticator ──────────────────────────────────────────────────────────────────────────────────────────────────
/** A new authenticator secret for this user (shown once as a QR code and a setup key). */
export async function startTotp(call: CognitoCall, accessToken: string): Promise<string> {
  const res = await call("AssociateSoftwareToken", { AccessToken: accessToken });
  const secret = res.SecretCode;
  if (typeof secret !== "string" || !/^[A-Z2-7]+=*$/.test(secret)) throw new CognitoApiError("BadSecret", "no secret", 500);
  return secret;
}

/** True when `code` is six digits (spaces allowed). */
export function normaliseCode(code: unknown): string | null {
  if (typeof code !== "string") return null;
  const c = code.replace(/\s+/g, "");
  return /^\d{6}$/.test(c) ? c : null;
}

/** Checks the first code of the new authenticator. Nothing is switched on yet. */
export async function verifyTotp(call: CognitoCall, accessToken: string, code: string): Promise<FlowResult> {
  try {
    const res = await call("VerifySoftwareToken", { AccessToken: accessToken, UserCode: code, FriendlyDeviceName: "authenticator" });
    if (res.Status === "SUCCESS") return { ok: true };
    return { ok: false, reason: "code_refused" };
  } catch (e) {
    return refused(e, "code");
  }
}

const TOTP_ON = { SoftwareTokenMfaSettings: { Enabled: true, PreferredMfa: true } };
const TOTP_OFF = { SoftwareTokenMfaSettings: { Enabled: false, PreferredMfa: false } };

/**
 * Reset (new phone): the verified code already made the new authenticator the one that works; this only re-applies
 * the "on and preferred" setting. The password is never touched.
 */
export async function reapplyTotp(call: CognitoCall, accessToken: string): Promise<FlowResult> {
  try {
    await call("SetUserMFAPreference", { AccessToken: accessToken, ...TOTP_ON });
    return { ok: true };
  } catch (e) {
    return refused(e, "other");
  }
}

/** True when ChangePassword refused a call without PreviousPassword because the user does have a password. */
function previousPasswordRequired(error: unknown): boolean {
  if (!(error instanceof CognitoApiError)) return false;
  const name = errorName(error.type);
  if (name === "InvalidParameterException") return true;
  return name === "NotAuthorizedException" && !/token/i.test(error.message);
}

/**
 * First enrolment: turns the verified authenticator on. `newPassword` is set first (with `currentPassword` when the
 * person typed one), then the authenticator; a failure of the second step replaces the chosen password by
 * `unknownPassword`. Without `currentPassword`, a refusal that means "this user has a password" is `password_unknown`.
 */
export async function finishTotp(
  call: CognitoCall,
  accessToken: string,
  opts: { newPassword?: string; currentPassword?: string; unknownPassword: () => string },
): Promise<FlowResult> {
  if (!opts.newPassword) return { ok: false, reason: "password_rules" };
  try {
    await call("ChangePassword", {
      AccessToken: accessToken,
      ProposedPassword: opts.newPassword,
      ...(opts.currentPassword ? { PreviousPassword: opts.currentPassword } : {}),
    });
  } catch (e) {
    if (!opts.currentPassword && previousPasswordRequired(e)) {
      return { ok: false, reason: "password_unknown", cognitoError: errorName((e as CognitoApiError).type) };
    }
    return refused(e, "password");
  }
  try {
    await call("SetUserMFAPreference", { AccessToken: accessToken, ...TOTP_ON });
    return { ok: true };
  } catch (e) {
    const out = refused(e, "other");
    try {
      await call("ChangePassword", { AccessToken: accessToken, PreviousPassword: opts.newPassword, ProposedPassword: opts.unknownPassword() });
      return { ...out, ok: false, rolledBack: true } as FlowResult;
    } catch {
      return { ...out, ok: false, rolledBack: false } as FlowResult;
    }
  }
}

// ── Password ───────────────────────────────────────────────────────────────────────────────────────────────────────
/** Changes the password. The caller checks first that the authenticator is on (the invariant above). */
export async function changePassword(call: CognitoCall, accessToken: string, currentPassword: string, newPassword: string): Promise<FlowResult> {
  try {
    await call("ChangePassword", { AccessToken: accessToken, PreviousPassword: currentPassword, ProposedPassword: newPassword });
    return { ok: true };
  } catch (e) {
    return refused(e, "password");
  }
}

/**
 * Removes the authenticator: the password becomes `unknownPassword` (proves the current one), then the authenticator
 * goes off. The person signs in with the e-mail code again. If turning it off fails, the current password is put back.
 * Setting an authenticator up again later ends as `password_unknown` (finishTotp): the page warns before removing.
 */
export async function removeTotp(call: CognitoCall, accessToken: string, currentPassword: string, unknownPassword: () => string): Promise<FlowResult> {
  const unknown = unknownPassword();
  try {
    await call("ChangePassword", { AccessToken: accessToken, PreviousPassword: currentPassword, ProposedPassword: unknown });
  } catch (e) {
    return refused(e, "password");
  }
  try {
    await call("SetUserMFAPreference", { AccessToken: accessToken, ...TOTP_OFF });
    return { ok: true };
  } catch (e) {
    const out = refused(e, "other");
    try {
      await call("ChangePassword", { AccessToken: accessToken, PreviousPassword: unknown, ProposedPassword: currentPassword });
      return { ...out, ok: false, rolledBack: true } as FlowResult;
    } catch {
      return { ...out, ok: false, rolledBack: false } as FlowResult;
    }
  }
}

// ── A password nobody knows ────────────────────────────────────────────────────────────────────────────────────────
const LOWER = "abcdefghijkmnopqrstuvwxyz";
const UPPER = "ABCDEFGHJKLMNPQRSTUVWXYZ";
const DIGIT = "23456789";
const SYMBOL = "!#$%&*+-=?@^_~";
const UNKNOWN_PASSWORD_LENGTH = 64; // technical-constant: far above any pool minimum, below Cognito's 256 maximum

/**
 * A random password with every character class (any WORKFORCE password policy accepts it), never shown or stored:
 * the "unknown password" of the remove / rollback steps (the AA-CIS-Infra staff-totp-enroll tool does the same).
 * `random(n)` returns n random bytes (crypto.getRandomValues in the routes).
 */
export function unknownPassword(random: (n: number) => Uint8Array): string {
  const all = LOWER + UPPER + DIGIT + SYMBOL;
  const bytes = random(UNKNOWN_PASSWORD_LENGTH);
  const pick = (set: string, b: number) => set[b % set.length];
  const chars = [pick(LOWER, bytes[0]), pick(UPPER, bytes[1]), pick(DIGIT, bytes[2]), pick(SYMBOL, bytes[3])];
  for (let i = 4; i < UNKNOWN_PASSWORD_LENGTH; i++) chars.push(pick(all, bytes[i]));
  return chars.join("");
}
