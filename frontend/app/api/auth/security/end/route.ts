// frontend/app/api/auth/security/end/route.ts
// AA-1366 — end the step-up session (revoke + clear cookies). Handler and rules: lib/securityRoutes.ts (root ADR 0006d).
// AA-911: the cross-site refusal runs before any cookie or body is read (tests/unit/test_aa911_bff_cross_site.py).
import type { NextRequest } from "next/server";
import { refuseCrossSiteWrite } from "@/lib/crossSiteGuard";
import { handleEnd } from "@/lib/securityRoutes";
import { SECURITY_RT_COOKIE } from "@/lib/cognitoSelfService";

export async function POST(req: NextRequest) {
  const refused = refuseCrossSiteWrite(req);
  if (refused) return refused;
  return handleEnd(req, req.cookies.get(SECURITY_RT_COOKIE)?.value);
}
