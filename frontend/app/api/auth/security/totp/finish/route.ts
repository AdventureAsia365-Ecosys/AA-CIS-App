// frontend/app/api/auth/security/totp/finish/route.ts
// AA-1366 — turn the verified authenticator on (password chosen in the same step). Handler and rules: lib/securityRoutes.ts (root ADR 0006d).
// AA-911: the cross-site refusal runs before any cookie or body is read (tests/unit/test_aa911_bff_cross_site.py).
import type { NextRequest } from "next/server";
import { refuseCrossSiteWrite } from "@/lib/crossSiteGuard";
import { handleTotpFinish, asObject } from "@/lib/securityRoutes";

export async function POST(req: NextRequest) {
  const refused = refuseCrossSiteWrite(req);
  if (refused) return refused;
  return handleTotpFinish(req, asObject(await req.json().catch(() => null)));
}
