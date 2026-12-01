"""AA-1181 (f), S300 — the photo credit of a library photo, read from the file's own metadata.

``shared.place_photo.credit`` (CIS 198) is the attribution the image picker and the catalog show ("Photo: <credit>").
Before this module nothing wrote it: the photo sync (services/photos/sync.py) stored the files and their sizes but
never looked at who made them, so every library photo answered ``credit: null``. Drive itself has no credit field the
sync can read with the folders' API key; the attribution lives inside the image files, where cameras, stock agencies
and editing tools put it:

  - a credit line: IPTC 2:110 "Credit" / XMP ``photoshop:Credit`` (the agency's own "credit as" text);
  - the creator: EXIF ``Artist``, XMP ``dc:creator``, IPTC 2:80 "By-line", EXIF ``XPAuthor`` (Windows);
  - the rights notice: EXIF ``Copyright``, XMP ``dc:rights``, IPTC 2:116 "Copyright Notice".

:func:`extract_credit` reads them from the bytes of one file (the whole file or its first megabytes: every field lives
in the header segments) and returns one short credit, or None when the file names nobody. The rule:

  1. the base is the credit line as written, else the rights notice without its boilerplate ("Copyright (c) 2017
     f11photo/Shutterstock. No use without permission." -> "f11photo/Shutterstock");
  2. the creator goes in front of the base when the base does not already name them ("f11photo / Shutterstock" for
     an agency credit line "Shutterstock" and the creator "f11photo");
  3. no base: the creator alone. A leading label ("Credit:", "Photo by") is dropped.

EXIF text tags are read by Pillow as Latin-1; a UTF-8 value ("© Jane Doe") arrives as "Â© Jane Doe" and is repaired
(:func:`fix_mojibake`) before it is cleaned.
Values that name nobody are dropped (blank, only punctuation or digits, "Copyright", "unknown", a camera maker...).
Contact details are removed from every field first: e-mail addresses, URLs and web domains, phone numbers (the
credit is stored and shown; a photographer's contact is not attribution). The XMP packet is read only when it ends
within :data:`XMP_MAX` bytes of its start tag.
The answer is at most :data:`MAX_LEN` characters. Never raises: an unreadable file is "no credit".

Callers: the photo sync, on every file it downloads (``credit`` is written with the renditions), and the one-off
backfill of the photos stored before (scripts/aa1181/photo_credit_backfill.py, from the stored originals).
"""
from __future__ import annotations

import html
import io
import re
from typing import Iterable, Optional

MAX_LEN = 120  # technical-constant: display cap of a one-line caption, not a policy (the column has no limit)
HEADER_BYTES = 1 << 20  # what the backfill reads of each original: the metadata segments sit before the pixels
XMP_MAX = 64 * 1024    # the XMP packet read: a credit packet is a few KiB; a larger one is ignored, never decoded

# Contact details are never part of a credit (shown to staff and stored): e-mail addresses, URLs / web domains and
# phone numbers are removed from every field before it is used (a name next to them is kept).
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_URL = re.compile(r"(?i)\b(?:https?://|www\.)\S+|\b[\w-]+(?:\.[\w-]+)*\.(?:com|net|org|info|biz|io|co|me|photo|"
                  r"photos|photography|studio|gallery|art|vn|uk|de|fr|jp|kr|cn|tw|au|ca|in|ru|th|ph|lk|bt|mn)"
                  r"(?:/\S*)?\b")
_PHONE = re.compile(r"(?<![\w])\+?\(?\d[\d\s().-]{5,}\d(?![\w])")
_EMPTY_BRACKETS = re.compile(r"[(\[<{]\s*[)\]>}]")
# The label a removed contact leaves behind ("tel", "e-mail:", "web").
_CONTACT_LABEL = re.compile(r"(?i)\b(?:tel|phone|mobile|mob|cell|fax|e-?mail|mail|web|website|site|contact)\b\.?\s*:?"
                            r"(?=\s*(?:[,;/|]|$))")

# Words that name nobody: an author / copyright value equal to one of these (after cleaning) is not a credit.
_NOBODY = frozenset({
    "copyright", "all rights reserved", "unknown", "none", "n/a", "na", "null", "owner", "author", "artist",
    "photographer", "user", "admin", "administrator", "default", "camera", "picasa", "google", "adobe", "photoshop",
    "apple", "canon", "nikon", "sony", "fujifilm", "olympus", "panasonic", "samsung", "huawei", "xiaomi", "gopro",
    "dji", "public domain",
})
# Boilerplate of a rights notice, removed before the notice is used as a credit.
_RIGHTS_NOISE = re.compile(
    r"(?i)\bcopyright\b|©|\(c\)|\ball rights reserved\b|\bsome rights reserved\b|\bphoto(?:graph)?(?:\s+by)?\s*:"
    r"|\bimage(?:\s+by)?\s*:|\b(?:19|20)\d{2}(?:\s*[-–]\s*(?:19|20)?\d{2})?\b")
