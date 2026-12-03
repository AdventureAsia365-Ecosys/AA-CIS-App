// frontend/app/api/auth/security/start/route.ts
// AA-1366 — Security page step-up sign-in (fresh managed login with the self-service scope). Handler and rules: lib/securityRoutes.ts (root ADR 0006d).
import type { NextRequest } from "next/server";
import { handleSecurityStart } from "@/lib/cognitoRoutes";

export function GET(request: NextRequest) {
  return handleSecurityStart(request);
}
