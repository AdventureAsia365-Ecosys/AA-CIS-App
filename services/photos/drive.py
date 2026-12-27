"""AA-708 — read-only Google Drive client for the CON photo folders (Drive API v3 over httpx).

Credentials come from Secrets Manager (`SECRET_GDRIVE_ID`, default `aa-cis/dev/gdrive-photo-reader`)
or the env var `GDRIVE_API_KEY` for local runs. The secret holds either:
  - `{"api_key": "..."}` — enough because the CON photo folders are shared "anyone with the link"
    (checked 01/10/2026), or
  - a service-account key JSON (`client_email`, `private_key`) — for folders shared only with it.

AA-1413 (CIS 541): :func:`walk_tree` reads the whole tree below a source (paged listings, a few folders listed at
once), down to the setting ``cis.photos.sync_walk_max_depth`` (a deeper folder is counted as ``depth_limit`` and the
walk is not complete). Shortcuts are followed to their target, each folder read once (a loop is counted as
``shortcut_loop``). A folder that is itself another registered source (``other_sources``) is not entered: its files
belong to that source (counted as ``other_source``, listed in ``nested_sources``; the walk stays complete), so a file is
never synced by two sources. A photo reached through any shortcut (a file shortcut, or anywhere below a folder
shortcut) is marked ``via_shortcut``: the sync never takes such a file from the source that holds it. Nothing is
skipped silently: every item that is not a photo is counted by reason (:func:`skip_reason`: video, doc, sheet,
desktop_ini, other). :func:`parse_drive_link` reads the id out of a pasted
Drive link; :meth:`DriveClient.get_file` reads one item's metadata (the Preview's "can the reader key see it").
"""
from __future__ import annotations

import asyncio
import io
import json
import os
import re
import time
from collections import Counter
from dataclasses import dataclass, field
from typing import BinaryIO, Optional

import httpx

API = "https://www.googleapis.com/drive/v3"
TOKEN_URL = "https://oauth2.googleapis.com/token"
SCOPE = "https://www.googleapis.com/auth/drive.readonly"
FOLDER_MIME = "application/vnd.google-apps.folder"
SHORTCUT_MIME = "application/vnd.google-apps.shortcut"
_FILE_FIELDS = "id,name,mimeType,modifiedTime,size,md5Checksum,thumbnailLink,shortcutDetails(targetId,targetMimeType)"
_FIELDS = f"nextPageToken,files({_FILE_FIELDS})"
THUMB_SIZE = 0   # "=s0" = the original file, byte for byte (checked: 8256x5504, 14.26 MB both ways)
# S207 first full sync: after ~100 downloads in a row Drive answered 403 for every file. Pace the
# downloads and back off on rate-limit answers.
MIN_DOWNLOAD_INTERVAL = 0.5
RETRY_DELAYS = (2, 5, 15, 30)
_RETRY_REASONS = {"rateLimitExceeded", "userRateLimitExceeded", "backendError", "downloadQuotaExceeded"}


class DriveError(Exception):
    """A Drive API failure WITHOUT the request URL (the API key must never reach logs or the DB)."""

    def __init__(self, status: int, reason: str, message: str = ""):
        super().__init__(status, reason, message)
        self.status, self.reason, self.message = status, reason, message

    def __str__(self) -> str:
        return f"Drive API {self.status} {self.reason}: {self.message}"[:300]

    @property
    def retryable(self) -> bool:
        return self.status in (429, 500, 502, 503, 504) or self.reason in _RETRY_REASONS


def _error(r: httpx.Response) -> DriveError:
    reason, message = "", ""
    try:
        err = r.json().get("error", {})
        message = re.sub(r"key=[^&\s'\"]+", "key=***", str(err.get("message", "")))
        reason = (err.get("errors") or [{}])[0].get("reason", "") or str(err.get("status", ""))
    except Exception:
        pass
    return DriveError(r.status_code, reason, message)


@dataclass
class DriveFile:
    id: str
    name: str
    mime_type: str
    modified_time: Optional[str]
    size: Optional[int]
    thumbnail_link: Optional[str] = None
    md5: Optional[str] = None                    # Drive md5Checksum (binary files only)
    shortcut_target: Optional[str] = None        # a shortcut: the id it points at
    shortcut_target_mime: Optional[str] = None

    @property
    def is_folder(self) -> bool:
        return self.mime_type == FOLDER_MIME

    @property
    def is_shortcut(self) -> bool:
        return self.mime_type == SHORTCUT_MIME

    @property
    def is_image(self) -> bool:
        return skip_reason(self) is None and not self.is_folder and not self.is_shortcut


