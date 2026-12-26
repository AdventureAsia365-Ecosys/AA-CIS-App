"use client";
// app/admin/platform/staff/DirectoryHealth.tsx
// AA-816 (S242 C7) — "Directory health" callout on Platform › Staff: the latest staff directory reconcile
// report (job staff_directory_reconcile, daily + on demand). Report only: it compares the WORKFORCE pool
// (Cognito sign-in) with the staff rows and shows drift and cutover readiness; nothing here changes
// Cognito or the directory.
//
// API: GET /api/admin/platform/staff-directory/health and POST …/reconcile (backend
// api/routers/admin_platform.py, staff.read = admin; BFF API_READ_RULES "platform").
// S243 — readiness is recomputed from the staff rows on every load (`readiness_now`), so it agrees with the
// page header right after a disable or invite; only the sign-in comparison (Cognito drift) is "as of" the last check.
// S253 — Dev only: the E2E test accounts root ADR 0006a allows (A10, A10a, A10b; A10c since AA-1031) come in
// `known_e2e_exceptions`, each with its ADR clause; they are listed in their own block and are not counted in "to
// check". An E2E address with any other group set stays a finding.
// AA-1031 — the CRM roles are compared with the crm-* sign-in groups (finding kind `crm_role`); a report made before
// the database update for CRM roles says `crm_compared: false`, shown as one muted line.

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { RefreshCw } from "lucide-react";
import {
  Badge, Button, Callout, K, ReadOnlyNote, apiGet, apiSend, sans, useCanWrite, useFormat, useT, type CalloutTone, SPACE, TYPE,
} from "../../../_kit";
import type { Translator } from "../../../_kit/core/i18n";
import { HEALTH, HEALTH_KIND, HEALTH_REASON } from "./messages";

interface Finding {
  email?: string | null;
  username?: string | null;
  reason?: string;
  kind?: string;
  status?: string;
  directory?: string | null;
  cognito?: string | string[] | null;
  row_username?: string | null;
}

interface Report {
  checked_at?: string;
  trigger?: string;
  drift_total: number;
  counts: Record<string, number>;
  cognito_without_row: Finding[];
  rows_unknown_to_cognito: Finding[];
  group_drift: Finding[];
  status_findings: Finding[];
  // Created, no password set (FORCE_CHANGE_PASSWORD): normal with email-code sign-in, not drift.
  // Optional: reports stored before this field existed do not have it.
  pending_first_sign_in?: Finding[];
  readiness: {
    ready: boolean;
    active_rows: number;
    missing_email: string[];
    missing_cognito_sub: string[];
  };
  breakglass: { email: string; present: boolean; issues: string[] };
  groups_missing: string[];
  // Dev only, not counted in drift_total. Optional: reports stored before S253 do not have them.
  known_e2e_enabled?: boolean;
  known_e2e_exceptions?: KnownE2E[];
  // AA-1031. Optional: reports stored before it do not have it.
  crm_compared?: boolean;
}

interface KnownE2E {
  email: string | null;
  username: string;
  status: string;
  enabled: boolean;
  groups: string[];
  /** e.g. "ADR 0006a A10a" */
  clause: string;
  reason: string;
  row_username: string | null;
  /** the report categories this account is left out of (e.g. cognito_without_row); empty = checked like any account */
  exempt_from: string[];
}

interface JobRef {
  job_id: string;
  status: string;
  created_at: string | null;
  finished_at: string | null;
}

type Readiness = Report["readiness"];

interface HealthResp {
  /** readiness from the staff rows right now (null when it could not be read: fall back to the report's) */
  readiness_now?: (Readiness & { as_of: string }) | null;
  latest: (JobRef & { result: Report }) | null;
  active: JobRef | null;
  last_failed: (JobRef & { error: string | null }) | null;
}

// Under the "platform-staff" prefix: every staff write (StaffManage invalidates ["platform-staff"]) refetches this
// panel too, so the live readiness follows a disable or invite at once (S243).
const HEALTH_KEY = ["platform-staff", "directory-health"] as const;

/** The health card's words in the UI language: findings, reasons and finding kinds (an unknown code as sent). */
interface Words {
  t: Translator<typeof HEALTH.en>;
  reason: (code: string | undefined) => string;
  kind: (code: string | undefined) => string;
}

function useWords(): Words {
  const t = useT(HEALTH);
  const reasons = useT(HEALTH_REASON) as unknown as (k: string) => string;
  const kinds = useT(HEALTH_KIND) as unknown as (k: string) => string;
  return {
    t,
    reason: (code) => (code && Object.hasOwn(HEALTH_REASON.en, code) ? reasons(code) : code ?? ""),
    kind: (code) => (code && Object.hasOwn(HEALTH_KIND.en, code) ? kinds(code) : code ?? ""),
  };
}

