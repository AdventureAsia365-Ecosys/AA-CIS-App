// AA-1200 (Q9) — who queued a job, as people read it. A scheduler principal names its job kind
// ("scheduler:ops-status-sample" -> "Scheduler · ops status sample"). Rows written before the rename carry an
// internal issue number ("scheduler:aa-1140"); history rows never change, so this map turns them into the same label.
// Staff ("admin:<id>") and tenant ("tenant:<id>") principals pass through unchanged.

/** The old issue-numbered scheduler principals ("scheduler:" + tracker prefix + this key) and the job kind each one
 *  queued (services/jobs/*). Keyed without the prefix so the issue-ID scan of UI text stays strict. Two old values
 *  were shared by several kinds; the row's own kind wins when the caller passes it. */
/** An old principal that several job kinds shared: without the row's own kind it reads "several jobs". */
export const SEVERAL = "*";

export const LEGACY_SCHEDULERS: Readonly<Record<string, string>> = {
  "816": "staff-directory-reconcile",
  "825": "retention",
  "844": "photo-sync",
  "900": "quality-funnel-watch",
  "917": "writing-signal-fact-filter",
  "920": "writing-memory-post-activation",
  "922": "writing-memory-kpi-weekly",
  "1002": "llm-cost-reconcile",
  "1003": SEVERAL,          // report snapshot, report, handoff check and report e-mail
  "1018": "llm-connection-probe",
  "1024-d2": "llm-model-lifecycle",
  "1028": "tenant-account-tick",
  "1037": "tenant-billing-tick",
  "1042": "llm-route-watch",
  "1045": "ai-usage-rollup",
  "1090": "tripplanner-custom-domain",
  "1093": SEVERAL,          // tenant backup and the tenant erasure saga
  "1127": "cost-explorer-refresh",
  "1140": "ops-status-sample",
  "1142": "ops-external-check",
  "1173": "compliance-db-checks",
};

const ISSUE_LIKE = /^(?:aa|crm|kan|pr|con)-?\d/i;

const words = (s: string) => s.replace(/[_-]+/g, " ").trim();

/** The label of a created_by / triggered_by value. `kind` is the job's kind when the row has one; `scheduler` and
 *  `several` are the page's words (the Jobs messages: "Scheduler", "several jobs" in English). */
export function principalLabel(principal: string | null | undefined,
  opts: { kind?: string | null; scheduler?: string; several?: string } = {}): string {
  if (!principal) return "—";
  const word = opts.scheduler ?? "Scheduler";
  const m = /^scheduler:(.+)$/i.exec(principal.trim());
  if (!m) return principal;
  const name = m[1];
  if (!ISSUE_LIKE.test(name)) return `${word} · ${words(name)}`;
  return legacyLabel(name, word, opts);
}

/** An old issue-numbered principal: the row's kind, else the kind it always queued, else "several jobs" when it was
 *  shared, else the scheduler word alone. */
function legacyLabel(name: string, word: string, opts: { kind?: string | null; several?: string }): string {
  const legacy = LEGACY_SCHEDULERS[name.toLowerCase().replace(/^aa-/, "")];
  const kind = opts.kind || (legacy === SEVERAL ? null : legacy);
  if (kind) return `${word} · ${words(kind)}`;
  return legacy === SEVERAL ? `${word} · ${opts.several ?? "several jobs"}` : word;
}

/** "admin:<uuid>" → "admin:9d8c7b6a…" for a table cell (the page keeps the full value in the cell's tooltip). */
export function shortActor(actor: string | null): string {
  if (!actor) return "—";
  const m = /^(admin:)([0-9a-f]{8})-[0-9a-f-]{27}$/i.exec(actor);
  return m ? `${m[1]}${m[2]}…` : actor;
}
