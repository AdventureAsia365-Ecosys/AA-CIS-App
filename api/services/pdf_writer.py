"""A small, deterministic PDF writer for the admin's server-side documents (AA-1197 slice 3: the monthly AWS bill of an
account and the monthly cost statement): A4 pages of wrapped text, headings, key / value rows, simple tables and rules.

Ported from the AA-Partner CRM's writer (AA-Partner ``api/app/documents/pdf.py``, AA-1070 item crm-21): the same page
model, layout helpers, page footer ("n / m") and object writer. Same rule: no headless browser and no third-party
library (the image installs no new system package, the Trivy rule of the Dockerfile; a browser is a large, CVE-heavy
dependency). Two changes for CIS:

* **The standard PDF fonts instead of an embedded TrueType font.** Helvetica and Helvetica-Bold (two of the 14 fonts
  every PDF reader has, WinAnsiEncoding) need no font file in this public repo, keep a bill a few kilobytes, and their
  advance widths below serve the wrapping and the right alignment. The text these documents print is English, USD and
  AWS service names, so the printable ASCII set is enough: :func:`clean` folds accents (Vietnamese included, đ -> d)
  and typographic punctuation to ASCII and prints any other character as "?".
* **Byte-for-byte deterministic.** Nothing in the file depends on the clock or the library versions: the creation date
  is a required argument (the caller passes a stored time), the streams are not compressed (a zlib update may change
  compressed bytes), and the object order is fixed. The same document gives the same bytes and the same SHA-256 every
  time, which the seal of a closed month's bill relies on (api/services/bill_pdf.py, CIS 503).
* **7-bit ASCII bytes only** (S299 live check): no binary marker comment after the header and no byte above 0x7E,
  because the REST API Gateway in front of the API is not binary safe (it carries a body as text; the docs reader
  images go through base64 for that reason, frontend/lib/docsAsset.ts). An ASCII PDF passes through unchanged, so
  the bytes a browser saves are the bytes the server sealed.

Usage::

    doc = Document(title="Monthly AWS bill", author="Adventure Asia", footer="Adventure Asia - AWS bill")
    doc.heading("Monthly AWS bill")
    doc.pairs([("Account", "Main infrastructure"), ("Month", "October 2026")])
    doc.table(["Service", "USD"], [["Amazon Zz", "1.00"]], widths=[0.8, 0.2], right=(1,))
    pdf_bytes = doc.render(created=stored_time)

Coordinates are PDF points (1/72 inch).
"""
from __future__ import annotations

import datetime as dt
import unicodedata
from dataclasses import dataclass, field

PAGE_W, PAGE_H = 595.28, 841.89  # A4
MARGIN = 48.0
Rgb = tuple[float, float, float]
TEXT_COLOR = (0.11, 0.14, 0.17)
MUTED = (0.38, 0.42, 0.47)
RULE = (0.82, 0.84, 0.87)
FIRST, LAST = 32, 126  # printable ASCII: the characters the standard fonts print here
# Advance widths of Helvetica / Helvetica-Bold for codes 32..126 (Adobe font metrics, 1/1000 em).
_REGULAR = (
    278, 278, 355, 556, 556, 889, 667, 191, 333, 333, 389, 584, 278, 333, 278, 278, 556, 556, 556, 556, 556, 556, 556,
    556, 556, 556, 278, 278, 584, 584, 584, 556, 1015, 667, 667, 722, 722, 667, 611, 778, 722, 278, 500, 667, 556, 833,
    722, 778, 667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611, 278, 278, 278, 469, 556, 333, 556, 556, 500, 556,
    556, 278, 556, 556, 222, 222, 500, 222, 833, 556, 556, 556, 556, 333, 500, 278, 556, 500, 722, 500, 500, 500, 334,
    260, 334, 584,
)
_BOLD = (
    278, 333, 474, 556, 556, 889, 722, 238, 333, 333, 389, 584, 278, 333, 278, 278, 556, 556, 556, 556, 556, 556, 556,
    556, 556, 556, 333, 333, 584, 584, 584, 611, 975, 722, 722, 722, 722, 667, 611, 778, 722, 278, 556, 722, 611, 833,
    722, 778, 667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611, 333, 278, 333, 584, 556, 333, 556, 611, 556, 611,
    556, 333, 611, 611, 278, 278, 556, 278, 889, 611, 611, 611, 611, 389, 556, 333, 611, 556, 778, 556, 556, 500, 389,
    280, 389, 584,
)
_FOLD = {"đ": "d", "Đ": "D", "ø": "o", "Ø": "O", "ß": "ss", "æ": "ae", "Æ": "AE", "œ": "oe", "Œ": "OE", "ł": "l",
         "Ł": "L", "‘": "'", "’": "'", "‚": "'", "“": '"', "”": '"', "„": '"', "–": "-", "—": "-", "‐": "-",
         "−": "-", "…": "...", "·": "-", "•": "-", "›": ">", "‹": "<", "→": "->", "×": "x", " ": " "}


