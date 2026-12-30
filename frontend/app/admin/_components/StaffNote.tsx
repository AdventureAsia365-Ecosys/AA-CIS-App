"use client";
// app/admin/_components/StaffNote.tsx — AA-1488: what a person has to check on a waiting row, read and written on the row
// itself (Review Queue, Duplicate Review), so no list lives in a file beside CIS. The note is plain text (at most 2000
// characters, the API's limit); saving an empty one removes it.

import { useState } from "react";
import { Pencil, StickyNote } from "lucide-react";
import { Button, Callout, Field, K, SPACE, TYPE, Textarea, useT } from "../../_kit";
import { NOTE } from "./StaffNote.messages";

const pre = { whiteSpace: "pre-line", overflowWrap: "anywhere" } as const;

/** The note in a table cell: the whole text, never cut, so nobody has to open the row to know why it waits. */
export function NoteLine({ note }: { note: string | null | undefined }) {
  const t = useT(NOTE);
  if (!note) return null;
  return (
    <div data-testid="staff-note-line" style={{ ...pre, fontSize: TYPE.caption, color: K.ink, maxWidth: 360, lineHeight: 1.4 }}>
      <b>{t("title")}:</b> {note}
    </div>
  );
}

/** Whether a typed note is not saved yet. */
export function noteDirty(note: string | null | undefined, draft: string | null): boolean {
  return draft !== null && draft.trim() !== (note ?? "").trim();
}

/** The note of one row with its editor. The page holds `draft` (null: not being edited), so a reload of the row or a closed
 * drawer never loses the text typed. `onSave` throws when the row refused it: the text typed stays. */
export function StaffNote({ note, draft, onDraft, canEdit, onSave }: {
  note: string | null | undefined; draft: string | null; onDraft: (draft: string | null) => void; canEdit: boolean;
  onSave: (note: string) => Promise<unknown>;
}) {
  const t = useT(NOTE);
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);

  async function save() {
    if (draft === null) return;
    setBusy(true);
    setFailed(false);
    try {
      await onSave(draft.trim());
      onDraft(null);
    } catch {
      setFailed(true);
    } finally {
      setBusy(false);
    }
  }

  if (draft !== null) {
    return (
      <div data-testid="staff-note-editor" style={{ display: "grid", gap: SPACE.sm }}>
        <Field label={t("title")}>
          <Textarea value={draft} onChange={(e) => onDraft(e.target.value)} maxLength={2000} rows={3} disabled={busy}
            placeholder={t("placeholder")} />
        </Field>
        {failed && <Callout tone="danger" role="alert">{t("failed")}</Callout>}
        <div style={{ display: "flex", flexWrap: "wrap", gap: SPACE.sm }}>
          <Button size="sm" variant="primary" disabled={busy || !noteDirty(note, draft)} onClick={() => void save()}>
            {t("save")}
          </Button>
          <Button size="sm" variant="ghost" disabled={busy} onClick={() => { onDraft(null); setFailed(false); }}>{t("cancel")}</Button>
        </div>
      </div>
    );
  }
  if (!note) {
    if (!canEdit) return null;
    return (
      <div><Button size="sm" variant="ghost" onClick={() => onDraft("")}><StickyNote size={12} /> {t("add")}</Button></div>
    );
  }
  return (
    <Callout tone="warning" title={t("title")} testId="staff-note"
      actions={canEdit && <Button size="sm" variant="ghost" onClick={() => onDraft(note)}><Pencil size={12} /> {t("edit")}</Button>}>
      <span style={pre}>{note}</span>
    </Callout>
  );
}
