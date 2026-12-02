"use client";
// app/admin/content-workspace/_parts/TripPlannerPreview.tsx — AA-1181 (b): "Preview on TripPlanner" beside the editor.
// A content writer makes a short-lived signed link (POST …/tours/{id}/tripplanner-preview) that opens the hand-made tour
// on TripPlanner, laid out like its public tour page, before it is published. The link works for the lifetime setting
// and only while the facts and the wording stay as they were; the panel says so and drops the link after a new save
// (the editor keys it by the last save). Kit components only (ADR 0016).

import { useEffect, useState } from "react";
import { ApiError, Button, K, Section, apiSend, useFormat, useT, type Translator, SPACE, TYPE } from "../../../_kit";
import {
  canPreview, msUntilExpiry, previewErrorKey, previewIssueUrl, type PreviewLink,
} from "@/lib/contentWorkspacePreview";
import type { TourView } from "@/lib/contentWorkspace";
import { CW } from "../messages";
import { stack } from "./stack";

const small: React.CSSProperties = { margin: 0, fontSize: TYPE.caption, color: K.muted };

type T = Translator<typeof CW.en>;

/** The issued link, the copy state and the expiry timer of one panel. */
function usePreviewLink(tourId: string, t: T) {
  const [link, setLink] = useState<PreviewLink | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [expiredAt, setExpiredAt] = useState<string | null>(null);
  useEffect(() => {
    if (!link) return undefined;
    const id = setTimeout(() => setExpiredAt(link.expires_at), msUntilExpiry(link, Date.now()));
    return () => clearTimeout(id);
  }, [link]);
  const make = async () => {
    setBusy(true);
    setError(null);
    try {
      setLink(await apiSend<PreviewLink>(previewIssueUrl(tourId), { method: "POST" }));
    } catch (e) {
      setLink(null);
      setError(t(previewErrorKey(e instanceof ApiError ? e.code : null)));
    } finally {
      setBusy(false);
    }
  };
  return { link, busy, error, make, expired: !!link && expiredAt === link.expires_at };
}

function LinkBox({ link, expired, t }: { link: PreviewLink; expired: boolean; t: T }) {
  const { formatDateTime } = useFormat();
  const [copied, setCopied] = useState<"copied" | "failed" | null>(null);
  const copy = () => {
    const clip = typeof navigator !== "undefined" ? navigator.clipboard : undefined;
    if (!clip?.writeText) {
      setCopied("failed");
      return;
    }
    clip.writeText(link.url).then(() => setCopied("copied"), () => setCopied("failed"));
  };
  return (
    <div data-testid="cw-tp-preview-link" style={stack(6)}>
      <a href={link.url} target="_blank" rel="noopener noreferrer"
        style={{ fontSize: TYPE.small, color: K.accentDeep, overflowWrap: "anywhere" }}>{t("tpvOpen")}</a>
      <p style={small}>{expired ? t("tpvExpired") : t("tpvExpires", formatDateTime(link.expires_at))}</p>
      <div style={{ display: "flex", gap: SPACE.sm, alignItems: "center", flexWrap: "wrap" }}>
        <Button size="sm" variant="ghost" onClick={copy} disabled={expired} testId="cw-tp-preview-copy">
          {t("tpvCopy")}</Button>
        {copied && <span role="status" style={small}>{copied === "copied" ? t("tpvCopied") : t("tpvCopyFailed")}</span>}
      </div>
    </div>
  );
}

export function TripPlannerPreview({ view, writer, dirty }: { view: TourView; writer: boolean; dirty: boolean }) {
  const t = useT(CW);
  const p = usePreviewLink(view.tour_id, t);
  if (view.entry_origin !== "manual") return null;
  const allowed = canPreview(view, writer);
  return (
    <Section title={t("tpvTitle")} testId="cw-tp-preview">
      <div style={stack(8)}>
        <p style={small}>{t("tpvIntro")}</p>
        {!writer && <p style={small}>{t("tpvNoWriter")}</p>}
        {dirty && allowed && <p role="status" style={{ ...small, color: K.amberDeep }}>{t("tpvUnsaved")}</p>}
        <div>
          <Button size="sm" variant="secondary" disabled={!allowed || p.busy} onClick={() => void p.make()}
            testId="cw-tp-preview-make">
            {p.busy ? t("tpvMaking") : t("tpvMake")}
          </Button>
        </div>
        {p.error && <p data-testid="cw-tp-preview-error" role="status" style={{ ...small, color: K.amberDeep }}>
          {p.error}</p>}
        {p.link && <LinkBox link={p.link} expired={p.expired} t={t} />}
        <p style={small}>{t("tpvRules")}</p>
      </div>
    </Section>
  );
}
