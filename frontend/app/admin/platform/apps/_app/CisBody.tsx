"use client";
// app/admin/platform/apps/_app/CisBody.tsx — the CIS part of an app's detail: the API's commit and ECS task revision,
// the live workers' commits (parity = every live worker runs the API's commit), the deploy gate (the same answer as the
// CI guard) and schema readiness. AA-1300: a worker is "Worker n"; its full id (host:pid:suffix, a private host name) is
// only behind the copy button.

import { Badge, Fact, FactList, K, SPACE, mono, useT, type Tone } from "../../../../_kit";
import type { CisCard, CisWorker, DeployGate } from "@/lib/platform";
import { APPS } from "../messages";
import { Field, Fields, Problems, ShaLink, mutedStyle } from "./parts";

const PARITY = {
  same: { tone: "success", label: "sameCommit", title: "sameCommitTitle" },
  mismatch: { tone: "danger", label: "mismatch", title: "mismatchTitle" },
  unknown: { tone: "neutral", label: "notCompared", title: "notComparedTitle" },
} as const satisfies Record<string, { tone: Tone; label: string; title: string }>;

function ParityBadge({ parity }: { parity: boolean | null }) {
  const t = useT(APPS);
  const p = parity === null ? PARITY.unknown : parity ? PARITY.same : PARITY.mismatch;
  return (
    <Badge tone={p.tone} dot={false} style={{ cursor: "help" }}><span title={t(p.title)}>{t(p.label)}</span></Badge>
  );
}

function Gate({ gate }: { gate: DeployGate | null }) {
  const t = useT(APPS);
  if (gate === null) return <span style={{ color: K.muted }}>{t("unreadable")}</span>;
  if (!gate.safe_to_deploy) {
    return (
      <>
        <Badge tone="warning" dot={false}>{t("deployWaits")}</Badge>
        <span style={mutedStyle}>{gate.blocked_by?.length ? gate.blocked_by.join("; ") : t("activeJobs", gate.active)}</span>
      </>
    );
  }
  // AA-993 G5: the jobs a deploy releases (info); the gate blocks only on an open wave or a deploy-blocking kind.
  const released = Object.entries(gate.by_status).map(([s, n]) => `${n} ${s}`).join(", ");
  return (
    <>
      <Badge tone="success" dot={false}>{t("safeToDeploy")}</Badge>
      {released && <span style={mutedStyle} title={t("releasedTitle")}>{t("released", released)}</span>}
    </>
  );
}

function Schema({ schema }: { schema: CisCard["schema"] }) {
  const t = useT(APPS);
  return (
    <>
      <span style={{ fontFamily: mono }}>{schema.version ?? "—"}</span>
      <span style={mutedStyle}>{t("needs", schema.required ?? "—")}</span>
      {schema.status && schema.status !== "ok" && (
        <Badge tone="danger" dot={false}>{schema.status.replace(/_/g, " ")}</Badge>
      )}
    </>
  );
}

function WorkerLine({ worker, apiSha }: { worker: CisWorker; apiSha: string }) {
  const t = useT(APPS);
  const differs = !!worker.git_sha && apiSha !== "unknown" && worker.git_sha !== apiSha;
  return (
    <span style={{ display: "inline-flex", flexWrap: "wrap", gap: `${SPACE.xs} ${SPACE.sm}`, alignItems: "center" }}>
      <ShaLink appId="cis" sha={worker.git_sha} commitUrl={worker.commit_url} />
      {differs && <Badge tone="danger" dot={false}>{t("differs")}</Badge>}
      <span style={mutedStyle}>
        {worker.task_revision != null && `${t("rev", worker.task_revision)} · `}{t("running", worker.running_jobs ?? 0)}
      </span>
    </span>
  );
}

export function CisBody({ card }: { card: CisCard }) {
  const t = useT(APPS);
  const workers = card.workers ?? [];
  return (
    <>
      <Fields>
        <Field label={t("apiCommit")} title={t("apiCommitTitle")}>
          <ShaLink appId="cis" sha={card.api.git_sha} commitUrl={card.api.commit_url} />
          {card.api.task_revision != null && <span style={mutedStyle}>{t("taskRev", card.api.task_revision)}</span>}
        </Field>
        <Field label={t("workers")} title={t("workersTitle")}>
          <ParityBadge parity={card.parity} />
          <span style={mutedStyle}>{card.workers === null ? t("unreadable") : t("live", workers.length)}</span>
        </Field>
        <Field label={t("deployGate")} title={t("deployGateTitle")}><Gate gate={card.deploy_gate} /></Field>
        <Field label={t("schema")} title={t("schemaTitle")}><Schema schema={card.schema} /></Field>
      </Fields>
      {workers.length > 0 && (
        <FactList layout="rows" testId="platform-cis-workers">
          {workers.map((w, i) => (
            <Fact key={w.worker_id} label={t("worker", i + 1)} copy={w.worker_id}>
              <WorkerLine worker={w} apiSha={card.api.git_sha} />
            </Fact>
          ))}
        </FactList>
      )}
      <Problems items={card.problems ?? []} />
    </>
  );
}
