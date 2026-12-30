"use client";
// app/admin/upload/MatchListPanel.tsx — AA-1491: the optional match list of a file (new SKU, old tour id), for a tour whose
// new text no rule can find. The file is checked again with the list, and Save sends the same list.

import { useState } from "react";
import { Button, Callout, K, SPACE, TYPE, Textarea, mono, space, useT } from "../../_kit";
import { DR } from "./DuplicateReview.messages";
import { previewFile } from "./importApi";
import type { ImportFile } from "./importFiles";
import { UP } from "./messages";
import { parseMatchList } from "./reviewRows";

/** What the last check said: the error, else the pairs in use and the SKUs the chosen tabs do not hold. */
function ListState({ error, used, unused }: { error: string; used: number; unused: string[] }) {
  const t = useT(DR);
  if (error) return <Callout tone="danger" role="alert">{error}</Callout>;
  return (
    <>
      {used > 0 && <p style={{ margin: `${SPACE.xs} 0` }}>{t("listUsed", used - unused.length)}</p>}
      {unused.length > 0 && <Callout tone="warning">{t("listUnused", unused.join(", "))}</Callout>}
    </>
  );
}

export function MatchListPanel({ file, onUpdate }: {
  file: ImportFile; onUpdate: (id: string, change: Partial<ImportFile>) => void;
}) {
  const t = useT(DR);
  const u = useT(UP);
  const used = file.matches ?? [];
  const [text, setText] = useState(() => used.map((m) => `${m.sku}, ${m.tour_id}`).join("\n"));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  if (file.status !== "parsed") return null;

  async function check() {
    const { pairs, bad } = parseMatchList(text);
    if (bad !== null) { setError(t("listBad", bad)); return; }
    setBusy(true);
    setError("");
    try {
      const parseResult = await previewFile({ s3Key: file.s3Key ?? "", tabs: file.tabs, matches: pairs }, (s) => u("parseFailed", s));
      onUpdate(file.id, { parseResult, matches: pairs });
    } catch (err) {
      setError(err instanceof Error ? err.message : u("uploadFailed"));
    } finally {
      setBusy(false);
    }
  }

  return (
    <details data-testid="match-list" open={used.length > 0} style={{ padding: `${SPACE.sm} ${space(5)}`, fontSize: TYPE.caption, color: K.muted }}>
      <summary style={{ cursor: "pointer", fontWeight: 700, color: K.ink }}>{t("listTitle")}</summary>
      <p style={{ margin: `${SPACE.xs} 0` }}>{t("listIntro")}</p>
      <Textarea aria-label={t("listLabel")} placeholder={t("listLabel")} value={text} rows={4} disabled={busy}
        onChange={(e) => setText(e.target.value)} style={{ width: "100%", fontFamily: mono, fontSize: TYPE.caption }} />
      <ListState error={error} used={used.length} unused={file.parseResult?.match_list_unused ?? []} />
      <Button size="sm" disabled={busy || (!text.trim() && used.length === 0)} onClick={() => void check()} style={{ marginTop: SPACE.sm }}>
        {busy ? t("listBusy") : t("listApply")}
      </Button>
    </details>
  );
}
