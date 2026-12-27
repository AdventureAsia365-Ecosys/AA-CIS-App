"use client";
// app/admin/platform/alerts/AlertDetails.tsx — AA-1311: everything the catalogue knows about one alert (?alert=<id>).
import { Drawer, K, SPACE, TYPE, mono, sans, useFormat, useT, Fact, FactList } from "../../../_kit";
import { meaning, nextStep, type CatalogueRow, type Receivers } from "@/lib/alertsCatalogue";
import { CATALOGUE } from "./catalogue.messages";
import { CauseLinks, GoLink, SeverityBadge, StateBadge, WhoGets } from "./parts";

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
      {r.component && <Fact label={t("fComponent")}>{r.component}</Fact>}
      {r.source === "budgets" && <Fact label={t("fAccount")}>{r.account_id ?? t("accountMissing")}</Fact>}
      {r.coverage_gap && <Fact label={t("fGap")}>{r.coverage_gap}</Fact>}
    </>
  );
}

function Fields({ r, receivers }: { r: CatalogueRow; receivers: Receivers | undefined }) {
  const t = useT(CATALOGUE);
  const { formatDateTime } = useFormat();
  const todo = nextStep(r);
  return (
    <FactList layout="rows">
      <Fact label={t("colState")}><StateBadge state={r.state} /></Fact>
      {r.state_since && <Fact label={t("fSince")}>{formatDateTime(r.state_since)}</Fact>}
      {r.last_alert_at && <Fact label={t("lastAlert")}>{formatDateTime(r.last_alert_at)}</Fact>}
      <Fact label={t("colSeverity")}><SeverityBadge severity={r.severity} /></Fact>
      {todo && <Fact label={t("next")}>{todo}</Fact>}
      <Fact label={t("whoGets")}><WhoGets r={r} receivers={receivers} /></Fact>
      <Fact label={t("fChannel")}>{r.channel.join(", ") || "—"}</Fact>
      <Fact label={t("fCondition")}>{r.condition ?? "—"}</Fact>
      <Fact label={t("colThreshold")}>{r.threshold ?? "—"}</Fact>
      <Fact label={t("fChange")}><ChangeIn r={r} /></Fact>
      <Fact label={t("colApp")}>{r.app_label}</Fact>
      <Fact label={t("type")}>{t(`type_${r.type}` as "type_metric")}</Fact>
      <Fact label={t("fOwner")}>{r.owner_role}</Fact>
      <OptionalFields r={r} />
      <Fact label={t("fName")}><span style={{ fontFamily: mono, fontSize: TYPE.caption }}>{r.name}</span></Fact>
    </FactList>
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
