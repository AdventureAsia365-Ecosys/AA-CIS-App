"use client";
// app/admin/content-workspace/_parts/SkuPanel.tsx — AA-1427 step 2: the SKU field of the tour editor, for every
// active tour (a sheet tour too: the SKU is a code, not customer text, so it does not wait for the facts draft).
//
// While the person types, the API says whether the SKU is free (GET …/skus/check, after a short pause); Save sends it
// (PUT …/tours/{id}/sku). A SKU another tour has is refused with that tour named (409 sku_taken), a change of a SKU
// the tour already had asks for a reason (kept in the audit log), and after a change the photo folders of the
// tour's country are matched again (the API queues it). Logic: lib/tourSku.ts.

import { useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useEffect, useState } from "react";
import {
  ApiError, Button, Field, Input, K, Section, apiGet, apiSend, useCanWrite, useT, useToast, SPACE, TYPE,
} from "../../../_kit";
import {
  SKU_PAGE, canSaveSku, normalSku, reasonNeeded, skuCheckUrl, skuFormatProblem, skuSaveUrl, type SkuCheck,
  type SkuSaved,
} from "@/lib/tourSku";
import { SKU_MSG } from "../sku.messages";
import { useReasonRule } from "../../_components/usePageLimits";

const CHECK_PAUSE_MS = 400;   // UI pacing of the check while typing (not a policy value)

function useSettled(value: string, ms: number): string {
  const [settled, setSettled] = useState(value);
  useEffect(() => {
    const timer = setTimeout(() => setSettled(value), ms);
    return () => clearTimeout(timer);
  }, [value, ms]);
  return settled;
}

function useSkuCheck(typed: string, current: string | null, tourId: string) {
  const key = normalSku(useSettled(typed, CHECK_PAUSE_MS));
  const ask = !!key && key !== normalSku(current) && !skuFormatProblem(key);
  return useQuery({ queryKey: ["tour-sku-check", tourId, key], enabled: ask, retry: false,
    queryFn: () => apiGet<SkuCheck>(skuCheckUrl(key, tourId)) });
}

function CheckLine({ typed, current, check, loading }: {
  typed: string; current: string | null; check: SkuCheck | undefined; loading: boolean;
}) {
  const t = useT(SKU_MSG);
  const key = normalSku(typed);
  const problem = skuFormatProblem(key);
  if (!key || key === normalSku(current)) return null;
  const style: React.CSSProperties = { margin: 0, fontSize: TYPE.caption };
  if (problem) return <p role="alert" style={{ ...style, color: K.danger }}>{t(problem)}</p>;
  if (loading || !check || check.sku !== key) return <p style={{ ...style, color: K.muted }}>{t("checking")}</p>;
  if (!check.ok) {
    return <p role="alert" data-testid="sku-taken" style={{ ...style, color: K.danger }}>{check.message}</p>;
  }
  return <p style={{ ...style, color: K.success }}>{t("free")}</p>;
}

function useSkuSave(tourId: string) {
  const t = useT(SKU_MSG);
  const toast = useToast();
  const qc = useQueryClient();
  const [busy, setBusy] = useState(false);
  const save = async (typed: string, reason: string, saved: () => void) => {
    setBusy(true);
    try {
      const res = await apiSend<SkuSaved>(skuSaveUrl(tourId), { method: "PUT",
        body: { sku: normalSku(typed) || null, reason: reason.trim() || null } });
      toast.success(!res.sku ? t("cleared") : res.photo_match ? t("saved") : t("savedNoPhotos"), 4000);
      saved();
      void qc.invalidateQueries({ queryKey: ["content-workspace-tour", tourId] });
      void qc.invalidateQueries({ queryKey: ["tour-skus"] });
    } catch (e) {
      toast.error(e instanceof ApiError || e instanceof Error ? e.message : String(e), 6000);
    } finally {
      setBusy(false);
    }
  };
  return { busy, save };
}

function SkuActions({ needReason, range, reason, onReason, ready, busy, onSave }: {
  needReason: boolean; range: string; reason: string; onReason: (v: string) => void; ready: boolean; busy: boolean;
  onSave: () => void;
}) {
  const t = useT(SKU_MSG);
  return (
    <>
      {needReason && (
        <Field label={t("reason")} hint={`${t("reasonHint")} ${range}`}>
          <Input value={reason} maxLength={500} onChange={(e) => onReason(e.target.value)}
            data-testid="cw-sku-reason" style={{ width: "100%" }} />
        </Field>
      )}
      <div>
        <Button size="sm" variant="primary" disabled={!ready || busy} onClick={onSave}
          testId="cw-sku-save">{busy ? t("saving") : t("save")}</Button>
      </div>
    </>
  );
}

export function SkuPanel({ tourId, current, active }: { tourId: string; current: string | null; active: boolean }) {
  const t = useT(SKU_MSG);
  const rule = useReasonRule();
  const writer = useCanWrite("content.write");
  const [typed, setTyped] = useState(current ?? "");
  const [reason, setReason] = useState("");
  const { busy, save } = useSkuSave(tourId);
  const check = useSkuCheck(typed, current, tourId);
  const ready = canSaveSku({ current, typed, reason, check: check.data, rule });
  const editable = writer && active;
  return (
    <Section title={t("panelTitle")} testId="cw-sku">
      <div style={{ display: "grid", gap: SPACE.sm }}>
        <p style={{ margin: 0, fontSize: TYPE.small, color: K.muted }}>{t("panelHint")}</p>
        {!active && <p role="status" style={{ margin: 0, fontSize: TYPE.small }}>{t("notActive")}</p>}
        <Field label={t("fieldLabel")}>
          <Input value={typed} maxLength={60} placeholder={t("placeholder")} disabled={!editable || busy}
            data-testid="cw-sku-input" aria-label={t("fieldLabel")} onChange={(e) => setTyped(e.target.value)}
            style={{ width: "100%" }} />
        </Field>
        {!current && !typed && <span style={{ fontSize: TYPE.caption, color: K.muted }}>{t("none")}</span>}
        <CheckLine typed={typed} current={current} check={check.data} loading={check.isFetching} />
        {editable && (
          <SkuActions needReason={reasonNeeded(current, typed)} range={rule.range} reason={reason} onReason={setReason} ready={ready}
            busy={busy} onSave={() => void save(typed, reason, () => setReason(""))} />
        )}
        {!writer && <span style={{ fontSize: TYPE.caption, color: K.muted }}>{t("readOnly")}</span>}
        <Link href={SKU_PAGE} style={{ fontSize: TYPE.caption, color: K.accentDeep }}>{t("openList")}</Link>
      </div>
    </Section>
  );
}