def _drive_file(f: dict) -> DriveFile:
    sc = f.get("shortcutDetails") or {}
    md5 = (f.get("md5Checksum") or "").lower() or None
    return DriveFile(f["id"], f.get("name", ""), f.get("mimeType", ""), f.get("modifiedTime"),
                     int(f["size"]) if f.get("size") else None, f.get("thumbnailLink"),
                     md5 if md5 and re.fullmatch(r"[0-9a-f]{32}", md5) else None,
                     sc.get("targetId"), sc.get("targetMimeType"))


# ── What is a photo, and why an item is skipped ─────────────────────────────────────────────────────────────────
IMAGE_EXTENSIONS = frozenset({"jpg", "jpeg", "jfif", "jpe", "png", "webp", "avif", "heic", "heif", "gif", "tif",
                              "tiff", "bmp"})
_SHEET_MIMES = frozenset({"application/vnd.google-apps.spreadsheet", "text/csv", "application/vnd.ms-excel",
                          "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                          "application/vnd.oasis.opendocument.spreadsheet"})
_DOC_MIMES = frozenset({"application/vnd.google-apps.document", "application/vnd.google-apps.presentation",
                        "application/pdf", "application/msword", "text/plain", "application/rtf",
                        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                        "application/vnd.openxmlformats-officedocument.presentationml.presentation",
                        "application/vnd.ms-powerpoint", "application/vnd.oasis.opendocument.text"})
SKIP_REASONS = ("video", "doc", "sheet", "desktop_ini", "other", "too_large", "decode_error", "depth_limit",
                "shortcut_loop", "shortcut_unreadable", "shortcut_elsewhere", "duplicate_item", "deferred_cap",
                "deferred_reject")


def _extension(name: str) -> str:
    return name.rsplit(".", 1)[-1].lower() if "." in name else ""


def skip_reason(f: DriveFile) -> Optional[str]:
    """Why a (non-folder, non-shortcut) item is not a photo, or None for a photo. A photo is an image/* item (not SVG)
    or an untyped binary (application/octet-stream) with a photo file extension; its real format is read from its
    bytes at download (services/photos/sync.sniff)."""
    mime = (f.mime_type or "").lower()
    if f.name.strip().lower() == "desktop.ini":
        return "desktop_ini"
    if mime.startswith("image/"):
        return "other" if mime == "image/svg+xml" else None
    if mime in ("application/octet-stream", "") and _extension(f.name) in IMAGE_EXTENSIONS:
        return None
    if mime.startswith("video/"):
        return "video"
    if mime in _SHEET_MIMES:
        return "sheet"
    if mime in _DOC_MIMES:
        return "doc"
    return "other"


_LINK_ID = re.compile(r"(?:/folders/|/file/d/|/document/d/|/spreadsheets/d/|/presentation/d/|/drive/u/\d+/folders/"
                      r"|[?&]id=)([A-Za-z0-9_-]{10,200})")
_BARE_ID = re.compile(r"[A-Za-z0-9_-]{10,200}")


def parse_drive_link(text: Optional[str]) -> Optional[str]:
    """The Drive id in a pasted link (folder, file, Sheet, Doc, ``open?id=``) or a bare id; None when there is none."""
    value = (text or "").strip()
    if not value:
        return None
    m = _LINK_ID.search(value)
    if m:
        return m.group(1)
    return value if _BARE_ID.fullmatch(value) else None


def load_credentials() -> dict:
    key = os.environ.get("GDRIVE_API_KEY")
    if key:
        return {"api_key": key}
    from shared.secrets import _fetch_secret_sdk, _get_cached
    secret_id = os.environ.get("SECRET_GDRIVE_ID", "aa-cis/dev/gdrive-photo-reader")
    raw = _get_cached("gdrive", lambda: _fetch_secret_sdk(secret_id)).strip()
    return json.loads(raw) if raw.startswith("{") else {"api_key": raw}


class DriveClient:
    def __init__(self, creds: dict, http: Optional[httpx.AsyncClient] = None):
        self.creds = creds
        self.http = http or httpx.AsyncClient(timeout=60, follow_redirects=True)
        self._token: Optional[str] = None
        self._token_exp = 0.0
        self._last_download = 0.0

    async def aclose(self) -> None:
        await self.http.aclose()

    async def _auth(self) -> tuple[dict, dict]:
        """(params, headers) for one request."""
        if "private_key" not in self.creds:
            # Header, not `?key=`: an httpx error message carries the URL, and it was stored as the
            # photo's error and logged (S207).
            return {}, {"X-Goog-Api-Key": self.creds["api_key"]}
        if not self._token or time.time() > self._token_exp - 60:
            import jwt
            now = int(time.time())
            assertion = jwt.encode({"iss": self.creds["client_email"], "scope": SCOPE, "aud": TOKEN_URL,
                                    "iat": now, "exp": now + 3600}, self.creds["private_key"],
                                   algorithm="RS256")
            r = await self.http.post(TOKEN_URL, data={
                "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer", "assertion": assertion})
            r.raise_for_status()
            body = r.json()
            self._token, self._token_exp = body["access_token"], time.time() + body.get("expires_in", 3600)
        return {}, {"Authorization": f"Bearer {self._token}"}

    async def list_children(self, folder_id: str) -> list[DriveFile]:
        out: list[DriveFile] = []
        page: Optional[str] = None
        while True:
            params, headers = await self._auth()
            params.update({"q": f"'{folder_id}' in parents and trashed = false", "fields": _FIELDS,
                           "pageSize": 1000, "supportsAllDrives": "true",
                           "includeItemsFromAllDrives": "true"})
            if page:
                params["pageToken"] = page
            r = await self._get(f"{API}/files", params, headers)
            body = r.json()
            out.extend(_drive_file(f) for f in body.get("files", []))
            page = body.get("nextPageToken")
            if not page:
                return out

    async def get_file(self, file_id: str) -> DriveFile:
        """One item's metadata (a folder, a file, a shortcut). Raises DriveError (404: not found or not shared with
        the reader key)."""
        params, headers = await self._auth()
        params.update({"fields": _FILE_FIELDS, "supportsAllDrives": "true"})
        r = await self._get(f"{API}/files/{file_id}", params, headers)
        return _drive_file(r.json())

    async def _get(self, url: str, params: dict, headers: dict) -> httpx.Response:
        """GET with retries on rate-limit / server errors. Raises DriveError (no URL in it)."""
        for delay in (*RETRY_DELAYS, None):
            try:
                r = await self.http.get(url, params=params, headers=headers)
            except httpx.HTTPError as e:   # network: message has no query string, but keep it short
                err = DriveError(0, type(e).__name__, "")
            else:
                if r.status_code < 400:
                    return r
                err = _error(r)
                if not err.retryable:
                    raise err
            if delay is None:
                raise err
            await asyncio.sleep(delay)
        raise AssertionError("unreachable")

    async def download(self, file_id: str, thumbnail_link: Optional[str] = None) -> bytes:
        """The image bytes in memory (small files and tests; the sync streams with :meth:`download_to`)."""
        buf = io.BytesIO()
        await self.download_to(file_id, buf, thumbnail_link=thumbnail_link)
        return buf.getvalue()

    async def download_to(self, file_id: str, dest: BinaryIO, *, thumbnail_link: Optional[str] = None,
                          max_bytes: Optional[int] = None) -> int:
        """Stream the image into ``dest`` (a seekable binary file, written from its start) and return its size.

        S207: Drive blocks `alt=media` from the ECS NAT IP for a while after ~100 downloads in a row (403, every
        file). The listing's thumbnailLink is served by the image host (lh3.googleusercontent.com, not the Drive API
        quota); "=s0" returns the ORIGINAL file (same size and bytes as alt=media) — use it first, `alt=media` only
        when there is no link or the image host fails.

        AA-1413 follow-up (S313): the body goes to ``dest`` chunk by chunk, never into one bytes object (a 33 MB file
        was held whole, twice over while httpx joined it). ``max_bytes``: a file whose declared length or streamed
        size passes it raises :class:`FileTooLarge` (the setting cis.photos.sync_max_file_mb)."""
        wait = self._last_download + MIN_DOWNLOAD_INTERVAL - time.monotonic()
        if wait > 0:
            await asyncio.sleep(wait)
        self._last_download = time.monotonic()
        if thumbnail_link:
            url = re.sub(r"=s\d+(-c)?$", "", thumbnail_link) + f"=s{THUMB_SIZE}"
            try:
                async with self.http.stream("GET", url) as r:
                    if r.status_code == 200 and r.headers.get("content-type", "").startswith("image/"):
                        return await _write_body(r, dest, max_bytes)
            except httpx.HTTPError:
                pass
        params, headers = await self._auth()
        params["alt"] = "media"
        return await self._stream_to(f"{API}/files/{file_id}", params, headers, dest, max_bytes)

    async def _stream_to(self, url: str, params: dict, headers: dict, dest: BinaryIO,
                         max_bytes: Optional[int]) -> int:
        """:meth:`_get` for a body streamed into ``dest``: the same retries (each retry rewrites ``dest`` from its
        start). Raises DriveError (no URL in it) or FileTooLarge (never retried)."""
        for delay in (*RETRY_DELAYS, None):
            try:
                async with self.http.stream("GET", url, params=params, headers=headers) as r:
                    if r.status_code < 400:
                        return await _write_body(r, dest, max_bytes)
                    await r.aread()
                    err = _error(r)
            except httpx.HTTPError as e:   # network, also mid-body: message has no query string, keep it short
                err = DriveError(0, type(e).__name__, "")
            else:
                if not err.retryable:
                    raise err
            if delay is None:
                raise err
            await asyncio.sleep(delay)
        raise AssertionError("unreachable")


class FileTooLarge(ValueError):
    """A file larger than the per-file ceiling (the sync counts it as too_large; nothing of it is kept)."""

    def __init__(self, size: int, max_bytes: int):
        super().__init__(size, max_bytes)
        self.size, self.max_bytes = size, max_bytes

    def __str__(self) -> str:
        return f"file is over {self.max_bytes} bytes (at least {self.size})"


async def _write_body(r: httpx.Response, dest: BinaryIO, max_bytes: Optional[int]) -> int:
    """Copy a streamed response body into ``dest`` from its start; refuse it past ``max_bytes`` (declared length
    first, then the bytes actually read: a missing or wrong Content-Length is never trusted)."""
    declared = r.headers.get("content-length", "")
    if max_bytes is not None and declared.isdigit() and int(declared) > max_bytes:
        raise FileTooLarge(int(declared), max_bytes)
    dest.seek(0)
    dest.truncate()
    size = 0
    async for chunk in r.aiter_bytes():
        size += len(chunk)
        if max_bytes is not None and size > max_bytes:
            raise FileTooLarge(size, max_bytes)
        dest.write(chunk)
    dest.flush()
    return size


@dataclass
class WalkedFile:
    path: list[str]          # folder names from the source (excluded) down to the photo's folder
    file: DriveFile
    via_shortcut: bool = False   # reached through a shortcut (to the file, or to a folder above it)
    folder_id: Optional[str] = None   # the Drive folder listed when the file was seen (the real one behind a shortcut)


@dataclass
class WalkResult:
    """What a walk of one source saw. ``complete`` is false when a folder was left unread (depth limit, a listing that
    failed, the time budget of a Preview): then no file may be marked gone."""
    photos: list[WalkedFile] = field(default_factory=list)
    folders: int = 0
    sheets: list[dict] = field(default_factory=list)
    children: list[dict] = field(default_factory=list)   # the source's own child folders (a root source lists them)
    # folders below this source that are other registered sources: {id, path}; not entered (their own walk reads them)
    nested_sources: list[dict] = field(default_factory=list)
    skipped: Counter = field(default_factory=Counter)
    max_depth: int = 0                                   # folder levels below the source of the deepest photo
    complete: bool = True

    def counts(self) -> dict:
        md5s = {w.file.md5 for w in self.photos if w.file.md5}
        return {"folders": self.folders, "photos": len(self.photos), "distinct_md5": len(md5s),
                "photos_without_md5": sum(1 for w in self.photos if not w.file.md5),
                "sheets": len(self.sheets), "max_depth": self.max_depth, "complete": self.complete,
                "nested_sources": len(self.nested_sources), "skipped": dict(sorted(self.skipped.items()))}


# technical-constant: Drive listings in flight at once per walk (a source of ~120 folders lists in seconds; well
# under the Drive API per-user rate)
LIST_FANOUT = 4


class _Walker:
    """One walk: the folders and files already seen (loop and duplicate protection) and the result being filled."""

    def __init__(self, client, root_id: str, max_depth: int, res: WalkResult, others: frozenset = frozenset()):
        self.client, self.root_id, self.max_depth, self.res = client, root_id, max_depth, res
        self.others = others - {root_id}
        self.seen_folders = {root_id}
        self.seen_files: set[str] = set()
        self.complete = True
        self.sem = asyncio.Semaphore(LIST_FANOUT)

    async def listing(self, folder_id: str):
        async with self.sem:
            return await self.client.list_children(folder_id)

    def add_photo(self, path: list[str], f: DriveFile, via_shortcut: bool, folder_id: Optional[str] = None) -> None:
        if f.id in self.seen_files:
            self.res.skipped["duplicate_item"] += 1
            return
        self.seen_files.add(f.id)
        self.res.photos.append(WalkedFile(path, f, via_shortcut, folder_id))
        self.res.max_depth = max(self.res.max_depth, len(path))

    def add_folder(self, folder_id: str, path: list[str], nxt: list, via_shortcut: bool = False) -> bool:
        if folder_id in self.others:
            # another source's folder: its own walk reads it (and its gone sweep); this walk stays complete
            self.res.skipped["other_source"] += 1
            if folder_id not in {n["id"] for n in self.res.nested_sources}:
                self.res.nested_sources.append({"id": folder_id, "path": " › ".join(path)})
            return False
        if folder_id in self.seen_folders:
            self.res.skipped["shortcut_loop"] += 1
            return False
        if len(path) > self.max_depth:
            self.res.skipped["depth_limit"] += 1
            self.complete = False
            return False
        self.seen_folders.add(folder_id)
        self.res.folders += 1
        nxt.append((folder_id, path, via_shortcut))
        return True

    async def visit(self, parent_id: str, path: list[str], f: DriveFile, nxt: list, via_shortcut: bool) -> None:
        name = f.name.strip()
        if f.is_folder:
            added = self.add_folder(f.id, path + [name], nxt, via_shortcut)
            if parent_id == self.root_id and (added or f.id in self.others):
                self.res.children.append({"id": f.id, "name": name})
            return
        if f.is_shortcut:
            await _follow_shortcut(self.client, f, path, self.res, self.add_photo, self.add_folder, nxt, parent_id)
            return
        reason = skip_reason(f)
        if reason is None:
            self.add_photo(path, f, via_shortcut, parent_id)
            return
        self.res.skipped[reason] += 1
        if reason == "sheet":
            self.res.sheets.append({"id": f.id, "name": f.name, "mime_type": f.mime_type, "path": " › ".join(path)})


async def walk_tree(client, root_id: str, *, max_depth: int, result: Optional[WalkResult] = None,
                    other_sources=()) -> WalkResult:
    """Every photo below ``root_id`` with its folder path, folder level by level (``LIST_FANOUT`` listings at once).

    ``other_sources``: the Drive ids of the other registered sources; a folder among them is not entered (listed in
    ``nested_sources``). ``result`` may be passed in so a caller that stops the walk on a time budget still reads what
    was seen (it is filled in place; ``complete`` is set false first and back to true only at the end)."""
    res = result if result is not None else WalkResult()
    res.complete = False
    walker = _Walker(client, root_id, max_depth, res, frozenset(other_sources))
    level: list[tuple[str, list[str], bool]] = [(root_id, [], False)]
    while level:
        listed = await asyncio.gather(*(walker.listing(fid) for fid, _, _ in level))
        nxt: list[tuple[str, list[str], bool]] = []
        for (folder_id, path, via), children in zip(level, listed):
            for f in sorted(children, key=lambda x: (x.name, x.id)):
                await walker.visit(folder_id, path, f, nxt, via)
        level = nxt
    res.complete = walker.complete
    return res


async def _follow_shortcut(client, f: DriveFile, path, res: WalkResult, add_photo, add_folder, nxt, parent_id) -> None:
    target = f.shortcut_target
    if not target:
        res.skipped["shortcut_unreadable"] += 1
        return
    if f.shortcut_target_mime == FOLDER_MIME:
        add_folder(target, path + [f.name.strip()], nxt, True)
        return
    try:
        real = await client.get_file(target)
    except Exception:  # noqa: BLE001 — a shortcut to an item the reader key cannot see is counted, not fatal
        res.skipped["shortcut_unreadable"] += 1
        return
    if real.is_folder:
        add_folder(real.id, path + [f.name.strip()], nxt, True)
    elif real.is_shortcut:
        res.skipped["shortcut_loop"] += 1         # a shortcut to a shortcut is not followed twice
    elif skip_reason(real) is None:
        add_photo(path, real, True, parent_id)
    else:
        res.skipped[skip_reason(real)] += 1
