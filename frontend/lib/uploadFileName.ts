// lib/uploadFileName.ts — AA-1307: the name of an uploaded Excel file as a person knows it. The stored name carries a
// UUID prefix (POST /admin/upload-url); Import tours and Rewrite show it without.

const UUID_PREFIX = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}_/i;

export function uploadFileName(stored: string | null | undefined): string {
  return stored ? stored.replace(UUID_PREFIX, "") : "—";
}
