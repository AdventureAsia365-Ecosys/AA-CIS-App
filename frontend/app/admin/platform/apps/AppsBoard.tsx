"use client";
// app/admin/platform/apps/AppsBoard.tsx
// AA-884 (S241 admin console GĐ7) — Platform › Apps: one card per ecosystem app with its health,
// the commit it runs and links to its admin, repo and commit.
//
// API: GET /api/admin/platform/apps (backend api/routers/admin_platform_ops.py → services/platform_apps.py
// collect_apps(); ops.read = admin; BFF API_READ_RULES "platform"). Built on a page view only and cached
// 60 s in Redis; there is no poller and this page does not poll either (S240 Fluid CPU lesson): one load
// on open, and Refresh sends ?refresh=1 once to rebuild the cache.
//
// AA-1300: what a card says (read only; no deploy / scale button, S241) is _app/AppBody.tsx, the same body the drawer of
// the Ecosystem status page shows. The badge is `overall.status`, the one health definition (S243).

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { RefreshCw } from "lucide-react";
import {
  Button, ErrorState, K, PageFrame, PageHeader, RADIUS, SPACE, SkeletonBar, SkeletonStyle, TYPE, apiGet, sans, useFormat,
  useT,
} from "../../../_kit";
import { PLATFORM_APP_IDS } from "@/lib/apps";
import type { AppCard, AppsResp } from "@/lib/platform";
import { AppBody } from "./_app/AppBody";
import { FrontendsSection } from "./_app/Frontends";
import { APPS_PATH, StatusBadge, noteStyle } from "./_app/parts";
import { APPS } from "./messages";

const APPS_KEY = ["platform-apps"] as const;

export default function AppsBoard() {
  const t = useT(APPS);
  const { formatDateTime } = useFormat();
  const qc = useQueryClient();
  const apps = useQuery({
    queryKey: APPS_KEY,
    queryFn: () => apiGet<AppsResp>(APPS_PATH),
    staleTime: 60_000,
  });
  // One rebuild on demand; the answer replaces the cached one (no second GET).
  const refresh = useMutation({
    mutationFn: () => apiGet<AppsResp>(`${APPS_PATH}?refresh=1`),
    onSuccess: (data) => qc.setQueryData(APPS_KEY, data),
  });

  const data = apps.data;
  const busy = apps.isFetching || refresh.isPending;
  const error = (refresh.error as Error | null) ?? (apps.error as Error | null);

  return (
    <PageFrame>
      <SkeletonStyle />
      <PageHeader
        title={t("title")}
        description={t("description")}
        actions={
          <Button variant="secondary" size="sm" onClick={() => refresh.mutate()} disabled={busy}
            title={t("refreshTitle")}>
            <RefreshCw size={13} /> {refresh.isPending ? t("checking") : t("refresh")}
          </Button>
        }
      />

      {error && !data ? (
        <ErrorState message={error.message || t("loadError")} onRetry={() => apps.refetch()} />
      ) : !data ? (
        <CardsSkeleton />
      ) : (
        <>
          {refresh.isError && (
            <div style={{ ...noteStyle, color: K.danger, marginBottom: SPACE.md }}>
              {t("refreshFailed", (refresh.error as Error)?.message || t("unknownError"))}
            </div>
          )}
          <div data-testid="platform-apps-ready" style={gridStyle}>
            {data.apps.map((a) => <AppCardView key={a.id} card={a} />)}
          </div>
          <div style={{ marginTop: SPACE.lg }}><FrontendsSection /></div>
          <div style={{ ...noteStyle, marginTop: SPACE.md }}>
            {t("built", formatDateTime(data.generated_at))}{data._cached ? t("fromCache") : ""}.
          </div>
        </>
      )}
    </PageFrame>
  );
}

// ── layout helpers ──────────────────────────────────────────────────────────────────────────

const gridStyle: React.CSSProperties = {
  display: "grid",
  // min(100%, 320px): one column on a phone, never wider than the screen (no 390px overflow).
  gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 320px), 1fr))",
  gap: SPACE.lg,
  alignItems: "start",
};

const cardStyle: React.CSSProperties = {
  background: K.card, border: `1px solid ${K.line}`, borderRadius: RADIUS.lg, padding: `${SPACE.md} ${SPACE.lg}`,
  fontFamily: sans, fontSize: TYPE.small, color: K.ink, minWidth: 0, display: "flex", flexDirection: "column", gap: SPACE.md,
};

function CardsSkeleton() {
  return (
    <div style={gridStyle}>
      {PLATFORM_APP_IDS.map((id) => (
        <div key={id} style={cardStyle}>
          <SkeletonBar w="45%" h={16} />
          <SkeletonBar w="80%" />
          <SkeletonBar w="65%" />
          <SkeletonBar w="70%" />
        </div>
      ))}
    </div>
  );
}

function AppCardView({ card }: { card: AppCard }) {
  return (
    <section data-testid={`platform-app-${card.id}`} style={cardStyle}>
      <div style={{ display: "flex", alignItems: "center", gap: SPACE.sm, flexWrap: "wrap" }}>
        <h2 style={{ margin: 0, fontWeight: 600, fontSize: TYPE.body }}>{card.label}</h2>
        <StatusBadge card={card} />
      </div>
      <AppBody card={card} />
    </section>
  );
}
