// frontend/app/api/auth/security/status/route.ts
// AA-1366 — Security page status (always 200 with a kind). Handler and rules: lib/securityRoutes.ts (root ADR 0006d).
import type { NextRequest } from "next/server";
import { handleStatus } from "@/lib/securityRoutes";

export function GET(request: NextRequest) {
  return handleStatus(request);
}
