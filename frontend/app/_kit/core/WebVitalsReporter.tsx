// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
"use client";
// app/_kit/core/WebVitalsReporter.tsx — AA-1201 (S304): reports the Web Vitals of a page view to the app's own server
// route (0 USD, no paid monitoring service). Mount it once in the root layout: <WebVitalsReporter endpoint="..." />.
//
// next/web-vitals hands every LCP, INP, CLS, FCP and TTFB value to the queue of webVitals.ts; the first one fixes the
// page load's route (its landing route) and device class. Each time the page is hidden (tab switch, close, navigation
// away) the newest pending values are sent with navigator.sendBeacon (fetch keepalive where sendBeacon is missing), one
// report; a CLS or INP that grew afterwards is sent again at the next hide with the same metric id and CIS replaces the
// stored value. The server route answers 204 whatever CIS says, so a report never shows as a console error. Nothing is
// sent while no metric is pending.
import { useEffect } from "react";
import { useReportWebVitals } from "next/web-vitals";
import { createVitalsQueue, deviceClass, newNavId, type VitalMetric } from "./webVitals";

type Queue = ReturnType<typeof createVitalsQueue>;
let queue: Queue | null = null;

function pageQueue(): Queue {
  // One queue (and one random page view id) per page load: a module value lives until the next full load.
  queue ??= createVitalsQueue(newNavId());
  return queue;
}

function report(metric: VitalMetric): void {
  pageQueue().add(metric, window.location.pathname, deviceClass(window.innerWidth));
}

function send(endpoint: string): void {
  const r = pageQueue().report();
  if (r === null) return;
  const body = JSON.stringify(r);
  try {
    const blob = new Blob([body], { type: "application/json" });
    if (typeof navigator.sendBeacon === "function" && navigator.sendBeacon(endpoint, blob)) return;
    void fetch(endpoint, {
      method: "POST", body, keepalive: true, credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
    }).catch(() => undefined);
  } catch {
    // Reporting is best effort: never break the page.
  }
}

export function WebVitalsReporter({ endpoint }: { endpoint: string }) {
  useReportWebVitals(report);
  useEffect(() => {
    const onHidden = () => {
      if (document.visibilityState === "hidden") send(endpoint);
    };
    const onPageHide = () => send(endpoint);
    document.addEventListener("visibilitychange", onHidden);
    window.addEventListener("pagehide", onPageHide);
    return () => {
      document.removeEventListener("visibilitychange", onHidden);
      window.removeEventListener("pagehide", onPageHide);
    };
  }, [endpoint]);
  return null;
}
