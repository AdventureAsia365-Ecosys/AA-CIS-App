"use client";
// app/admin/platform/apps/_app/AppDrawer.tsx — AA-1300: App health of one app in a drawer of the Ecosystem status page
// (a row of its Now tab, or a link with ?appHealth=<id>). Closed = no request. Open = GET /api/admin/platform/apps/{id}
// (the 60 s Redis cache of the App health page; no poller), and the CRM's jobs only for the CRM. `id` comes from the URL,
// so an unknown one says so and asks nothing. The page is ops.read, this read is staff.read at the BFF: a custom role
// may hold only the first, and then reads that its role cannot open this.

import { useQuery } from "@tanstack/react-query";
import {
  ApiError, Drawer, ErrorState, SPACE, SkeletonBar, SkeletonStyle, apiGet, useFormat, useT,
} from "../../../../_kit";
import { isPlatformAppId, type PlatformAppId } from "@/lib/apps";
import { APP_MESSAGES } from "@/lib/apps.messages";
import type { AppCard } from "@/lib/platform";
import { APPS } from "../messages";
import { AppBody } from "./AppBody";
import { APPS_PATH, StatusBadge, noteStyle } from "./parts";

const WIDTH = 640; // technical-constant: the CRM jobs and stage cap tables fit without scrolling; a phone is full width

type OneApp = AppCard & { generated_at: string; _cached: boolean };

const refused = (e: unknown) => e instanceof ApiError && e.status === 403;

function AppDetail({ id }: { id: PlatformAppId }) {
  const t = useT(APPS);
  const { formatDateTime } = useFormat();
  const app = useQuery({
    queryKey: ["platform-apps", id],
    queryFn: () => apiGet<OneApp>(`${APPS_PATH}/${id}`),
    staleTime: 60_000,
    retry: (count, e) => !refused(e) && count < 1, // technical-constant: the kit's one retry, none for a refusal
  });
  if (app.data) {
    return (
      <>
        <span><StatusBadge card={app.data} /></span>
        <AppBody card={app.data} />
        <div style={noteStyle}>
          {t("built", formatDateTime(app.data.generated_at))}{app.data._cached ? t("fromCache") : ""}.
        </div>
      </>
    );
  }
  if (refused(app.error)) return <p style={{ margin: 0 }} data-testid="app-drawer-refused">{t("drawerRefused")}</p>;
  if (app.isError) {
    return <ErrorState message={app.error.message || t("drawerLoadError")} onRetry={() => void app.refetch()} />;
  }
  return (
    <div role="status" aria-label={t("drawerLoading")} style={{ display: "grid", gap: SPACE.md }}>
      <SkeletonStyle /><SkeletonBar w="30%" h={16} /><SkeletonBar w="80%" /><SkeletonBar w="65%" /><SkeletonBar w="70%" />
    </div>
  );
}

/** `id`: the app of the URL, "" = closed. */
export function AppDrawer({ id, onClose }: { id: string; onClose: () => void }) {
  const t = useT(APPS);
  const name = useT(APP_MESSAGES);
  const known = isPlatformAppId(id) ? id : null;
  return (
    <Drawer open={id !== ""} onClose={onClose} width={WIDTH} testId="app-drawer"
      title={<h2 style={{ margin: 0, font: "inherit" }}>{known ? name(`${known}Label`) : t("drawerTitle")}</h2>}>
      <div style={{ display: "grid", gridTemplateColumns: "minmax(0, 1fr)", gap: SPACE.lg }}>
        {known
          ? <AppDetail key={known} id={known} />
          : <p style={{ margin: 0 }} data-testid="app-drawer-unknown">{t("drawerUnknown")}</p>}
      </div>
    </Drawer>
  );
}
