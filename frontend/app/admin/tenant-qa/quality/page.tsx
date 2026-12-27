"use client";
// app/admin/tenant-qa/quality/page.tsx — Tenant content QA › Content quality (AA-769; one workspace since AA-1309).
//
// The tenant always receives its content and sees no gate, score, held state or flag (AA-770). Here AA sees all of it,
// for every tenant:
//   Social pieces  one line per piece with saved views and every filter in the URL, or the same pieces grouped by gate
//                  (`group=gate`, was the Gate stats tab). A row opens the drawer (`piece=<id>`, its tab in `part`):
//                  Text, Lineage, Gates, Publish.
//   Tour rewrites  every tenant tour version with its score, checks and escalations (`tab=versions`, `version=<id>`).
// The Content Trace page is this page now: /admin/tenant-qa/trace answers 307 here with its query kept (lib/adminIa.ts),
// and its lineage, retry reasons and publish record are in the drawer. `?tab=cards` answers 307 to Place cards (AA-1039).
// API: /admin/content-quality/* and, for lineage and publish, /admin/a4/content-log, via the BFF.

import { Suspense } from "react";
import SocialContentSubNav, { SocialContentSplit } from "../../_components/SocialContentSubNav";
import {
  FilterField, PageFrame, PageHeader, SPACE, SegmentedControl, Tabs, ToastProvider, useT, useUrlFilters,
} from "../../../_kit";
import { GatePivot } from "./GatePivot";
import { M } from "./messages";
import PieceDrawer, { piecePart } from "./PieceDrawer";
import { PiecesList } from "./PiecesList";
import TourVersionDrawer from "./TourVersionDrawer";
import { VersionsTab } from "./VersionsTab";
import { W } from "./workspace.messages";

const column: React.CSSProperties = { display: "flex", flexDirection: "column", gap: SPACE.md, minWidth: 0 };

function Pieces() {
  const w = useT(W);
  const { get, setMany } = useUrlFilters();
  // `tab=stats` is the address the gate statistics had as a tab of their own
  const byGate = get("group") === "gate" || get("tab") === "stats";
  return (
    <div style={column}>
      <div>
        <FilterField label={w("groupBy")} as="div">
          <SegmentedControl label={w("groupBy")} size="sm" testId="cq-group-by" value={byGate ? "gate" : "piece"}
            options={[{ value: "piece", label: w("groupPiece") }, { value: "gate", label: w("groupGate") }]}
            onChange={(v) => setMany({ group: v === "gate" ? "gate" : null, tab: null })} />
        </FilterField>
      </div>
      {byGate ? <GatePivot /> : <PiecesList />}
    </div>
  );
}

function Drawers() {
  const { get, setMany } = useUrlFilters();
  // every change here keeps the page of the list behind the drawer
  const change = (patch: Record<string, string | null>) => setMany({ ...patch, page: get("page") || null });
  const piece = get("piece");
  const version = get("version");
  return (
    <>
      {piece && (
        <PieceDrawer key={piece} pieceId={piece} part={piecePart(get("part"))}
          onPart={(p) => change({ part: p === "text" ? null : p })} onClose={() => change({ piece: null, part: null })} />
      )}
      {version && <TourVersionDrawer id={version} onClose={() => change({ version: null })} />}
    </>
  );
}

function Workspace() {
  const t = useT(M);
  const { get, params, setMany } = useUrlFilters();
  const tab = get("tab") === "versions" ? "versions" : "pieces";
  const tabs = [{ key: "pieces", label: t("tabPieces") }, { key: "versions", label: t("tabVersions") }];
  const pick = (key: string) => setMany({
    ...Object.fromEntries([...params.keys()].map((k) => [k, null])), tenant: get("tenant") || null,
    tab: key === "versions" ? key : null });
  return (
    <>
      {/* width/maxWidth 100%: in the phone column layout a flex-start child would shrink-wrap to its widest row and
          overflow the page (UI smoke, 390px). */}
      <div data-testid="content-quality-ready" style={{ ...column, flex: 1, width: "100%", maxWidth: "100%" }}>
        <Tabs tabs={tabs} active={tab} onChange={pick} ariaLabel={t("title")} />
        {tab === "versions" ? <VersionsTab /> : <Pieces />}
      </div>
      <Drawers />
    </>
  );
}

export default function ContentQualityPage() {
  const t = useT(M);
  return (
    <ToastProvider>
      <PageFrame>
        <PageHeader title={t("title")} description={t("description")} />
        <SocialContentSplit gap={16} stack>
          <SocialContentSubNav active="content_quality" />
          {/* the filters read the URL: useSearchParams needs a Suspense boundary for `next build` */}
          <Suspense fallback={null}><Workspace /></Suspense>
        </SocialContentSplit>
      </PageFrame>
    </ToastProvider>
  );
}
