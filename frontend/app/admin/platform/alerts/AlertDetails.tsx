"use client";
// app/admin/platform/alerts/AlertDetails.tsx — AA-1311: everything the catalogue knows about one alert (?alert=<id>).
import {
  Drawer, K, SPACE, TYPE, mono, sans, useFormat, useT,
} from "../../../_kit";
import { meaning, nextStep, type CatalogueRow, type Receivers } from "@/lib/alertsCatalogue";
import { CATALOGUE } from "./catalogue.messages";
import { CauseLinks, GoLink, SeverityBadge, StateBadge, WhoGets } from "./parts";

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <>
      <dt style={{ color: K.muted, fontSize: TYPE.caption }}>{label}</dt>
      <dd style={{ margin: 0, minWidth: 0, overflowWrap: "anywhere", color: K.ink }}>{children}</dd>
    </>
  );
}

function ChangeIn({ r }: { r: CatalogueRow }) {
  const t = useT(CATALOGUE);
  return (
    <span style={{ display: "grid", gap: SPACE["2xs"] }}>
      {r.edit_href
        ? <GoLink href={r.edit_href}>{r.edit_href.startsWith("https://") ? t("openTerraform") : t("openSettings")}</GoLink>
        : t(`edit_${r.editable_via}` as "edit_none")}
      {r.threshold_source && <span style={{ fontSize: TYPE.caption, color: K.muted }}>{r.threshold_source}</span>}
    </span>
  );
}

/** The rows only some alerts have. */
function OptionalFields({ r }: { r: CatalogueRow }) {
  const t = useT(CATALOGUE);
  return (
    <>
      {r.component && <Field label={t("fComponent")}>{r.component}</Field>}
      {r.source === "budgets" && <Field label={t("fAccount")}>{r.account_id ?? t("accountMissing")}</Field>}
      {r.coverage_gap && <Field label={t("fGap")}>{r.coverage_gap}</Field>}
    </>
  );
}

function Fields({ r, receivers }: { r: CatalogueRow; receivers: Receivers | undefined }) {
  const t = useT(CATALOGUE);
  const { formatDateTime } = useFormat();
  const todo = nextStep(r);
  return (
    <dl style={{
      display: "grid", gridTemplateColumns: "minmax(96px, max-content) minmax(0, 1fr)", gap: `${SPACE.sm} ${SPACE.lg}`,
      margin: 0, fontSize: TYPE.small, lineHeight: 1.5,
    }}>
      <Field label={t("colState")}><StateBadge state={r.state} /></Field>
      {r.state_since && <Field label={t("fSince")}>{formatDateTime(r.state_since)}</Field>}
      {r.last_alert_at && <Field label={t("lastAlert")}>{formatDateTime(r.last_alert_at)}</Field>}
      <Field label={t("colSeverity")}><SeverityBadge severity={r.severity} /></Field>
      {todo && <Field label={t("next")}>{todo}</Field>}
      <Field label={t("whoGets")}><WhoGets r={r} receivers={receivers} /></Field>
      <Field label={t("fChannel")}>{r.channel.join(", ") || "—"}</Field>
      <Field label={t("fCondition")}>{r.condition ?? "—"}</Field>
      <Field label={t("colThreshold")}>{r.threshold ?? "—"}</Field>
      <Field label={t("fChange")}><ChangeIn r={r} /></Field>
      <Field label={t("colApp")}>{r.app_label}</Field>
      <Field label={t("type")}>{t(`type_${r.type}` as "type_metric")}</Field>
      <Field label={t("fOwner")}>{r.owner_role}</Field>
      <OptionalFields r={r} />
      <Field label={t("fName")}><span style={{ fontFamily: mono, fontSize: TYPE.caption }}>{r.name}</span></Field>
    </dl>
  );
}

export default function AlertDetails({ row, receivers, onClose }: {
  row: CatalogueRow | null; receivers: Receivers | undefined; onClose: () => void;
}) {
  return (
    <Drawer open={!!row} onClose={onClose} title={row ? meaning(row) : ""} testId="alert-details">
      {row && (
        <div style={{ display: "grid", gap: SPACE.lg, fontFamily: sans }}>
          <div style={{ display: "flex", flexWrap: "wrap", gap: SPACE.lg, alignItems: "center" }}><CauseLinks r={row} /></div>
          <Fields r={row} receivers={receivers} />
        </div>
      )}
    </Drawer>
  );
}
