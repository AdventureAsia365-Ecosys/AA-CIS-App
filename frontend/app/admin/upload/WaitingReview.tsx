"use client";
// app/admin/upload/WaitingReview.tsx — AA-1488: the imports whose Duplicate Review is not finished (GET
// /admin/upload-staging). A row nobody decided is kept, so its review can be opened again here after the page was closed.

import { useCallback, useEffect, useState } from "react";
import { Button, DateText, Eyebrow, K, SPACE, Section, TYPE, useT } from "../../_kit";
import { LoadError } from "../../_kit/core/LoadError";
import { uploadFileName } from "@/lib/uploadFileName";
import { DuplicateReview } from "./DuplicateReview";
import { UP } from "./messages";

interface WaitingImport { batch_id: string; waiting: number; filename: string | null; created_at: string | null }

/** `openIds`: the reviews the import flow shows itself. `refreshKey` changes when an import was saved. */
export function WaitingReview({ openIds, refreshKey, onTour }: { openIds: string[]; refreshKey: number; onTour: () => void }) {
  const t = useT(UP);
  const [imports, setImports] = useState<WaitingImport[]>([]);
  const [failed, setFailed] = useState(false);
  const [opened, setOpened] = useState<string | null>(null);
  const openKey = openIds.join(",");
  const load = useCallback(() => fetch("/api/admin/upload-staging")
    .then(async (r) => { if (!r.ok) throw new Error(String(r.status)); return r.json(); })
    .then((d) => { setImports(d.imports ?? []); setFailed(false); })
    .catch(() => setFailed(true)), []);
  useEffect(() => { void load(); }, [load, refreshKey, openKey]);

  if (failed) return <LoadError message={t("waitingFailed")} onRetry={() => void load()} />;
  const shown = imports.filter((i) => !openIds.includes(i.batch_id));
  if (shown.length === 0 && !opened) return null;
  if (opened) {
    return (
      <div data-testid="waiting-review-open" style={{ marginTop: SPACE["2xl"] }}>
        <DuplicateReview batchIds={[opened]} busy={false} onTour={onTour} onDone={() => { setOpened(null); void load(); }} />
      </div>
    );
  }
  return (
    <div data-testid="waiting-review" style={{ marginTop: SPACE["2xl"] }}>
      <Section>
        <Eyebrow>{t("waitingTitle")}</Eyebrow>
        <p style={{ fontSize: TYPE.caption, color: K.muted, margin: `0 0 ${SPACE.md}` }}>{t("waitingIntro")}</p>
        {shown.map((i) => {
          const name = i.filename ? uploadFileName(i.filename) : i.batch_id.slice(0, 8);
          return (
            <div key={i.batch_id} style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: SPACE.md,
              padding: `${SPACE.sm} 0`, borderTop: `1px solid ${K.line}` }}>
              <span style={{ flex: "1 1 200px", minWidth: 0, fontWeight: 600, fontSize: TYPE.small, overflowWrap: "anywhere" }}>{name}</span>
              <DateText value={i.created_at} relative style={{ fontSize: TYPE.caption, color: K.muted }} />
              <span style={{ fontSize: TYPE.caption, color: K.body }}>{t("waitingN", i.waiting)}</span>
              <Button size="sm" aria-label={t("waitingOpenFor", name)} onClick={() => setOpened(i.batch_id)}>{t("waitingOpen")}</Button>
            </div>
          );
        })}
      </Section>
    </div>
  );
}
