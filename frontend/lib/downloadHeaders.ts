// frontend/lib/downloadHeaders.ts — AA-1197 (S299 live check O6): the extra response headers the admin BFF forwards for
// the server-built downloads of AI & spend › Spend (a bill's CSV / PDF, the cost statement's CSV / PDF), and for the report of one tour import (AA-1494).
//
// The BFF proxies forward Content-Type only (lib/proxyResponse.ts, a byte copy vendored by other apps, left as is).
// For these paths alone the admin proxy (app/api/admin/[...path]/route.ts) also forwards Content-Disposition (the file
// name the server chose) and the bill PDF's seal state (X-Pdf-Seal, X-Pdf-Sha256), each only when its value has the
// shape the backend writes, so nothing else from upstream reaches the browser. The page fetches same-origin, so it can
// read them (no CORS exposure needed). Pure (no Next import) so node --test can load it.

const DOWNLOAD_PATH = /^(aws-bills\/[a-z][a-z0-9_]{0,31}\/\d{4}-\d{2}\/(pdf|csv)|cost-statement\/\d{4}-\d{2}\/(pdf|csv)|upload-history\/[0-9a-f-]{36}\/report\.csv)$/;
const CHECKS: Readonly<Record<string, RegExp>> = {
  "content-disposition": /^attachment; filename="[A-Za-z0-9._-]{1,120}"$/,
  "x-pdf-seal": /^(sealed|match|mismatch|unsealed|unresolved|unavailable|not_closed)$/,
  "x-pdf-sha256": /^[0-9a-f]{64}$/,
};

/** Is `path` (the admin path after /api/admin/, no query) one of the server-built downloads? */
export function isDownloadPath(path: string): boolean {
  return DOWNLOAD_PATH.test(path);
}

/** The download headers of an upstream answer worth forwarding for `path` (empty for any other path). */
export function downloadHeaders(path: string, upstream: { get(name: string): string | null }): Record<string, string> {
  if (!isDownloadPath(path)) return {};
  const out: Record<string, string> = {};
  for (const [name, shape] of Object.entries(CHECKS)) {
    const value = upstream.get(name);
    if (value && shape.test(value)) out[name] = value;
  }
  return out;
}

/** `answer` (the proxy's response) with the download headers of `upstream` for `path` set on it; returns `answer`. */
export function withDownloadHeaders<T extends { headers: { set(name: string, value: string): void } }>(
  path: string, upstream: { headers: { get(name: string): string | null } }, answer: T,
): T {
  for (const [name, value] of Object.entries(downloadHeaders(path, upstream.headers))) answer.headers.set(name, value);
  return answer;
}

/** The file name in a Content-Disposition header the backend wrote, or null. */
export function attachmentName(header: string | null): string | null {
  const m = /^attachment; filename="([A-Za-z0-9._-]{1,120})"$/.exec(header ?? "");
  return m ? m[1] : null;
}
