"use client";
// app/admin/tenant-qa/quality/PieceLineageTab.tsx — AA-1309: the drawer's Lineage tab: the tour, atom, segment or route
// and slate the piece came from, its goal, the angles offered, the seed, and what the writer was given.

import { Badge, K, KitLink, SPACE, TYPE, useAdminIdentity, useLang, useT, Callout } from "../../../_kit";
import { can } from "@/lib/rbac";
import { SeedLine, seedSkipText } from "../../_components/SeedLine";
import { D, QUESTION_SOURCE } from "./drawer.messages";
import { DrawerSection, ERROR_GAP, Muted, Pre } from "./pieceParts";
import { usePieceTrace, type AngleOption, type PieceTrace } from "./pieceTrace";
import type { PieceDetail, QuestionWithSource, WriterInput } from "./shared";
import { useLookup } from "./useCqText";
import { W } from "./workspace.messages";

function counts(c: Record<string, number> | undefined, source: (k: string) => string, none: string) {
  const parts = Object.entries(c || {}).map(([k, n]) => `${source(k)} ${n}`);
  return parts.length ? parts.join(" · ") : none;
}

function QuestionList({ title, rows }: { title: string; rows: QuestionWithSource[] }) {
  const source = useLookup(QUESTION_SOURCE);
  if (rows.length === 0) return null;
  return (
    <div style={{ marginBottom: SPACE.xs }}>
      <div style={{ fontSize: TYPE.caption, color: K.muted, marginBottom: SPACE["2xs"] }}>{title}</div>
      {rows.map((r, i) => (
        <div key={i} style={{ display: "flex", gap: SPACE.xs, alignItems: "baseline", fontSize: TYPE.caption, color: K.body }}>
          <span style={{ flexShrink: 0, display: "inline-flex" }}>
            <Badge tone={r.source === "writer" ? "warning" : "neutral"} dot={false}>{source(r.source)}</Badge>
          </span>
          <span>{r.question}</span>
        </div>
      ))}
    </div>
  );
}

function SearchQuestions({ wi }: { wi: WriterInput }) {
  const t = useT(D);
  const source = useLookup(QUESTION_SOURCE);
  if (!wi.question_sources) return null;
  const faq = wi.faq_questions || [];
  const real = faq.filter((f) => f.source !== "writer").length;
  return (
    <div>
      <div style={{ fontSize: TYPE.caption, fontWeight: 600, marginBottom: SPACE.xs }}>{t("searchQuestions")}</div>
      <div style={{ fontSize: TYPE.caption, color: K.body, marginBottom: SPACE.xs }}>
        <b>{t("candidates")}</b> {counts(wi.question_sources.candidates, source, t("none"))}<br />
        <b>{t("inScope")}</b> {counts(wi.question_sources.kept, source, t("none"))}<br />
        <b>{t("faqFromReal")}</b> {t("ofN", real, faq.length)}
      </div>
      <QuestionList title={t("givenToWriter")} rows={wi.search_questions || []} />
      <QuestionList title={t("finalFaq")} rows={faq} />
    </div>
  );
}

function Line({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div style={{ fontSize: TYPE.small, color: K.body, lineHeight: 1.7, overflowWrap: "anywhere" }}>
      <strong>{label}:</strong> {children}
    </div>
  );
}

function SourceLines({ source }: { source: PieceTrace["source"] }) {
  const w = useT(W);
  if (source.kind === "segment") {
    return <Line label={w("segment")}>{source.place ?? "—"}{source.action ? ` (${source.action})` : ""}</Line>;
  }
  if (source.kind !== "route") return null;
  return (
    <>
      <Line label={w("route")}>{w("days", String(source.first_day ?? "—"), String(source.last_day ?? "—"))}</Line>
      <Line label={w("hub")}>{source.hub_name ?? "—"}</Line>
    </>
  );
}

/** All the angles the request got, the chosen one marked. */
function Angles({ angles }: { angles: AngleOption[] }) {
  const w = useT(W);
  return (
    <DrawerSection title={w("anglesTitle", angles.length)}>
      {angles.length === 0 ? <Muted>{w("noAngles")}</Muted> : (
        <div style={{ display: "flex", flexDirection: "column", gap: SPACE.xs }}>
          {angles.map((a) => (
            <div key={a.option_id} style={{
              border: `1px solid ${a.chosen ? K.accent : K.line}`, borderRadius: 8, padding: SPACE.sm,
              background: a.chosen ? K.accentTint : "transparent",
            }}>
              <div style={{ fontSize: TYPE.small, fontWeight: 600, color: K.body, display: "flex", flexWrap: "wrap", alignItems: "center", gap: SPACE.xs }}>
                {a.name}
                {a.chosen && <Badge tone="accent">{w("chosen")}</Badge>}
                {a.recommended && !a.chosen && <Badge tone="neutral">{w("recommended")}</Badge>}
              </div>
              <div style={{ fontSize: TYPE.caption, color: K.ink3 }}>{a.why_it_works}</div>
            </div>
          ))}
        </div>
      )}
    </DrawerSection>
  );
}

