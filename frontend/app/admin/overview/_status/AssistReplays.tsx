"use client";
// app/admin/overview/_status/AssistReplays.tsx — AA-1154 (A0): the recorded incidents the assistant's rules replay,
// under the look-up panel of the Ecosystem status page. "Replay" opens the same drawer as "Analyse" with the stored
// snapshot of a past incident (the 29/10 account-level refusal on today's routes) run through today's rules: ranked
// cards with risk, sourced predictions and the way back. GET only, $0: no live read, no AI call, nothing is done, and
// a replayed card cannot be marked as done (no item behind it).

import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { PageLink } from "../../../_kit/PageLink";
import { Button, Drawer, ErrorState, K, LoadingScreen, apiGet, useT, SPACE, TYPE } from "../../../_kit";
import {
  FETCH_TIMEOUT_MS, REPLAYS_PATH, replayPath, withTimeout, type AssistAnswer, type ReplayCase, type ReplaysAnswer,
} from "@/lib/opsAssist";
import { ASSIST } from "../assist.messages";
import { Body } from "./Assist";
import { rowWrap, small } from "./ui";

const label = { fontSize: TYPE.caption, fontWeight: 700, color: K.muted, textTransform: "uppercase", letterSpacing: 0.4 } as const;
const noop = () => {};

/** What happened, where it is written up, then the replayed cards (the drawer's own Body; no AI or run buttons). */
function ReplayDrawer({ item, onClose }: { item: ReplayCase; onClose: () => void }) {
  const t = useT(ASSIST);
  const res = useQuery({
    queryKey: ["ops-assist-replay", item.case],
    queryFn: () => withTimeout(apiGet<AssistAnswer>(replayPath(item.case), { admin: true }), FETCH_TIMEOUT_MS,
      t("timeout")),
    staleTime: 300_000,
    refetchOnWindowFocus: false,
    retry: false,
  });
  return (
    <Drawer open onClose={onClose} title={t("replayFor", item.title)} width={560} testId="assist-replay-drawer">
      <div style={{ display: "grid", gap: SPACE.md }}>
        <div style={{ display: "grid", gap: SPACE.xs }} data-testid="assist-replay-what">
          <span style={label}>{t("replayWhat")}</span>
          <p style={{ margin: 0, fontSize: TYPE.small, color: K.ink }}>{item.what_happened}</p>
          {item.source && (
            <PageLink href={item.source} style={{ ...small, color: K.accentDeep, fontWeight: 600 }}>{t("replaySource")}</PageLink>)}
        </div>
        {res.isLoading && <LoadingScreen message={t("loading")} />}
        {res.isError && <ErrorState message={(res.error as Error).message || t("failed")} onRetry={() => res.refetch()} />}
        {res.data && <Body answer={res.data} running={false} depth="quick" onAsk={noop} onRefresh={noop} at={null} />}
      </div>
    </Drawer>
  );
}

/** One line per recorded incident with its "Replay" button; nothing when the list is empty or unreadable. */
export function AssistReplays() {
  const t = useT(ASSIST);
  const [open, setOpen] = useState<ReplayCase | null>(null);
  const res = useQuery({
    queryKey: ["ops-assist-replays"],
    queryFn: () => withTimeout(apiGet<ReplaysAnswer>(REPLAYS_PATH, { admin: true }), FETCH_TIMEOUT_MS, t("timeout")),
    staleTime: 3_600_000,
    refetchOnWindowFocus: false,
    retry: false,
  });
  const cases = res.data?.replays ?? [];
  if (cases.length === 0) return null;
  return (
    <div data-testid="assist-replays" style={{ display: "grid", gap: SPACE.xs, padding: `${SPACE.sm} ${SPACE.md}`,
      border: `1px solid ${K.line}`, borderRadius: 8, minWidth: 0 }}>
      <span style={label}>{t("replaysTitle")}</span>
      <span style={small}>{t("replaysHint")}</span>
      {cases.map((c) => (
        <div key={c.case} style={rowWrap} data-testid={`assist-replay-${c.case}`}>
          <span style={{ fontWeight: 600, color: K.ink, overflowWrap: "anywhere", minWidth: 0 }}>{c.title}</span>
          <span style={{ marginLeft: "auto" }}>
            <Button size="sm" variant="ghost" onClick={() => setOpen(c)} testId={`assist-replay-open-${c.case}`}>
              {t("replayOpen")}</Button>
          </span>
        </div>
      ))}
      {open && <ReplayDrawer item={open} onClose={() => setOpen(null)} />}
    </div>
  );
}
