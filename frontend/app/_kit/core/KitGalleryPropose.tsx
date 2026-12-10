// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
"use client";
// app/_kit/core/KitGalleryPropose.tsx
// AA-1241 — the kit gallery's propose / approve entry (core/KitGallery.tsx renders it): a PendingBand with four waiting
// proposals (the maker's own with Withdraw, others with Approve / Reject, the fold "Show all 4"), and the ProposeDrawer
// opened from "Propose a change" (the object band, the fields, the before / after preview, a required reason and an
// approver list). Local state only, nothing is sent; fixed demo dates, so every render is the same.

import { useState } from "react";
import { Button } from "./Buttons";
import { DateField } from "./DateField";
import { Field, Input } from "./FormControls";
import { PendingBand, type PendingItem } from "./PendingBand";
import { ProposeDrawer } from "./ProposeDrawer";
import { K, SPACE, TYPE } from "./tokens";
import { GALLERY_MESSAGES } from "./kitGallery.messages";
import { useT } from "./useI18n";

const NOOP = () => {};

export function ProposeApproveDemo() {
  const t = useT(GALLERY_MESSAGES);
  const [open, setOpen] = useState(false);
  const [margin, setMargin] = useState("18");
  const [from, setFrom] = useState("2027-01-01");
  const items: PendingItem[] = [
    { id: "p1", title: t("proposePending1"), at: "2026-10-08T09:30:00Z", reason: t("proposeReason1"), mine: true },
    { id: "p2", title: t("proposePending2"), by: t("proposeBy"), at: "2026-10-07T14:10:00Z", canApprove: true },
    { id: "p3", title: t("proposePending3"), by: t("proposeBy"), at: "2026-10-06T08:00:00Z", reason: t("proposeReason3"),
      approver: t("proposeApproverB") },
    { id: "p4", title: t("proposePending4"), by: t("proposeBy"), at: "2026-10-05T11:45:00Z", canApprove: true },
  ];
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: SPACE.md, maxWidth: 760, minWidth: 0 }}>
      <div data-kit-gallery-state="pending-withdraw">
        <PendingBand items={items} objectLabel={t("proposeObjectLabel")} onWithdraw={NOOP} onApprove={NOOP}
          onReject={NOOP} testId="kit-gallery-pending" />
      </div>
      <div style={{ fontSize: TYPE.caption, color: K.muted }}>{t("proposeBandNote")}</div>
      <div>
        <Button size="sm" variant="primary" data-kit-gallery-state="propose-open" onClick={() => setOpen(true)}>
          {t("proposeOpen")}
        </Button>
      </div>
      <ProposeDrawer
        open={open}
        onClose={() => setOpen(false)}
        title={t("proposeDrawerTitle")}
        objectLabel={t("proposeObjectLabel")}
        object={t("proposeObject")}
        intro={t("proposeIntro")}
        change={{
          before: { target_margin: "16%", valid_from: "2026-01-01" },
          after: { target_margin: `${margin}%`, valid_from: from },
          fieldLabels: { target_margin: t("proposeFieldMargin"), valid_from: t("proposeFieldFrom") },
        }}
        reason={{ required: true, initial: t("proposeReason1") }}
        approvers={[
          { value: "a", label: t("proposeApproverA") },
          { value: "b", label: t("proposeApproverB") },
        ]}
        onSubmit={() => setOpen(false)}
        testId="kit-gallery-propose"
      >
        <Field label={t("proposeMargin")} required>
          <Input value={margin} onChange={(e) => setMargin(e.target.value)} inputMode="decimal" />
        </Field>
        <Field label={t("proposeFrom")} required>
          <DateField value={from} onChange={setFrom} />
        </Field>
      </ProposeDrawer>
    </div>
  );
}