function knownLine(k: KnownE2E, { t }: Words): string {
  const where = k.exempt_from.length
    ? k.exempt_from.map((c) => (c === "cognito_without_row" ? t("exemptNoRow") : c)).join(", ")
    : t("checkedLike", k.row_username ?? "?");
  const state = k.enabled ? "" : t("signInDisabled");
  return `${k.groups.join(", ") || t("noGroups")} (${where}${state})`;
}

function who(f: Finding, unknown = "unknown"): string {
  return f.email || f.username || f.row_username || unknown;
}

function show(v: Finding["cognito"], none: string): string {
  if (Array.isArray(v)) return v.join(", ");
  return v ?? none;
}

function findingLines(r: Report, w: Words): string[] {
  const { t } = w;
  const name = (f: Finding) => who(f, t("unknown"));
  const lines: string[] = [];
  for (const f of r.cognito_without_row) lines.push(`${name(f)}: ${w.reason(f.reason)}`);
  for (const f of r.rows_unknown_to_cognito) lines.push(`${name(f)}: ${w.reason(f.reason)}`);
  for (const f of r.group_drift) {
    const label = w.kind(f.kind);
    if (f.kind === "cognito_disabled") lines.push(t("activeAccount", name(f), label));
    else if (f.kind === "email") {
      lines.push(t("emailDrift", f.username ?? name(f), f.directory ?? t("none"), show(f.cognito, t("none"))));
    } else lines.push(t("groupDrift", name(f), label, f.directory ?? t("none"), show(f.cognito, t("none"))));
  }
  for (const f of r.status_findings) lines.push(t("statusFinding", name(f), f.status ?? ""));
  for (const i of r.breakglass.issues) lines.push(t("breakGlass", r.breakglass.email, i));
  for (const g of r.groups_missing) lines.push(t("groupMissing", g));
  return lines;
}

/** "Check now" enqueues a reconcile job (a POST). AA-1215: not for a read-only session (view-as, read-only role, Dev
 *  E2E identity), which the API refuses anyway: the kit read-only line instead. */
function CheckNow({ running, onCheck, t }: { running: boolean; onCheck: () => void; t: Words["t"] }) {
  const mayCheck = useCanWrite("staff.read");   // the reconcile POST's capability (api/core/staff_authz.py)
  if (!mayCheck) return <ReadOnlyNote testId="directory-health-read-only" />;
  return (
    <Button variant="secondary" size="sm" onClick={onCheck} disabled={running} title={t("checkTitle")}>
      <RefreshCw size={13} /> {running ? t("checking") : t("checkNow")}
    </Button>
  );
}

function useHealth() {
  return useQuery({
    queryKey: HEALTH_KEY,
    queryFn: () => apiGet<HealthResp>("/api/admin/platform/staff-directory/health"),
    staleTime: 60_000,
    // While a check is queued or running, look again every 5 s until it finishes.
    refetchInterval: (q) => (q.state.data?.active ? 5_000 : false),
  });
}

interface Verdict {
  tone: CalloutTone;
  /** One line: "Directory health: In sync". */
  line: string;
  /** Someone has to look: the callout opens and the page's counts link to it. */
  attention: boolean;
}

/** What the callout says in one line. Drift, a failed check and an unreadable report need a look; the rest is quiet. */
function verdictOf(data: HealthResp | undefined, failed: boolean, t: Words["t"]): Verdict {
  const drift = data?.latest?.result.drift_total ?? 0;
  const say = (tone: CalloutTone, state: string, attention: boolean) => ({ tone, line: t("line", state), attention });
  if (drift) return say("warning", t("toCheck", drift), true);
  if (failed) return say("danger", t("unread"), true);
  if (data?.last_failed) return say("warning", t("checkFailed"), true);
  return data?.latest ? say("neutral", t("inSync"), false) : say("neutral", t("noReport"), false);
}

const ANCHOR = "directory-health";
const MUTED = { color: K.muted, overflowWrap: "anywhere" } as const;

/** Next to the page's counts, only when someone has to look: jumps to the callout under the table. */
export function DirectoryHealthLink() {
  const t = useT(HEALTH);
  const health = useHealth();
  const verdict = verdictOf(health.data, health.isError, t);
  if (!verdict.attention) return null;
  return (
    <a href={`#${ANCHOR}`} data-testid="directory-health-link"
      style={{ alignSelf: "center", fontSize: TYPE.small, fontWeight: 600, color: K.accentDeep, fontFamily: sans }}>
      {verdict.line}
    </a>
  );
}

/** A muted line of names under the readiness sentence; nothing without names. */
function NameLine({ names, line, testId }: { names: string[]; line: (list: string) => string; testId?: string }) {
  if (!names.length) return null;
  return <div data-testid={testId} style={MUTED}>{line(names.join(", "))}</div>;
}

