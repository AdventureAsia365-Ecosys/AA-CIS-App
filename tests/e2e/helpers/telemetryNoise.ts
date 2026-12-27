// tests/e2e/helpers/telemetryNoise.ts
// AA-1008 — a browser console error that only says an error report did not reach Sentry (the ingest host was away or
// refused one envelope). The app works without it, so a run over the deployed admin must not turn red on it.
// Only the two lines Chromium logs for such a request count, and only for a Sentry ingest host over https. Anything
// else about that host still fails the run: a CSP refusal ("Refused to connect") is a defect of ours.
const INGEST_HOST = /\.ingest(\.[a-z]{2})?\.sentry\.io$/;

function isIngest(url: string): boolean {
  try {
    const u = new URL(url);
    return u.protocol === 'https:' && INGEST_HOST.test(u.hostname);
  } catch {
    return false;
  }
}

/** `source` is the URL the message is about (`msg.location().url`). */
export function isTelemetryNoise(text: string, source: string | undefined): boolean {
  if (text.startsWith('Failed to load resource')) return isIngest(source ?? '');
  const cors = /^Access to fetch at '([^']+)' from origin '[^']+' has been blocked by CORS policy/.exec(text);
  return cors !== null && isIngest(cors[1]);
}