/** What was asked for: the job that wrote it, the goal, the call to action, and whether it is a rewrite. */
function Request({ trace: p }: { trace: PieceTrace }) {
  const w = useT(W);
  const canOpenJob = can(useAdminIdentity().role, "ops.read");
  return (
    <>
      {p.job_id && canOpenJob && (
        <Line label={w("job")}><KitLink look="inline" href={`/admin/jobs?job=${p.job_id}`}>{w("jobLink")}</KitLink></Line>
      )}
      {p.goal && <Line label={w("goal")}>{p.goal}</Line>}
      {p.cta && <Line label={w("cta")}>{p.cta}</Line>}
      {p.is_buffer_retry && <Muted>{w("rewriteOf", p.sibling_piece_count)}</Muted>}
    </>
  );
}

function Origin({ trace: p }: { trace: PieceTrace }) {
  const w = useT(W);
  return (
    <>
      <DrawerSection title={w("lineage")}>
        <Line label={w("tour")}>{p.tour?.name ?? "—"}{p.tour?.destination ? ` (${p.tour.destination})` : ""}</Line>
        {p.atom && <Line label={w("atom")}>{p.atom.text}</Line>}
        <SourceLines source={p.source} />
        <Line label={w("slate")}>{p.source.kind === "direct_atom" ? w("slateDirect") : w("slatePicked")}</Line>
        <Request trace={p} />
      </DrawerSection>
      <Angles angles={p.angles} />
    </>
  );
}

function OriginSection({ pieceId }: { pieceId: string }) {
  const w = useT(W);
  const { allowed, trace, loading, error } = usePieceTrace(pieceId);
  if (!allowed) return null;
  if (error) return <Callout tone="danger" role="alert" style={ERROR_GAP}>{w("traceError", error)}</Callout>;
  if (loading) return <Muted>{w("loadingTrace")}</Muted>;
  return trace ? <Origin trace={trace} /> : <Muted>{w("noTrace")}</Muted>;
}

/** The brief the writer got: angle, goal, keyword, call to action, scope. */
function Brief({ wi }: { wi: WriterInput }) {
  const t = useT(D);
  return (
    <div style={{ fontSize: TYPE.caption, color: K.body }}>
      <b>{t("angle")}</b> {wi.angle?.name} — {wi.angle?.best_final_style}
      <br /><b>{t("goal")}</b> {wi.goal} · <b>{t("keyword")}</b> {wi.keyword || "—"} · <b>{t("cta")}</b> {wi.cta}
      {wi.scope && <><br /><b>{t("scope")}</b> {wi.scope}</>}
    </div>
  );
}

function StoredText({ title, label, text }: { title: string; label: string; text: string }) {
  return <div><div style={{ fontSize: TYPE.caption, fontWeight: 600, marginBottom: SPACE.xs }}>{title}</div><Pre label={label} text={text} /></div>;
}

function WriterGiven({ wi }: { wi: WriterInput | null }) {
  const t = useT(D);
  if (!wi) return <DrawerSection title={t("writerGiven")}><Muted>{t("notRecorded")}</Muted></DrawerSection>;
  const pack = (wi.brand_pack ?? {}) as Record<string, unknown>;
  const seed = wi.seed || "";
  return (
    <DrawerSection title={t("writerGiven")}>
      <div style={{ display: "flex", flexDirection: "column", gap: SPACE.sm }}>
        {!pack.core_idea && !pack.style_guide && (
          <div style={{ fontSize: TYPE.caption, background: K.amberSoft, padding: `${SPACE.xs} ${SPACE.sm}`, borderRadius: 6 }}>{t("thinBrand")}</div>
        )}
        <Brief wi={wi} />
        <StoredText title={t("seedChars", seed.length)} label={t("seedSection")} text={seed} />
        {wi.facts && <StoredText title={t("factsHeading")} label={t("factsHeading")} text={wi.facts} />}
        <SearchQuestions wi={wi} />
        <StoredText title={t("brandPack")} label={t("brandPack")} text={JSON.stringify(wi.brand_pack, null, 2)} />
      </div>
    </DrawerSection>
  );
}

export function PieceLineageTab({ piece: p }: { piece: PieceDetail }) {
  const t = useT(D);
  const lang = useLang();
  return (
    <>
      <OriginSection pieceId={p.piece_id} />
      {p.seed && (
        <DrawerSection title={t("seedSection")}>
          <SeedLine seed={p.seed} showSegment />
          {!p.seed.atom_id && seedSkipText(p.seed.skip_reason, lang) && (
            <div style={{ fontSize: TYPE.caption, color: K.muted, marginTop: SPACE.xs }}>{t("noSeed", seedSkipText(p.seed.skip_reason, lang) ?? "")}</div>
          )}
        </DrawerSection>
      )}
      <WriterGiven wi={p.writer_input} />
    </>
  );
}
