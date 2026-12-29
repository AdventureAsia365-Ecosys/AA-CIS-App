"use client";
// app/admin/platform/apps/_app/ProbeBody.tsx — the Booking and Partner CRM (AA-936) part of an app's detail: what their
// public /health and /health/ready answered (commit, DB, schema version).

import { Badge, K, mono, useT, type Tone } from "../../../../_kit";
import type { BookingCard, CrmCard } from "@/lib/platform";
import { APPS } from "../messages";
import { ExtLink, Field, Fields, ShaLink, mutedStyle, noteStyle } from "./parts";

function httpTone(code: number | undefined, status: string | null | undefined): Tone {
  if (code === 200 && status === "ok") return "success";
  if (!code) return "neutral";
  return code >= 500 ? "danger" : "warning";
}

/** One endpoint's answer: its HTTP status and the word it said. */
function Answer({ answer }: { answer: { http_status: number; status: string | null } | undefined }) {
  return (
    <Badge tone={httpTone(answer?.http_status, answer?.status)} dot={false}>
      {answer?.http_status ?? "—"} {answer?.status ?? ""}
    </Badge>
  );
}

export function ProbeBody({ card, name, base }: { card: BookingCard | CrmCard; name: string; base: string }) {
  const t = useT(APPS);
  const link = <ExtLink href={card.health_url} title={t("publicHealth", name)}>{base}/health</ExtLink>;
  if (card.status === "unknown" && card.error) {
    return <><div style={noteStyle}>{t("unreachable", name, card.error)}</div>{link}</>;
  }
  return (
    <>
      <Fields>
        <Field label={t("commit")} title={t("commitTitle", base)}>
          <ShaLink appId={card.id} sha={card.git_sha} commitUrl={card.commit_url} />
        </Field>
        <Field label="/health" title={`GET ${base}/health`}><Answer answer={card.health} /></Field>
        <Field label="/health/ready" title={t("readyTitle", base)}>
          <Answer answer={card.ready} />
          {card.ready?.db && <span style={mutedStyle}>{t("db", card.ready.db)}</span>}
        </Field>
        <Field label={t("schema")} title={t("newestMigration", name)}>
          <span style={{ fontFamily: mono, color: K.body }}>{card.ready?.schema_version ?? "—"}</span>
        </Field>
      </Fields>
      {link}
    </>
  );
}