def clean(text: str) -> str:
    """Printable ASCII only: tabs to spaces, accents folded (NFKD, combining marks dropped), typographic punctuation and
    a few letters mapped (``_FOLD``), every other character "?"; newlines kept, other control characters dropped."""
    out = []
    for ch in str(text).replace("\t", "    "):
        ch = _FOLD.get(ch, ch)
        if len(ch) > 1:
            out.append(ch)
            continue
        if ch == "\n" or FIRST <= ord(ch) <= LAST:
            out.append(ch)
            continue
        if unicodedata.category(ch)[0] == "C":
            continue
        base = "".join(c for c in unicodedata.normalize("NFKD", ch) if not unicodedata.combining(c))
        out.append(base if base and all(FIRST <= ord(c) <= LAST for c in base) else "?")
    return "".join(out)


def text_width(text: str, size: float, *, bold: bool = False) -> float:
    """The width of already-clean text in points."""
    table = _BOLD if bold else _REGULAR
    return sum(table[ord(c) - FIRST] for c in text) * size / 1000


def wrap(text: str, size: float, width: float, *, bold: bool = False) -> list[str]:
    """Lines of at most ``width`` points: words kept whole when they fit, a longer word cut by characters."""
    lines: list[str] = []
    for paragraph in clean(text).split("\n"):
        line = ""
        for word in paragraph.split(" "):
            candidate = f"{line} {word}" if line else word
            if text_width(candidate, size, bold=bold) <= width:
                line = candidate
                continue
            if line:
                lines.append(line)
            line = ""
            while text_width(word, size, bold=bold) > width and len(word) > 1:
                cut = len(word)
                while cut > 1 and text_width(word[:cut], size, bold=bold) > width:
                    cut -= 1
                lines.append(word[:cut])
                word = word[cut:]
            line = word
        lines.append(line)
    return lines


def _num(value: float) -> str:
    text = f"{value:.2f}".rstrip("0").rstrip(".")
    return text if text not in ("", "-0") else "0"


def _color(rgb: Rgb) -> str:
    return " ".join(_num(c) for c in rgb)


def _literal(value: str) -> str:
    """A PDF literal string of clean ASCII text."""
    return "(" + value.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)") + ")"


