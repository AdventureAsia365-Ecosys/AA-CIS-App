// frontend/app/api/auth/security/totp/start/route.ts
// AA-1366 — new authenticator secret: QR code + setup key. Handler and rules: lib/securityRoutes.ts (root ADR 0006d).
// AA-911: the cross-site refusal runs before any cookie or body is read (tests/unit/test_aa911_bff_cross_site.py).
import type { NextRequest } from "next/server";
import { refuseCrossSiteWrite } from "@/lib/crossSiteGuard";
import { handleTotpStart } from "@/lib/securityRoutes";

export async function POST(req: NextRequest) {
  const refused = refuseCrossSiteWrite(req);
  if (refused) return refused;
  await req.json().catch(() => null); // no body fields: read and dropped
  return handleTotpStart(req);
}
