"use client";
// app/admin/photos/ReviewCards.tsx — AA-1414: one card per question of Content › Photos › Review. A folder card shows the
// folder's photos and up to three tours with the reasons in words; a label card shows the photos that share a name, what
// the system thinks they show, and the answers. The cards decide nothing: they call `onAnswer` (ReviewPanel.tsx).

import type { ReactNode } from "react";
import { Badge, Button, K, Section, SPACE, TYPE, useLang, useT } from "../../_kit";
import { countryName } from "../../_kit/core/country";
import { evidence, otherPlaces, type Candidate, type FolderAction, type FolderItem, type LabelAction, type LabelItem,
  type PlaceRef } from "@/lib/photoReview";
import { Thumbs } from "./PhotoThumbs";
import { asReason, RV } from "./ReviewPanel.messages";

const muted = { fontSize: TYPE.small, color: K.muted } as const;
const row = { display: "flex", gap: SPACE.sm, flexWrap: "wrap", alignItems: "center" } as const;

function ReasonLine({ code }: { code: string | null }) {
  const t = useT(RV);
  const reason = asReason(code);
  return reason ? <div style={{ fontSize: TYPE.small, color: K.body }}>{t(reason)}</div> : null;
}

function Card({ testId, title, meta, sample, children }: {
  testId: string; title: string; meta: ReactNode; sample: string[]; children: ReactNode;
}) {
  return (
    <Section testId={testId} bodyStyle={{ padding: SPACE.lg, display: "grid", gap: SPACE.md }}>
      <div style={{ ...row, gap: SPACE.lg, alignItems: "flex-start" }}>
        <Thumbs h={72} urls={sample} label={title} />
        <div style={{ flex: "1 1 240px", minWidth: 0 }}>
          <h3 style={{ margin: 0, fontSize: TYPE.body, fontWeight: 600, color: K.ink, overflowWrap: "anywhere" }}>{title}</h3>
          <div style={muted}>{meta}</div>
        </div>
      </div>
      {children}
    </Section>
  );
}

/** One offered tour: its name and length, why it is offered, and its two answers. */
function TourChoice({ item, candidate: c, canWrite, onAnswer }: {
  item: FolderItem; candidate: Candidate; canWrite: boolean; onAnswer: (action: FolderAction, tour: { id: string; name: string }) => void;
}) {
  const t = useT(RV);
  const lang = useLang();
  const tour = { id: c.tour_id, name: c.name };
  const linked = item.tour?.id === c.tour_id;
  const said = evidence(c).map((e) => {
    const say = t as unknown as (key: string, ...args: number[]) => string;
    return say(e.key, ...e.args);
  });
  return (
    <div data-testid="photo-review-candidate" style={{ ...row, justifyContent: "space-between", borderTop: `1px solid ${K.line2}`,
      paddingTop: SPACE.sm }}>
      <div style={{ flex: "1 1 260px", minWidth: 0 }}>
        <div style={{ ...row, fontSize: TYPE.body, color: K.ink }}>
          <span style={{ fontWeight: 600, overflowWrap: "anywhere" }}>{c.name}</span>
          {c.days != null && <span style={muted}>{t("days", c.days)}</span>}
          {c.country !== item.country_iso2 && <Badge tone="info">{countryName(c.country, lang)}</Badge>}
          {linked && <Badge tone="success">{t("linkedNow")}</Badge>}
        </div>
        <div style={muted}>{said.join(" · ")}</div>
      </div>
      {canWrite && (
        <div style={row}>
          <Button size="sm" variant="secondary" ariaLabel={`${t(linked ? "keepTour" : "useTour")}: ${c.name}`}
            onClick={() => onAnswer("link", tour)}>{t(linked ? "keepTour" : "useTour")}</Button>
          <Button size="sm" variant="ghost" ariaLabel={`${t("notThisTour")}: ${c.name}`}
            onClick={() => onAnswer("reject_candidate", tour)}>{t("notThisTour")}</Button>
        </div>
      )}
    </div>
  );
}

/** The linked tour of a folder whose candidates do not name it (a renamed hand link). */
function LinkedNow({ item }: { item: FolderItem }) {
  const t = useT(RV);
  if (!item.tour || item.candidates.some((c) => c.tour_id === item.tour?.id)) return null;
  return (
    <div style={{ ...row, fontSize: TYPE.small, color: K.body }}>
      <Badge tone="success">{t("linkedNow")}</Badge> <b>{item.tour.name}</b> {item.tour.duration}
    </div>
  );
}

