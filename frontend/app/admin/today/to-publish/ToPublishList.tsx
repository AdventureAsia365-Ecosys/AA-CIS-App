"use client";
// app/admin/today/to-publish/ToPublishList.tsx — AA-1406: tour content waiting for an approver. One read, GET
// /api/admin/my-work/content-to-publish (?mine=1 for the writer's own), the same FROM / WHERE as the Today tile, so the
// count here is the tile's count. Each row opens its draft (a hand-made tour in the content workspace, a sheet tour in
// Master Content; AA-1407 PR 3: a hotel or service copy draft its Supply copy page, an AA content draft its group's
// editor). Those two belong to no tour: their tour_id is null (lib/myWork.ts toPublishHref). Read only: publishing
// happens on the draft, through the API's gate.
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useMemo } from "react";
import { Badge, DataTable, DateText, PageFrame, PageHeader, apiGet, useT, type ColumnDef } from "../../../_kit";
import { TO_PUBLISH_API, toPublishHref, toPublishKind, type ToPublishAnswer, type ToPublishItem } from "@/lib/myWork";
import { TO_PUBLISH } from "./messages";

const TYPE_KEY = { wording: "typeWording", facts: "typeFacts", supply: "typeSupply", aa_content: "typeAaContent" } as const;

export default function ToPublishList() {
  const t = useT(TO_PUBLISH);
  const mine = useSearchParams().get("mine") === "1";
  const q = useQuery({
    queryKey: ["today-to-publish", mine],
    queryFn: () => apiGet<ToPublishAnswer>(`${TO_PUBLISH_API}?mine=${mine ? "1" : "0"}&limit=200`),
    retry: false,
  });
  const columns = useMemo<ColumnDef<ToPublishItem, unknown>[]>(() => [
    {
      id: "label", header: t("colTour"), accessorFn: (r) => r.label,
      cell: (c) => <Link href={toPublishHref(c.row.original)}>{c.row.original.label}</Link>,
    },
    {
      id: "type", header: t("colType"), accessorFn: (r) => r.type,
      cell: (c) => {
        const kind = toPublishKind(c.row.original.kind);
        return <Badge tone="neutral">{kind ? t(TYPE_KEY[kind]) : c.row.original.type}</Badge>;
      },
    },
    {
      id: "entered_at", header: t("colSince"), accessorFn: (r) => r.entered_at ?? "",
      cell: (c) => <DateText value={c.row.original.entered_at} withTime />,
    },
  ], [t]);
  return (
    <PageFrame>
      <PageHeader
        title={mine ? t("titleMine") : t("title")}
        description={mine ? t("descriptionMine") : t("description")}
        back={{ href: "/admin/today", label: t("back") }}
        actions={q.data ? <Badge tone="neutral">{t("count", q.data.count)}</Badge> : undefined}
      />
      <DataTable
        tableId="today-to-publish"
        data={q.data?.items ?? []}
        columns={columns}
        getRowId={(r) => r.id}
        loading={q.isLoading}
        error={q.isError ? t("loadError") : null}
        onRetry={() => void q.refetch()}
        emptyTitle={t("emptyTitle")}
        emptyDescription={mine ? t("emptyMine") : t("emptyDescription")}
      />
    </PageFrame>
  );
}