# A sentence of the notice that is a usage rule, not a name: cut from there.
_RIGHTS_TAIL = re.compile(r"(?i)[.;]\s*(?:no use|do not|unauthori[sz]ed|licen[cs]ed|used with|use only|for use)\b.*$")
_SPACE = re.compile(r"\s+")
# A label in front of the name ("Credit: ...", "Photo by ...", "Photographer: ...").
_LABEL = re.compile(r"(?i)^(?:photo\s+credit|credit|photo(?:graph)?(?:\s+by)?|photographer|image(?:\s+by)?|by)"
                    r"\s*(?::|\bby\b)?\s+")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
# UTF-8 text decoded as Latin-1 (Pillow reads EXIF ASCII tags such as Artist and Copyright as Latin-1): a lead byte
# (U+00C2..U+00F4, "Â", "Ã", "Å", "â") followed by a continuation byte (U+0080..U+00BF), "©" read as "Â©".
_UTF8_AS_LATIN1 = re.compile(r"[\u00c2-\u00f4][\u0080-\u00bf]")
_EDGE = " \t-–—_,;:./|·•*\"'©"  # "©" too: an EXIF Artist "© Jane Doe" names Jane Doe

# XMP (an XML packet inside the file, in JPEG, PNG, WebP and TIFF alike): element and attribute forms.
_XMP_LI = r"<{tag}\b[^>]*>\s*(?:<rdf:(?:Seq|Bag|Alt)\b[^>]*>\s*)?<rdf:li\b[^>]*>(.*?)</rdf:li>"
_XMP_TEXT = r"<{tag}\b[^>]*>([^<]*)</{tag}>"
_XMP_ATTR = r"\b{tag}=\"([^\"]*)\""

# EXIF tags of IFD0.
_EXIF_ARTIST, _EXIF_COPYRIGHT, _EXIF_XP_AUTHOR = 0x013B, 0x8298, 0x9C9D
# IPTC IIM records (record 2): (2, 80) By-line, (2, 110) Credit, (2, 116) Copyright Notice.
_IPTC_BYLINE, _IPTC_CREDIT, _IPTC_COPYRIGHT = (2, 80), (2, 110), (2, 116)


def fix_mojibake(value: str) -> str:
    """``value`` with UTF-8 read back as Latin-1 repaired ("Â© Jane Doe" -> "© Jane Doe"), else unchanged.

    Repaired only when every character is below U+0100, a UTF-8 lead-byte artefact is present and the Latin-1 bytes
    decode as strict UTF-8: ASCII text and genuine Latin-1 text ("Müller", whose bytes are not valid UTF-8) stay as
    they are."""
    if not value or not _UTF8_AS_LATIN1.search(value) or any(ord(ch) > 0xFF for ch in value):
        return value
    try:
        return value.encode("latin-1").decode("utf-8")
    except UnicodeError:
        return value


def _text(value) -> str:
    """One metadata value as plain text: bytes decoded (UTF-8, else Latin-1), UTF-8 read as Latin-1 repaired
    (:func:`fix_mojibake`), lists joined, controls removed."""
    if value is None:
        return ""
    if isinstance(value, (list, tuple)):
        return " ".join(t for t in (_text(v) for v in value) if t)
    if isinstance(value, bytes):
        try:
            value = value.decode("utf-8")
        except UnicodeDecodeError:
            value = value.decode("latin-1")
    value = fix_mojibake(str(value))
    # EXIF Copyright holds "photographer\0editor"; keep both parts as words.
    return _SPACE.sub(" ", _CONTROL.sub(" ", str(value))).strip()


def scrub_contacts(value: str) -> str:
    """``value`` without e-mail addresses, URLs / web domains and phone numbers (7 or more digits)."""
    v = _URL.sub(" ", _EMAIL.sub(" ", html.unescape(value or "")))
    v = _PHONE.sub(lambda m: " " if sum(ch.isdigit() for ch in m.group(0)) >= 7 else m.group(0), v)
    v = _EMPTY_BRACKETS.sub(" ", v)
    v = _CONTACT_LABEL.sub(" ", _SPACE.sub(" ", v).strip())
    return re.sub(r"\s+([,;/|])", r"\1", re.sub(r"([,;/|])(?:\s*[,;/|])+", r"\1", _SPACE.sub(" ", v))).strip()


def _clean(value: str) -> str:
    """A name as a credit: contacts removed (:func:`scrub_contacts`), whitespace folded, a leading "Credit:" /
    "Photo by" label and edge punctuation trimmed, nobody-values dropped ("")."""
    v = _SPACE.sub(" ", scrub_contacts(value)).strip(_EDGE)
    v = _LABEL.sub("", v).strip(_EDGE)
    if not v or not re.search(r"[^\W\d_]", v) or v.lower() in _NOBODY:
        return ""
    return v


