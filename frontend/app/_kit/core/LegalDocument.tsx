// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
// app/_kit/core/LegalDocument.tsx
// AA-1346 (S300 UI audit, "legal centre layout"): the one layout of a legal page (privacy notice, terms, data page) in
// every app. No client code: it renders on the server, and TripPlanner gets it too (tokens profile).
//
//   <LegalDocument title="Privacy notice" status="Draft" meta="Draft v0.7 · last updated 12 November 2026" notice={<DraftBanner />}
//     intro={<p>…</p>} inBrief={[{ section: "rights", text: "You can ask to see …" }]}>
//     <LegalSection id="collect" title="1. What we collect">…</LegalSection>
//     <LegalSection id="ai" title="2. AI features"><LegalAiFacts facts={…} /> …</LegalSection>
//   </LegalDocument>
//
// - Contents: read from the LegalSection children that have a title (direct children, not inside a fragment or another
//   component). A rail on the left that stays in view from 1024 px, a folded list below it. One titled section: no contents.
// - `inBrief`: sentences the page itself says, each linked to its section. Never a new promise.
// - A section id is a public link target (/terms#ai): do not rename one.
// - The page keeps its own <main>, app bar and footer. Leave `title` out when the page already shows its h1.
// - Colours come from the tokens, so light, dark and an agency's theme work. Print: black on white, no contents.

import { Children, isValidElement, type CSSProperties, type ReactElement, type ReactNode } from "react";
import { LEGAL_DOCUMENT_MESSAGES } from "./legalDocument.messages";
import { translator, type Lang } from "./i18n";
import { COLUMN_BREAKPOINTS, K, LEADING, RADIUS, SPACE, TYPE, serif } from "./tokens";

const TEXT_COLUMN = 720;
const RAIL = 220;

const LEGAL_CSS =
  `.aa-kit-legal{--aa-kit-legal-size:${TYPE.body};min-width:0;color:${K.body};font-size:var(--aa-kit-legal-size);line-height:1.65}` +
  `.aa-kit-legal--reading{--aa-kit-legal-size:${TYPE.h3}}` +
  `.aa-kit-legal__main{min-width:0;max-width:${TEXT_COLUMN}px;margin:0 auto;overflow-wrap:break-word}` +
  `.aa-kit-legal--wide .aa-kit-legal__main{max-width:none}` +
  `.aa-kit-legal__rail{display:none}` +
  `.aa-kit-legal h1,.aa-kit-legal h2,.aa-kit-legal h3{color:${K.ink};font-weight:600;margin:0}` +
  `.aa-kit-legal h1{font-family:${serif};font-size:${TYPE.h1};line-height:${LEADING.h1}}` +
  `.aa-kit-legal h2{font-family:${serif};font-size:${TYPE.h2};line-height:${LEADING.h2}}` +
  `.aa-kit-legal h3{font-size:var(--aa-kit-legal-size)}` +
  `.aa-kit-legal__head{display:flex;flex-wrap:wrap;align-items:center;gap:${SPACE.xs} ${SPACE.md}}` +
  `.aa-kit-legal__status{border:1px solid ${K.accentBorder};border-radius:${RADIUS.pill}px;background:${K.accentTint};` +
  `color:${K.ink};font-size:${TYPE.caption};font-weight:600;padding:${SPACE["2xs"]} ${SPACE.md}}` +
  `.aa-kit-legal__meta{margin:${SPACE.xs} 0 0;color:${K.muted};font-size:${TYPE.small}}` +
  `.aa-kit-legal__notice,.aa-kit-legal__intro,.aa-kit-legal__brief,.aa-kit-legal__fold{margin-top:${SPACE.lg}}` +
  `.aa-kit-legal__brief{border:1px solid ${K.line};border-radius:${RADIUS.lg}px;background:${K.surfaceCard};padding:${SPACE.lg} ${SPACE.xl}}` +
  `.aa-kit-legal__brief ul{margin-bottom:0}` +
  `.aa-kit-legal__section{padding-top:${SPACE["2xl"]};scroll-margin-top:var(--aa-kit-legal-top)}` +
  `.aa-kit-legal__body{margin-top:${SPACE.sm}}` +
  `.aa-kit-legal p{margin:0 0 ${SPACE.md}}` +
  `.aa-kit-legal__main ul{list-style:disc;margin:${SPACE.sm} 0 ${SPACE.md};padding-left:${SPACE.xl}}` +
  `.aa-kit-legal__main ul ul{list-style:circle}` +
  `.aa-kit-legal__main li{margin:0 0 ${SPACE.sm}}` +
  `:is(.aa-kit-legal__intro,.aa-kit-legal__brief,.aa-kit-legal__body) a{color:${K.fgLink};text-decoration:underline;text-underline-offset:2px}` +
  `.aa-kit-legal__fold{border:1px solid ${K.line};border-radius:${RADIUS.md}px;padding:0 ${SPACE.lg}}` +
  `.aa-kit-legal__fold summary{cursor:pointer;color:${K.ink};font-weight:600;padding:${SPACE.md} 0}` +
  `.aa-kit-legal__contents ol{list-style:none;margin:0;padding:0 0 ${SPACE.sm}}` +
  `.aa-kit-legal__contents li{margin:0}` +
  `.aa-kit-legal__contents a{display:block;padding:${SPACE.xs} 0;color:${K.body};font-size:${TYPE.small};line-height:1.5;text-decoration:none}` +
  `.aa-kit-legal__contents a:hover{color:${K.ink};text-decoration:underline}` +
  `.aa-kit-legal__railtitle{color:${K.ink};font-size:${TYPE.small};font-weight:600;margin:0 0 ${SPACE.xs}}` +
  `.aa-kit-legal__facts{display:grid;gap:${SPACE.md};margin:0 0 ${SPACE.lg}}` +
  `.aa-kit-legal__fact{border:1px solid ${K.line};border-radius:${RADIUS.lg}px;background:${K.surfaceCard};padding:${SPACE.md} ${SPACE.lg}}` +
  `.aa-kit-legal__fact p{margin:${SPACE.xs} 0 ${SPACE.sm}}` +
  `.aa-kit-legal__fact dl{display:grid;gap:${SPACE.xs};margin:0;font-size:${TYPE.small}}` +
  `.aa-kit-legal__fact dl>div{display:flex;flex-wrap:wrap;gap:0 ${SPACE.md}}` +
  `.aa-kit-legal__fact dt{flex:0 0 130px;color:${K.muted}}` +
  `.aa-kit-legal__fact dd{flex:1 1 220px;margin:0;min-width:0}` +
  `@media screen and (min-width:${COLUMN_BREAKPOINTS.two}px){` +
  `.aa-kit-legal--contents{display:grid;grid-template-columns:${RAIL}px minmax(0,${TEXT_COLUMN}px);gap:${SPACE["3xl"]};justify-content:center}` +
  `.aa-kit-legal--contents.aa-kit-legal--wide{grid-template-columns:${RAIL}px minmax(0,1fr)}` +
  `.aa-kit-legal--contents .aa-kit-legal__main{margin:0}` +
  `.aa-kit-legal--contents .aa-kit-legal__rail{display:block;position:sticky;top:var(--aa-kit-legal-top);align-self:start;` +
  `max-height:calc(100vh - var(--aa-kit-legal-top) - ${SPACE.xl});overflow-y:auto}` +
  `.aa-kit-legal__fold{display:none}}` +
  `@media print{.aa-kit-legal{color-scheme:light}.aa-kit-legal,.aa-kit-legal *{color:CanvasText!important;background:transparent!important}` +
  `.aa-kit-legal__rail,.aa-kit-legal__fold{display:none!important}.aa-kit-legal__main{max-width:none}` +
  `.aa-kit-legal :is(h2,h3){break-after:avoid}.aa-kit-legal__fact{break-inside:avoid}}`;