export function FolderCard({ item, canWrite, onAnswer, onSearch, onCover }: {
  item: FolderItem; canWrite: boolean; onSearch: () => void;
  onAnswer: (action: FolderAction, tour?: { id: string; name: string }) => void;
  onCover?: (tour: { id: string; name: string }) => void;   // AA-1435: the linked tour's cover picker
}) {
  const t = useT(RV);
  return (
    <Card testId="photo-review-folder" title={item.folder_path || item.source} sample={item.sample}
      meta={<>{item.country} · {t("photos", item.photos)} · <a href={item.url} target="_blank" rel="noreferrer"
        style={{ color: K.accentDeep, textDecoration: "underline" }}>{t("openInDrive")}</a></>}>
      <ReasonLine code={item.reason} />
      <LinkedNow item={item} />
      {item.candidates.length === 0 && <div style={muted}>{t("noCandidates")}</div>}
      {item.candidates.map((c) => <TourChoice key={c.tour_id} item={item} candidate={c} canWrite={canWrite} onAnswer={onAnswer} />)}
      {canWrite && (
        <div style={row}>
          <Button size="sm" onClick={onSearch}>{t("otherTour")}</Button>
          <Button size="sm" variant="ghost" onClick={() => onAnswer("library")}>{t("placeFolder")}</Button>
          <Button size="sm" variant="ghost" onClick={() => onAnswer("no_tour")}>{t("noTour")}</Button>
          {item.tour && onCover && (
            <Button size="sm" variant="ghost" testId="photo-review-cover"
              onClick={() => item.tour && onCover({ id: item.tour.id, name: item.tour.name })}>{t("chooseCover")}</Button>
          )}
        </div>
      )}
    </Card>
  );
}

/** What the system thinks the photos show: a place, or another country. */
function Guess({ item }: { item: LabelItem }) {
  const t = useT(RV);
  const abroad = item.kind === "wrong_country";
  const place = item.suggestion?.name ?? null;
  if (!abroad && !place) return null;
  return (
    <div style={{ fontSize: TYPE.body, fontWeight: 600, color: K.ink }} data-testid="photo-review-guess">
      {abroad ? t("looksLikeCountry", item.found_country ?? "", place) : t("looksLike", place ?? "")}
    </div>
  );
}

function LabelAnswers({ item, onAnswer, onSearch }: {
  item: LabelItem; onSearch: () => void; onAnswer: (action: LabelAction, place?: PlaceRef) => void;
}) {
  const t = useT(RV);
  const abroad = item.kind === "wrong_country";
  return (
    <div style={row}>
      {(abroad || item.suggestion) && (
        <Button size="sm" variant="primary" onClick={() => onAnswer("accept", item.suggestion ?? undefined)}>{t("accept")}</Button>
      )}
      {abroad && <Button size="sm" onClick={() => onAnswer("dismiss")}>{t("rightHere")}</Button>}
      {otherPlaces(item).map((p) => (
        <Button key={p.destination_id} size="sm" onClick={() => onAnswer("set", p)}>{p.name}</Button>
      ))}
      <Button size="sm" onClick={onSearch}>{t("choosePlace")}</Button>
      {!abroad && <Button size="sm" variant="ghost" onClick={() => onAnswer("dismiss")}>{t("notAPlace")}</Button>}
      <Button size="sm" variant="ghost" onClick={() => onAnswer("reject")}>{t("reject")}</Button>
    </div>
  );
}

export function LabelCard({ item, canWrite, onAnswer, onSearch }: {
  item: LabelItem; canWrite: boolean; onSearch: () => void; onAnswer: (action: LabelAction, place?: PlaceRef) => void;
}) {
  const t = useT(RV);
  const where = item.folders.length ? t("inFolders", item.folders[0] || item.country, item.folder_count - 1) : "";
  return (
    <Card testId="photo-review-label" title={item.label || t("noName")} sample={item.sample}
      meta={<>{[item.country, t("photos", item.photos), where].filter(Boolean).join(" · ")}
        {item.tours.length > 0 && <div>{t("onTours", item.tours.join(", "))}</div>}</>}>
      <Guess item={item} />
      <ReasonLine code={item.reason} />
      {canWrite && <LabelAnswers item={item} onAnswer={onAnswer} onSearch={onSearch} />}
    </Card>
  );
}