def clean_rights(value: str) -> str:
    """A rights notice without its boilerplate: the usage sentence, "Copyright", "(c)", "©", years and "all rights
    reserved" removed. "" when nothing that names someone is left."""
    v = _RIGHTS_TAIL.sub("", _SPACE.sub(" ", scrub_contacts(value)).strip())
    v = _RIGHTS_NOISE.sub(" ", v)
    v = re.sub(r"\s*/\s*", "/", _SPACE.sub(" ", v)).strip(_EDGE)
    v = re.sub(r"^(?:by)\s+", "", v, flags=re.I)
    return _clean(v)


def compose(credit_line: str = "", creator: str = "", rights: str = "") -> Optional[str]:
    """The credit from the three kinds of field (already plain text). None when they name nobody."""
    line, who = _clean(credit_line), _clean(creator)
    base = line or clean_rights(rights)
    if base and who and who.lower() not in base.lower():
        out = f"{who} / {base}"
    else:
        out = base or who
    if not out:
        return None
    if len(out) > MAX_LEN:
        out = out[:MAX_LEN].rsplit(" ", 1)[0].rstrip(_EDGE) or out[:MAX_LEN]
    return out


def _first(values: Iterable[str], keeps=None) -> str:
    """The first value that still names someone once cleaned by ``keeps`` (default :func:`_clean`; a rights notice
    is judged by :func:`clean_rights`, so a boilerplate-only notice never hides a later one)."""
    keeps = keeps or _clean
    return next((v for v in values if keeps(v)), "")


def _xmp(data: bytes) -> dict[str, str]:
    """The credit fields of the XMP packet of ``data`` (regex on the packet: no XML parser on untrusted bytes)."""
    start = data.find(b"<x:xmpmeta")
    if start < 0:
        start = data.find(b"<rdf:RDF")
    if start < 0:
        return {}
    end = data.find(b"</x:xmpmeta>", start, start + XMP_MAX)
    if end < 0:
        # no end within XMP_MAX: a packet larger than any credit packet (or cut): ignored, never decoded whole
        return {}
    packet = data[start:end].decode("utf-8", "replace")

    def find(tag: str, li: bool) -> str:
        for pattern in ((_XMP_LI,) if li else ()) + (_XMP_TEXT, _XMP_ATTR):
            m = re.search(pattern.format(tag=re.escape(tag)), packet, re.S)
            if m and m.group(1).strip():
                return _text(re.sub(r"<[^>]+>", " ", m.group(1)))
        return ""

    return {"credit": find("photoshop:Credit", False), "creator": find("dc:creator", True),
            "rights": find("dc:rights", True)}


def _image_fields(data: bytes) -> dict[str, str]:
    """EXIF and IPTC credit fields through Pillow (header only: the pixels are never decoded)."""
    out = {"credit": "", "creator": "", "rights": "", "xp_author": ""}
    try:
        from PIL import Image, IptcImagePlugin

        with Image.open(io.BytesIO(data)) as im:
            exif = im.getexif()
            out["creator"] = _text(exif.get(_EXIF_ARTIST))
            out["rights"] = _text(exif.get(_EXIF_COPYRIGHT))
            xp = exif.get(_EXIF_XP_AUTHOR)
            if isinstance(xp, (bytes, bytearray)):
                out["xp_author"] = _text(bytes(xp).decode("utf-16-le", "replace").rstrip("\x00"))
            elif xp:
                out["xp_author"] = _text(xp)
            iptc = IptcImagePlugin.getiptcinfo(im) or {}
            out["iptc_credit"] = _text(iptc.get(_IPTC_CREDIT))
            out["iptc_byline"] = _text(iptc.get(_IPTC_BYLINE))
            out["iptc_rights"] = _text(iptc.get(_IPTC_COPYRIGHT))
    except Exception:  # noqa: BLE001 — not an image Pillow reads (HEIC), a cut header: the XMP read still runs
        pass
    return out


def extract_credit(data: bytes) -> Optional[str]:
    """The credit named by the metadata of one image file (whole, or its first :data:`HEADER_BYTES`), or None."""
    if not data:
        return None
    try:
        img, xmp = _image_fields(data), _xmp(data)
        return compose(
            credit_line=_first([img.get("iptc_credit", ""), xmp.get("credit", "")]),
            creator=_first([img["creator"], xmp.get("creator", ""), img.get("iptc_byline", ""), img["xp_author"]]),
            rights=_first([img["rights"], xmp.get("rights", ""), img.get("iptc_rights", "")], keeps=clean_rights),
        )
    except Exception:  # noqa: BLE001 — a credit is never worth failing a sync for
        return None


__all__ = ["HEADER_BYTES", "MAX_LEN", "XMP_MAX", "clean_rights", "compose", "extract_credit", "fix_mojibake",
           "scrub_contacts"]
