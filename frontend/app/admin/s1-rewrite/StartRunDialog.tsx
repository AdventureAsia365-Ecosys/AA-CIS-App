"use client";
// app/admin/s1-rewrite/StartRunDialog.tsx — AA-1305: the question before a paid rewrite run, and the ONE request that
// starts it (POST /admin/s1/runs). The key is made once per opening of the dialog, so a double click or a second try
// after a lost answer returns the run that exists. Mount it only while it is open.

import { useRef, useState, type ReactNode } from "react";
import Link from "next/link";
import { ApiError, apiSend, Button, Callout, K, Modal, SPACE, TYPE, useT } from "../../_kit";
import { DailyLimitLine } from "./DailyLimitLine";
import { M } from "./messages";
import { refusedTours, type RefusedTour, type RewriteRun, type RunsAnswer } from "./rewriteRun";
import { RR } from "./rewriteRun.messages";

const LIMITS_HREF = "/admin/platform/settings?app=cis&area=ops&key=cis.ops.rewrite_run_parallel_tours";
const REFUSED_SHOWN = 8;

export interface RunChoice { tourIds: string[]; seoMode: string; brandId: string | null; brandName: string | null }

/** The tours that kept the run from starting, each with its reason, and the way on. */
function Refused({ tours, onTakeOut }: { tours: RefusedTour[]; onTakeOut: () => void }) {
  const t = useT(RR);
  return (
    <Callout tone="warning" role="alert" testId="s1-run-refused" style={{ marginTop: SPACE.md }}
      actions={<Button size="sm" variant="secondary" onClick={onTakeOut}>{t("takeOut")}</Button>}>
      {t("refused")}
      <ul style={{ margin: `${SPACE.xs} 0 0`, paddingLeft: SPACE.lg }}>
        {tours.slice(0, REFUSED_SHOWN).map((x) => <li key={x.tour_id}>{x.name ?? t("unknownTour")}: {t(x.reason)}</li>)}
        {tours.length > REFUSED_SHOWN && <li>{t("more", tours.length - REFUSED_SHOWN)}</li>}
      </ul>
    </Callout>
  );
}

const refusedBy = (e: ApiError | null) => (e?.code === "tours_refused" ? refusedTours(e.detail) : []);

const runBody = (key: string, choice: RunChoice) => ({
  client_key: key, tour_ids: choice.tourIds, seo_mode: choice.seoMode,
  brand_identity_id: choice.brandId || undefined, brand_name: choice.brandName || undefined,
});

function useStart(choice: RunChoice, onStarted: (run: RewriteRun) => void) {
  const t = useT(RR);
  const key = useRef<string>("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [refused, setRefused] = useState<RefusedTour[]>([]);
  const start = async () => {
    if (busy) return;
    if (!key.current) key.current = crypto.randomUUID();
    setBusy(true);
    setError(null);
    setRefused([]);
    try {
      const out = await apiSend<{ run: RewriteRun }>("/api/admin/s1/runs", {
        admin: true, body: runBody(key.current, choice),
      });
      onStarted(out.run);
    } catch (e) {
      const known = e instanceof ApiError && e.code ? e : null;
      const tours = refusedBy(known);
      setRefused(tours);
      if (!tours.length) setError(known ? known.message : t("startFailed"));
      setBusy(false);
    }
  };
  const forget = () => { key.current = ""; setRefused([]); };
  return { start, busy, error, refused, forget };
}

export function StartRunDialog({ choice, limits, onClose, onStarted, onTakeOut, children }: {
  choice: RunChoice; limits: RunsAnswer["limits"] | undefined; onClose: () => void;
  onStarted: (run: RewriteRun) => void; onTakeOut: (tourIds: string[]) => void; children: ReactNode;
}) {
  const t = useT(M);
  const r = useT(RR);
  const { start, busy, error, refused, forget } = useStart(choice, onStarted);
  const n = choice.tourIds.length;
  const over = limits !== undefined && n > limits.max_tours;
  return (
    <Modal open onClose={onClose} title={t("confirmTitle")} width={460} footer={
      <>
        <Button size="sm" variant="ghost" onClick={onClose}>{t("cancel")}</Button>
        <Button size="sm" variant="primary" disabled={busy || over || n === 0} onClick={() => void start()}>
          {busy ? r("starting") : t("yesRun")}
        </Button>
      </>
    }>
      <div style={{ fontSize: TYPE.body, color: K.body, lineHeight: 1.6 }}>{children}</div>
      {limits && (
        <div data-testid="s1-run-limits" style={{ marginTop: SPACE.md, fontSize: TYPE.small, color: over ? K.danger : K.muted }}>
          {over ? r("overMax", n, limits.max_tours) : r("limits", limits.parallel, limits.max_tours)}{" "}
          <Link href={LIMITS_HREF} style={{ color: K.accentDeep, textDecoration: "underline" }}>{r("changeLimits")}</Link>
        </div>
      )}
      <DailyLimitLine tours={n} enabled />
      {refused.length > 0 && (
        <Refused tours={refused} onTakeOut={() => { onTakeOut(refused.map((x) => x.tour_id)); forget(); }} />
      )}
      {error && <Callout tone="danger" role="alert" style={{ marginTop: SPACE.md }}>{error}</Callout>}
    </Modal>
  );
}