@dataclass
class Document:
    title: str
    author: str | None = None
    footer: str | None = None
    pages: list[list[str]] = field(default_factory=list)
    y: float = 0.0

    def __post_init__(self) -> None:
        self.new_page()

    @property
    def width(self) -> float:
        return PAGE_W - 2 * MARGIN

    def new_page(self) -> None:
        self.pages.append([])
        self.y = PAGE_H - MARGIN

    def _room(self, height: float) -> None:
        if self.y - height < MARGIN + 24:
            self.new_page()

    def _show(self, text: str, x: float, y: float, size: float, *, bold: bool = False, color: Rgb = TEXT_COLOR) -> None:
        font = "F2" if bold else "F1"
        self.pages[-1].append(f"BT {_color(color)} rg /{font} {_num(size)} Tf {_num(x)} {_num(y)} Td "
                              f"{_literal(clean(text))} Tj ET")

    def text(self, value: str, *, size: float = 10.5, bold: bool = False, color: Rgb = TEXT_COLOR,
             indent: float = 0.0, gap: float = 4.0) -> None:
        """A wrapped paragraph (newlines kept)."""
        lead = size * 1.35
        for line in wrap(value, size, self.width - indent, bold=bold):
            self._room(lead)
            self.y -= lead
            self._show(line, MARGIN + indent, self.y + (lead - size) / 2, size, bold=bold, color=color)
        self.y -= gap

    def heading(self, value: str, *, size: float = 16.0) -> None:
        self._room(size * 2.2)
        self.y -= 4
        self.text(value, size=size, bold=True, gap=6)

    def small(self, value: str) -> None:
        self.text(value, size=8.5, color=MUTED, gap=2)

    def rule(self, *, gap: float = 8.0) -> None:
        self._room(gap * 2)
        self.y -= gap
        self.pages[-1].append(
            f"{_color(RULE)} RG 0.8 w {_num(MARGIN)} {_num(self.y)} m {_num(PAGE_W - MARGIN)} {_num(self.y)} l S")
        self.y -= gap

    def space(self, height: float = 8.0) -> None:
        self.y -= height

    def pairs(self, rows: list[tuple[str, str | None]], *, size: float = 10.0, label_share: float = 0.32) -> None:
        """Label / value rows; a row without a value is left out."""
        label_w = self.width * label_share
        for label, value in rows:
            if value in (None, ""):
                continue
            lines = wrap(str(value), size, self.width - label_w - 8)
            lead = size * 1.4
            self._room(lead * len(lines))
            for i, line in enumerate(lines):
                self.y -= lead
                base = self.y + (lead - size) / 2
                if i == 0:
                    self._show(label, MARGIN, base, size, color=MUTED)
                self._show(line, MARGIN + label_w, base, size)
        self.y -= 4

    def table(self, headers: list[str], rows: list[list[str]], *, widths: list[float] | None = None,
              size: float = 9.5, right: tuple[int, ...] = (), strong: tuple[int, ...] = (),
              show_header: bool = True) -> None:
        """A table: ``widths`` are shares of the text width (equal by default); ``right`` = right-aligned columns;
        ``strong`` = the indexes of rows printed bold (totals). The header row repeats on each new page
        (``show_header=False``: no header row)."""
        shares = widths or [1 / len(headers)] * len(headers)
        cols = [self.width * s for s in shares]
        lead = size * 1.35

        def row(cells: list[str], *, bold: bool, color: Rgb, header: bool = False) -> None:
            wrapped = [wrap(c or "", size, w - 8, bold=bold) for c, w in zip(cells, cols, strict=True)]
            height = lead * max(len(w) for w in wrapped) + 6
            if self.y - height < MARGIN + 24:
                self.new_page()
                if not header and show_header:
                    row(headers, bold=True, color=MUTED, header=True)
            top = self.y
            x = MARGIN
            for i, (lines, w) in enumerate(zip(wrapped, cols, strict=True)):
                for j, line in enumerate(lines):
                    base = top - lead * (j + 1) + (lead - size) / 2
                    lx = x + w - 4 - text_width(line, size, bold=bold) if i in right else x + 2
                    self._show(line, lx, base, size, bold=bold, color=color)
                x += w
            self.y = top - height
            self.pages[-1].append(f"{_color(RULE)} RG 0.5 w {_num(MARGIN)} {_num(self.y + 2)} m "
                                  f"{_num(PAGE_W - MARGIN)} {_num(self.y + 2)} l S")

        if show_header:
            row(headers, bold=True, color=MUTED, header=True)
        for n, cells in enumerate(rows):
            row(cells, bold=n in strong, color=TEXT_COLOR)
        self.y -= 6

    # ── output ───────────────────────────────────────────────────────────────────────────────────────────────────
    def _footers(self) -> None:
        total = len(self.pages)
        for n, page in enumerate(self.pages, start=1):
            label = f"{n} / {total}"
            page.append(f"BT {_color(MUTED)} rg /F1 8 Tf {_num(PAGE_W - MARGIN - text_width(label, 8))} "
                        f"{_num(MARGIN - 18)} Td {_literal(label)} Tj ET")
            if self.footer:
                text = wrap(self.footer, 8, self.width * 0.8)[0]
                page.append(f"BT {_color(MUTED)} rg /F1 8 Tf {_num(MARGIN)} {_num(MARGIN - 18)} Td "
                            f"{_literal(text)} Tj ET")

    def render(self, *, created: dt.datetime) -> bytes:
        """The PDF file. ``created`` (a stored time, never the clock for a sealed document) is its creation date."""
        self._footers()
        objects: list[bytes] = []

        def add(body: str) -> int:
            objects.append(body.encode("ascii"))
            return len(objects)

        def stream(data: str) -> str:
            return f"<< /Length {len(data.encode('ascii'))} >>\nstream\n{data}\nendstream"

        regular = add("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
        bold = add("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>")
        pages_id = len(objects) + 1 + 2 * len(self.pages)  # after every page and its content
        kids = []
        for ops in self.pages:
            content = add(stream("\n".join(ops)))
            kids.append(add(f"<< /Type /Page /Parent {pages_id} 0 R /MediaBox [0 0 {_num(PAGE_W)} {_num(PAGE_H)}] "
                            f"/Resources << /Font << /F1 {regular} 0 R /F2 {bold} 0 R >> >> "
                            f"/Contents {content} 0 R >>"))
        add(f"<< /Type /Pages /Count {len(kids)} /Kids [{' '.join(f'{k} 0 R' for k in kids)}] >>")
        catalog = add(f"<< /Type /Catalog /Pages {pages_id} 0 R >>")
        when = created.astimezone(dt.timezone.utc).strftime("D:%Y%m%d%H%M%SZ")
        info_parts = [f"/Title {_literal(clean(self.title))}", "/Producer (AA CIS admin)", f"/CreationDate ({when})"]
        if self.author:
            info_parts.append(f"/Author {_literal(clean(self.author))}")
        info = add(f"<< {' '.join(info_parts)} >>")
        out = bytearray(b"%PDF-1.4\n")   # no binary marker comment: the file stays 7-bit ASCII (module docstring)
        offsets = []
        for i, body in enumerate(objects, start=1):
            offsets.append(len(out))
            out += f"{i} 0 obj\n".encode("ascii") + body + b"\nendobj\n"
        xref = len(out)
        out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode("ascii")
        out += b"".join(f"{o:010d} 00000 n \n".encode("ascii") for o in offsets)
        out += (f"trailer\n<< /Size {len(objects) + 1} /Root {catalog} 0 R /Info {info} 0 R >>\n"
                f"startxref\n{xref}\n%%EOF\n").encode("ascii")
        return bytes(out)
