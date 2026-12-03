// frontend/app/api/auth/security/totp/remove/route.ts
// AA-1366 — remove the authenticator (confirm step + current password). Handler and rules: lib/securityRoutes.ts (root ADR 0006d).
// AA-911: the cross-site refusal runs before any cookie or body is read (tests/unit/test_aa911_bff_cross_site.py).
import type { NextRequest } from "next/server";
import { refuseCrossSiteWrite } from "@/lib/crossSiteGuard";
import { handleTotpRemove, asObject } from "@/lib/securityRoutes";

export async function POST(req: NextRequest) {
  const refused = refuseCrossSiteWrite(req);
  if (refused) return refused;
  return handleTotpRemove(req, asObject(await req.json().catch(() => null)));
}
