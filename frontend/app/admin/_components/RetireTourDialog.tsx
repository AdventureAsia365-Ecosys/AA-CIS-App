"use client";
// AA-986 L2 (ADR 0015, Q8) — confirm dialog for retiring a published tour.
//
// Before the staff member confirms, the dialog shows a dry run of what the retire does: the backend runs the very
// same lifecycle action in a transaction it rolls back (GET /admin/tours/{id}/lifecycle-preview) and returns the
// counts: tenants that will be warned, their T2 copies / Slate subjects / angle requests / pieces / live posts, the
// queued tenant jobs it cancels and the pending reviews it dismisses. Bookings are not counted in CIS (AA-Booking
// keeps confirmed bookings and flags them for staff, slice L5); the dialog says so.
//
// Two actions use it: "Retire tour" (the source at S0/A0: PATCH /admin/tours/{id}/trash) and the Master "Trash"
// (PATCH /admin/master/{id}/trash). Both retire the tour; restore brings it back.

import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { ConfirmModal, Fact, FactList, K, apiGet, ApiError, useT, SPACE, TYPE } from "../../_kit";
import { staffErrorMessage } from "@/lib/rbac";
import { RBAC_MESSAGES } from "@/lib/rbac.messages";
import { M } from "./RetireTourDialog.messages";

export type RetireAction = "retire_source" | "trash_master";

interface PreviewCounts {
  tenants: number;
  t2_copies: number;
  subjects: number;
  angle_requests: number;
  pieces: number;
  live_posts: number;
}

interface LifecyclePreview {
  action: RetireAction;
  allowed: boolean;
  refused: string | null;
  state_before?: string | null;
  state_after?: string | null;
  reason_after?: string | null;
  derivatives: PreviewCounts;
  queued_jobs: number;
  jobs_cancelled?: number;
  reviews_dismissed?: number;
  notifies_tenants?: number;
  bookings: number | null;
  bookings_note: string;
}

const ENDPOINT: Record<RetireAction, (id: string) => string> = {
  retire_source: (id) => `/api/admin/tours/${id}/trash`,
  trash_master: (id) => `/api/admin/master/${id}/trash`,
};

const TITLE: Record<RetireAction, "titleRetire" | "titleTrash"> = {
  retire_source: "titleRetire",
  trash_master: "titleTrash",
};

/** A count in bold; `note` says under it what the number leaves out. */
function Count({ n, note }: { n: React.ReactNode; note?: string }) {
  return (
    <>
      <strong style={{ fontWeight: 600 }}>{n}</strong>
      {note && <span style={{ display: "block", fontSize: TYPE.caption, color: K.muted }}>{note}</span>}
    </>
  );
}

export function RetireTourDialog({
  tourId,
  tourName,
  action,
  onClose,
  onDone,
}: {
  tourId: string;
  tourName: string;
  action: RetireAction;
  onClose: () => void;
  onDone: (message: string) => void;
}) {
  const t = useT(M);
  const adminOnly = useT(RBAC_MESSAGES)("adminOnly");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const preview = useQuery({
    queryKey: ["lifecycle-preview", tourId, action],
    queryFn: () => apiGet<LifecyclePreview>(
      `/api/admin/tours/${tourId}/lifecycle-preview?action=${encodeURIComponent(action)}`),
    staleTime: 0,
    gcTime: 0,
  });
  const p = preview.data;
  const blocked = !p || !p.allowed;

  async function confirm() {
    setBusy(true);
    setError("");
    try {
      const r = await fetch(ENDPOINT[action](tourId), { method: "PATCH" });
      if (!r.ok) {
        const body = await r.json().catch(() => ({}));
        setError(staffErrorMessage(r.status, body.detail, t("retireFailed"), adminOnly));
        return;
      }
      onDone(action === "retire_source"
        ? t("doneRetire", tourName)
        : t("doneTrash", tourName));
    } finally {
      setBusy(false);
    }
  }

  let body: React.ReactNode;
  if (preview.isLoading) {
    body = <div style={{ color: K.muted }}>{t("counting")}</div>;
  } else if (preview.error) {
    const e = preview.error;
    body = <div style={{ color: K.danger }}>
      {e instanceof ApiError ? staffErrorMessage(e.status, e.message, t("countFailed"), adminOnly) : String(e)}
    </div>;
  } else if (p && !p.allowed) {
    body = <div style={{ color: K.danger }}>{p.refused}</div>;
  } else if (p) {
    const d = p.derivatives;
    body = (
      <div style={{ display: "flex", flexDirection: "column", gap: SPACE.sm }}>
        <div>
          <strong>{tourName}</strong>{t("stopsServed")}
        </div>
        <FactList layout="rows">
          <Fact label={t("tenantsWarned")}><Count n={p.notifies_tenants ?? d.tenants} /></Fact>
          <Fact label={t("t2Copies")}><Count n={d.t2_copies} /></Fact>
          <Fact label={t("slateSubjects")}><Count n={d.subjects} /></Fact>
          <Fact label={t("anglesPieces")}><Count n={`${d.angle_requests} / ${d.pieces}`} /></Fact>
          <Fact label={t("livePosts")}><Count n={d.live_posts} note={t("livePostsNote")} /></Fact>
          <Fact label={t("jobsCancelled")}><Count n={p.jobs_cancelled ?? p.queued_jobs} /></Fact>
          <Fact label={t("reviewsDismissed")}><Count n={p.reviews_dismissed ?? 0} /></Fact>
          <Fact label={t("bookings")}><Count n="—" note={p.bookings_note} /></Fact>
        </FactList>
      </div>
    );
  }

  return (
    <ConfirmModal
      open
      onClose={onClose}
      onConfirm={() => { if (!blocked) void confirm(); }}
      title={t(TITLE[action])}
      destructive
      busy={busy || blocked}
      confirmLabel={action === "retire_source" ? t("confirmRetire") : t("confirmTrash")}
      body={
        <>
          {body}
          {error && <div style={{ color: K.danger, marginTop: SPACE.sm, fontSize: TYPE.small }}>{error}</div>}
        </>
      }
    />
  );
}