function Readiness({ data, words }: { data: HealthResp; words: Words }) {
  const { t } = words;
  const { formatDateTime } = useFormat();
  const report = data.latest?.result;
  const live = data.readiness_now;
  const readiness = live ?? report?.readiness;
  if (!readiness) return null;
  return (
    <div data-testid="directory-readiness">
      <span style={{ fontWeight: 500 }}>{readiness.ready ? t("ssoReady") : t("ssoNotReady")}</span>{": "}
      {t("signedInOf", readiness.active_rows - readiness.missing_cognito_sub.length, readiness.active_rows)}
      <span style={{ color: K.muted }}>{live ? t("asOfList", formatDateTime(live.as_of)) : t("asOfCheck")}</span>
      <NameLine names={readiness.missing_email} line={(l) => t("noWorkEmail", l)} />
      <NameLine names={readiness.missing_cognito_sub} line={(l) => t("notSignedIn", l)} />
      <NameLine names={(report?.pending_first_sign_in ?? []).map((f) => who(f, t("unknown")))}
        line={(l) => t("noPassword", l)} testId="directory-pending" />
    </div>
  );
}

function KnownAccounts({ known, words }: { known: KnownE2E[]; words: Words }) {
  const { t } = words;
  if (!known.length) return null;
  return (
    <div data-testid="directory-e2e-exceptions">
      <span style={{ fontWeight: 500 }}>{t("e2eTitle")}</span>
      <span style={{ color: K.muted }}>{t("e2eNote")}</span>
      <ul style={LIST}>
        {known.map((k) => (
          <li key={k.email ?? k.username}>
            <Badge tone="info" dot={false}>{k.clause}</Badge>{" "}
            {k.email ?? k.username}: {k.reason}{" "}
            <span style={{ color: K.muted }}>{knownLine(k, words)}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

const LIST = { margin: `${SPACE.xs} 0 0`, paddingLeft: SPACE.lg, overflowWrap: "anywhere" } as const;

function Findings({ report, words }: { report: Report; words: Words }) {
  const lines = findingLines(report, words);
  if (!lines.length) return null;
  return (
    <div data-testid="directory-findings">
      <span style={{ fontWeight: 500 }}>{words.t("findings", lines.length)}</span>
      <ul style={LIST}>{lines.map((l, i) => <li key={i}>{l}</li>)}</ul>
    </div>
  );
}

/** What went wrong in words: the read, the start of a check, the last check. */
function Errors({ read, start, last, t }: { read: Error | null; start: Error | null; last: HealthResp["last_failed"]; t: Words["t"] }) {
  const { formatDateTime } = useFormat();
  const lines = [
    read && (read.message || t("loadError")),
    start && (start.message || t("startError")),
    last && t("lastFailed", formatDateTime(last.finished_at), last.error || t("unknownError")),
  ].filter(Boolean);
  if (!lines.length) return null;
  return <div role="alert" style={{ color: K.danger, overflowWrap: "anywhere" }}>{lines.map((l, i) => <div key={i}>{l}</div>)}</div>;
}

function HealthDetails({ data, open, words }: { data: HealthResp; open: boolean; words: Words }) {
  const { t } = words;
  const report = data.latest?.result ?? null;
  return (
    <details open={open} data-testid="directory-health-details">
      <summary style={{ cursor: "pointer", fontWeight: 500 }}>{t("details")}</summary>
      <div style={{ display: "flex", flexDirection: "column", gap: SPACE.sm, marginTop: SPACE.sm }}>
        {report && <Findings report={report} words={words} />}
        <Readiness data={data} words={words} />
        {report?.crm_compared === false && (
          <div data-testid="directory-crm-not-compared" style={{ color: K.muted }}>{t("crmNotCompared")}</div>
        )}
        <KnownAccounts known={report?.known_e2e_exceptions ?? []} words={words} />
      </div>
    </details>
  );
}

/** AA-1311: a callout under the staff table: one quiet line while the directory is in sync, open when it is not. */
export default function DirectoryHealth() {
  const words = useWords();
  const { t } = words;
  const { formatDateTime } = useFormat();
  const qc = useQueryClient();
  const health = useHealth();
  const run = useMutation({
    mutationFn: () => apiSend<{ job_id: string }>("/api/admin/platform/staff-directory/reconcile", { method: "POST" }),
    onSettled: () => qc.invalidateQueries({ queryKey: HEALTH_KEY }),
  });
  if (health.isPending) return null;

  const data = health.data;
  const latest = data?.latest;
  const verdict = verdictOf(data, health.isError, t);
  const compared = latest
    ? `${t("lastCompared", formatDateTime(latest.finished_at))}${latest.result.trigger === "schedule" ? t("daily") : ""}${verdict.attention ? t("asOfThen") : "."}`
    : t("comparesDaily");
  return (
    <div id={ANCHOR} style={{ marginTop: SPACE.lg }}>
      <Callout tone={verdict.tone} testId="directory-health" title={verdict.line}
        actions={<CheckNow running={!!data?.active || run.isPending} onCheck={() => run.mutate()} t={t} />}>
        <div style={{ color: K.muted }}>{compared}</div>
        <Errors read={health.error} start={run.error} last={data?.last_failed ?? null} t={t} />
        {data && <HealthDetails data={data} open={verdict.attention} words={words} />}
      </Callout>
    </div>
  );
}