export type LegalBrief = {
  /** The id of the section that says it. */
  section: string;
  /** A sentence of that section, word for word. */
  text: ReactNode;
  /** Names the link to the section; without it the whole sentence is the link. */
  label?: string;
};

export type LegalSectionProps = {
  /** The link target (`#ai`): the same in every language, never renamed. */
  id: string;
  /** The section heading. Without it the section has no heading and is not in the contents. */
  title?: string;
  children: ReactNode;
};

/** One section of a legal page. A direct child of LegalDocument, or its title is missing from the contents. */
export function LegalSection({ id, title, children }: LegalSectionProps) {
  return (
    <section id={id} aria-labelledby={title ? `${id}-title` : undefined} className="aa-kit-legal__section">
      {title && <h2 id={`${id}-title`}>{title}</h2>}
      <div className="aa-kit-legal__body">{children}</div>
    </section>
  );
}

type Entry = { id: string; title: string };

/** The titled sections among the children, in page order. */
export function legalContents(children: ReactNode): Entry[] {
  return Children.toArray(children)
    .filter((c): c is ReactElement<Partial<LegalSectionProps>> => isValidElement(c))
    .flatMap(({ props: { id, title } }) => (typeof id === "string" && typeof title === "string" && title ? [{ id, title }] : []));
}

function ContentsList({ entries, label }: { entries: Entry[]; label: string }) {
  return (
    <nav aria-label={label} className="aa-kit-legal__contents">
      <ol>{entries.map((e) => <li key={e.id}><a href={`#${e.id}`}>{e.title}</a></li>)}</ol>
    </nav>
  );
}

function ContentsRail({ entries, label }: { entries: Entry[]; label: string }) {
  return (
    <div className="aa-kit-legal__rail">
      <p className="aa-kit-legal__railtitle" aria-hidden="true">{label}</p>
      <ContentsList entries={entries} label={label} />
    </div>
  );
}

