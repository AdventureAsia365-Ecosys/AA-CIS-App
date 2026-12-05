"use client";
// app/admin/review/HighlightTextarea.tsx
// AA-1376 (S305 UX rework) — ONE editor for a day's text with its finding spans highlighted inside it: the kit Textarea
// on top (transparent background, the text and caret are its own) over a mirror layer that draws the marks under the
// same characters. The mirror copies the textarea's box (font, size, line height, padding, border width, wrapping),
// and the textarea grows with its text, so neither scrolls and the two stay aligned. Spans are code points of the
// current text (lib/reviewWorkspace.relocateSpans keeps them on the words while the person types). `singleLine` is
// the day title (Enter does nothing, a pasted line break becomes a space).

import { useLayoutEffect, useRef } from "react";
import { K, RADIUS, SPACE, TYPE, Textarea, sans } from "../../_kit";
import type { Severity, Span } from "@/lib/reviewDays";

export type Mark = Span & { key: string; severity: Severity; active: boolean; title: string };

export const SEV_MARK: Record<Severity, { bg: string; line: string }> = {
  block: { bg: K.dangerSoft, line: K.danger },
  confirm: { bg: K.amberSoft, line: K.amber },
  warning: { bg: K.infoSoft, line: K.info },
};

type Piece = { text: string; mark: Mark | null; fact: boolean };

/** `text` cut at the marks and fact spans (code points); overlapping marks keep the first (earliest, then longest). */
export function markPieces(text: string, marks: Mark[], facts: Span[]): Piece[] {
  const chars = Array.from(text);
  const n = chars.length;
  const clip = (s: number, e: number) => [Math.max(0, s), Math.min(n, e)] as const;
  const shown: Mark[] = [];
  let at = 0;
  for (const m of [...marks].sort((a, b) => a.start - b.start || b.end - a.end)) {
    const [s, e] = clip(m.start, m.end);
    if (e <= s || s < at) continue;
    shown.push({ ...m, start: s, end: e });
    at = e;
  }
  const factSpans = facts.map((f) => clip(f.start, f.end)).filter(([s, e]) => e > s);
  const cuts = [...new Set([0, n, ...shown.flatMap((m) => [m.start, m.end]), ...factSpans.flat()])].sort((a, b) => a - b);
  const out: Piece[] = [];
  for (let i = 0; i + 1 < cuts.length; i++) {
    const [s, e] = [cuts[i], cuts[i + 1]];
    const mark = shown.find((m) => m.start <= s && e <= m.end) ?? null;
    const fact = factSpans.some(([fs, fe]) => fs <= s && e <= fe);
    const last = out[out.length - 1];
    const piece = chars.slice(s, e).join("");
    if (last && last.mark === mark && last.fact === fact) last.text += piece;
    else out.push({ text: piece, mark, fact });
  }
  return out;
}

const BOX = {
  boxSizing: "border-box" as const,
  width: "100%",
  margin: 0,
  fontFamily: sans,
  fontSize: TYPE.body,
  lineHeight: 1.7,
  padding: `${SPACE.sm} ${SPACE.md}`,
  borderRadius: RADIUS.md,
  whiteSpace: "pre-wrap" as const,
  overflowWrap: "break-word" as const,
  wordBreak: "normal" as const,
  letterSpacing: "normal",
  tabSize: 4,
};

export function HighlightTextarea({
  id, value, onChange, marks, facts = [], readOnly = false, singleLine = false, invalid = false, describedBy,
  textareaRef, minRows = 3,
}: {
  id: string;
  value: string;
  onChange: (v: string) => void;
  marks: Mark[];
  facts?: Span[];
  readOnly?: boolean;
  singleLine?: boolean;
  invalid?: boolean;
  describedBy?: string;
  textareaRef?: (el: HTMLTextAreaElement | null) => void;
  minRows?: number;
}) {
  const ref = useRef<HTMLTextAreaElement | null>(null);
  const wrap = useRef<HTMLDivElement | null>(null);

  // Grow with the text (no inner scroll, so the mirror never has to follow one); again when the column width changes.
  useLayoutEffect(() => {
    const el = ref.current;
    const box = wrap.current;
    if (!el || !box) return;
    const fit = () => {
      el.style.height = "auto";
      el.style.height = `${el.scrollHeight + 2}px`;
    };
    fit();
    if (typeof ResizeObserver === "undefined") return;
    let width = box.clientWidth;
    const ro = new ResizeObserver(() => {
      if (box.clientWidth === width) return;
      width = box.clientWidth;
      fit();
    });
    ro.observe(box);
    return () => ro.disconnect();
  }, [value]);

  const pieces = markPieces(value, marks, facts);
  return (
    <div ref={wrap} style={{ position: "relative", minWidth: 0, borderRadius: RADIUS.md, background: readOnly ? K.panel : K.card }}>
      <div
        aria-hidden
        data-mirror=""
        style={{ ...BOX, position: "absolute", inset: 0, border: "1px solid transparent", color: "transparent", overflow: "hidden",
          pointerEvents: "none" }}
      >
        {pieces.map((p, i) => {
          if (p.mark) {
            const sev = SEV_MARK[p.mark.severity];
            return (
              <mark key={i} data-mark={p.mark.key} style={{
                color: "transparent", background: sev.bg, borderRadius: 3,
                boxShadow: p.mark.active ? `0 0 0 2px ${sev.line}` : `inset 0 -2px 0 ${sev.line}`,
              }}>{p.text}</mark>
            );
          }
          return p.fact
            ? <span key={i} style={{ background: K.neutralBg, borderRadius: 3 }}>{p.text}</span>
            : <span key={i}>{p.text}</span>;
        })}
        {/* a final line break needs a character after it to take its line height */}
        {"​"}
      </div>
      <Textarea
        id={id}
        ref={(el) => {
          ref.current = el;
          textareaRef?.(el);
        }}
        value={value}
        readOnly={readOnly}
        invalid={invalid}
        aria-describedby={describedBy}
        rows={singleLine ? 1 : minRows}
        spellCheck
        onChange={(e) => onChange(singleLine ? e.target.value.replace(/\r?\n/g, " ") : e.target.value)}
        onKeyDown={singleLine ? (e) => { if (e.key === "Enter") e.preventDefault(); } : undefined}
        style={{
          ...BOX, position: "relative", display: "block", height: "auto", resize: "none", overflow: "hidden",
          background: "transparent", color: readOnly ? K.body : K.ink,
        }}
      />
    </div>
  );
}
