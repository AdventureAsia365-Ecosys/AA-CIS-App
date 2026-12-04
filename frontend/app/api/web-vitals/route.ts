// frontend/app/api/web-vitals/route.ts — AA-1201 (S304): the CIS admin's Web Vitals server route. The kit reporter
// (app/_kit/core/WebVitalsReporter.tsx, mounted in app/layout.tsx) sends one report per route when a page is hidden;
// this route refuses a cross-site write (lib/crossSiteGuard.ts), adds the app id, the public origin of this site and the
// commit it runs (the browser never picks them; kit forwardBody) and forwards it to the CIS ingest
// POST /content/web-vitals/v1/samples, which checks origin, size, shape and rate and samples the page view. It answers
// the browser 204 whatever CIS says: a dropped report must never be a console error of the page. No session, no cookie
// read, no secret: the ingest is public. Outside proxy.ts (its matcher is /admin/* and /login only).
import { NextRequest } from "next/server";
import { refuseCrossSiteWrite } from "@/lib/crossSiteGuard";
import { requestOrigin } from "@/lib/sameOrigin";
import {
  FORWARD_MAX_BYTES, WEB_VITALS_APP_HEADER, WEB_VITALS_INGEST_PATH, forwardBody,
} from "@/app/_kit/core/webVitals";

const API_URL = process.env.API_URL ?? "https://api-cis.lumiguides.it.com";
const FORWARD_TIMEOUT_MS = 3000; // a report is best effort: never hold a server worker longer

export const dynamic = "force-dynamic";

function done(): Response {
  return new Response(null, { status: 204, headers: { "Cache-Control": "no-store" } });
}

export async function POST(req: NextRequest) {
  const refused = refuseCrossSiteWrite(req);
  if (refused) return refused;
  const declared = Number(req.headers.get("content-length") ?? "0");
  if (declared > FORWARD_MAX_BYTES) return done();
  const body = forwardBody(await req.text(), { app: "cis", origin: requestOrigin(req), buildSha: process.env.GIT_SHA });
  if (body === null) return done();
  try {
    const res = await fetch(`${API_URL}${WEB_VITALS_INGEST_PATH}`, {
      method: "POST", body, cache: "no-store", signal: AbortSignal.timeout(FORWARD_TIMEOUT_MS),
      headers: { "Content-Type": "application/json", [WEB_VITALS_APP_HEADER]: "cis" },
    });
    if (res.status >= 500) console.warn(`web-vitals: CIS ingest answered ${res.status}`);
  } catch (e) {
    console.warn(`web-vitals: CIS ingest unreachable (${e instanceof Error ? e.name : "error"})`);
  }
  return done();
}