function FoldedContents({ entries, label }: { entries: Entry[]; label: string }) {
  return (
    <details className="aa-kit-legal__fold">
      <summary>{label}</summary>
      <ContentsList entries={entries} label={label} />
    </details>
  );
}

function InBrief({ items, title }: { items: readonly LegalBrief[]; title: string }) {
  return (
    <section aria-labelledby="legal-in-brief-title" className="aa-kit-legal__brief" data-testid="legal-in-brief">
      <h2 id="legal-in-brief-title">{title}</h2>
      <ul>
        {items.map((b, i) => (
          <li key={i}>
            {b.label ? <><a href={`#${b.section}`}>{b.label}</a>: {b.text}</> : <a href={`#${b.section}`}>{b.text}</a>}
          </li>
        ))}
      </ul>
    </section>
  );
}

export type LegalDocumentProps = {
  /** LegalSection elements, in order. */
  children: ReactNode;
  lang?: Lang;
  /** The page's h1. Leave it out when the page shows its own. */
  title?: string;
  /** A short state next to the title ("Draft"). */
  status?: string;
  /** The version and the date of this document, one line. */
  meta?: ReactNode;
  /** Above the text: the draft banner. */
  notice?: ReactNode;
  intro?: ReactNode;
  inBrief?: readonly LegalBrief[];
  /** After the last section: links to the other legal pages. */
  footer?: ReactNode;
  /** "reading": 16 px text for a public page; "compact" (default): the 14 px of the apps. */
  size?: "compact" | "reading";
  /** The text column takes the whole width (a page that is mostly a table). */
  wide?: boolean;
  /** The height a fixed app bar covers, as a CSS length: the rail and a jump to a section stop below it. */
  stickyTop?: string;
  testId?: string;
};

function layoutClass(size: LegalDocumentProps["size"], wide: boolean, contents: boolean): string {
  const extra = [size === "reading" && "reading", wide && "wide", contents && "contents"].filter(Boolean);
  return ["aa-kit-legal", ...extra.map((x) => `aa-kit-legal--${x}`)].join(" ");
}

function Head({ title, status, meta, notice, intro }: Pick<LegalDocumentProps, "title" | "status" | "meta" | "notice" | "intro">) {
  return (
    <>
      {title && (
        <div className="aa-kit-legal__head">
          <h1>{title}</h1>
          {status && <span className="aa-kit-legal__status">{status}</span>}
        </div>
      )}
      {meta && <p className="aa-kit-legal__meta">{meta}</p>}
      {notice && <div className="aa-kit-legal__notice">{notice}</div>}
      {intro && <div className="aa-kit-legal__intro">{intro}</div>}
    </>
  );
}

export function LegalDocument({
  children, lang = "en", title, status, meta, notice, intro, inBrief = [], footer, size = "compact", wide = false,
  stickyTop = SPACE.xl, testId = "legal-document",
}: LegalDocumentProps) {
  const t = translator(LEGAL_DOCUMENT_MESSAGES, lang);
  const entries = legalContents(children);
  const contents = entries.length > 1;
  return (
    <>
      <style href="aa-kit-legal" precedence="default">{LEGAL_CSS}</style>
      <div className={layoutClass(size, wide, contents)} data-testid={testId} style={{ "--aa-kit-legal-top": stickyTop } as CSSProperties}>
        {contents && <ContentsRail entries={entries} label={t("onThisPage")} />}
        <div className="aa-kit-legal__main">
          <Head title={title} status={status} meta={meta} notice={notice} intro={intro} />
          {inBrief.length > 0 && <InBrief items={inBrief} title={t("inBrief")} />}
          {contents && <FoldedContents entries={entries} label={t("onThisPage")} />}
          {children}
          {footer}
        </div>
      </div>
    </>
  );
}

/** One AI feature as the AI Use Register describes it to the public (generated data, never typed into a page). */
export type LegalAiFact = {
  key: string;
  title: string;
  purpose: string;
  providers: readonly string[];
  data: string;
  check: string;
};

/** The generated part of an "AI" section: one card per AI feature. The page's own sentences follow it. */
export function LegalAiFacts({ facts, lang = "en" }: { facts: readonly LegalAiFact[]; lang?: Lang }) {
  const t = translator(LEGAL_DOCUMENT_MESSAGES, lang);
  return (
    <div className="aa-kit-legal__facts" data-testid="legal-ai-facts">
      {facts.map((f) => (
        <div key={f.key} className="aa-kit-legal__fact">
          <h3>{f.title}</h3>
          <p>{f.purpose}</p>
          <dl>
            <div><dt>{t("providers")}</dt><dd>{f.providers.join("; ")}</dd></div>
            <div><dt>{t("data")}</dt><dd>{f.data}</dd></div>
            <div><dt>{t("check")}</dt><dd>{f.check}</dd></div>
          </dl>
        </div>
      ))}
    </div>
  );
}
