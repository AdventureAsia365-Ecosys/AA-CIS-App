// app/admin/upload/importApi.ts — AA-1307: the calls of the import flow. Every failure is an Error with the server's own
// sentence when it sent one (a refusal over a limit names the limit), else the page's text for that call.

import type { CommitResponse, DryRunResponse, UploadLimits } from "./importFiles";
import type { MatchPair } from "./reviewRows";

export const TENANT_ID = "00000000-0000-0000-0000-000000000001";
const XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet";

async function answer<T>(res: Response, failed: (status: number) => string): Promise<T> {
  const body = await res.json().catch(() => null);
  if (!res.ok || body === null) throw new Error(typeof body?.detail === "string" ? body.detail : failed(res.status));
  return body as T;
}

function post(path: string, body: unknown): Promise<Response> {
  return fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
}

export async function readLimits(failed: (status: number) => string): Promise<UploadLimits> {
  return answer<UploadLimits>(await fetch("/api/admin/upload-limits"), failed);
}

/** Stores the file; returns its S3 key. */
export async function storeFile(file: File, failed: { url: (s: number) => string; put: (s: number) => string }): Promise<string> {
  const { upload_url, s3_key } = await answer<{ upload_url: string; s3_key: string }>(
    await post("/api/admin/upload-url", { filename: file.name, tenant_id: TENANT_ID, size_bytes: file.size }), failed.url);
  const put = await fetch(upload_url, { method: "PUT", body: file, headers: { "Content-Type": file.type || XLSX } });
  if (!put.ok) throw new Error(failed.put(put.status));
  return s3_key;
}

type Ingest = { s3Key: string; tabs?: string[]; matches?: MatchPair[] };
const ingest = ({ s3Key, tabs, matches }: Ingest, dryRun: boolean) =>
  post("/api/admin/ingest-s3", { s3_key: s3Key, tenant_id: TENANT_ID, dry_run: dryRun, tabs, matches });

/** The preview checks every tour a save would take (AA-1488), so neither call sends a number of tours. */
export async function previewFile(q: Ingest, failed: (status: number) => string): Promise<DryRunResponse> {
  return answer<DryRunResponse>(await ingest(q, true), failed);
}

export async function saveFile(q: Ingest, failed: (status: number) => string): Promise<CommitResponse> {
  return answer<CommitResponse>(await ingest(q, false), failed);
}
