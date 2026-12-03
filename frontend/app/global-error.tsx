"use client";

import * as Sentry from "@sentry/nextjs";
import { useEffect } from "react";
// The root layout (and with it globals.css) is replaced while this renders: load the kit tokens here so SPACE resolves.
import "./_kit/core/tokens.css";
import { SPACE } from "./_kit/core/tokens";

export default function GlobalError({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  useEffect(() => {
    Sentry.captureException(error);
  }, [error]);

  return (
    <html>
      <body>
        <div style={{ padding: SPACE["2xl"], fontFamily: "sans-serif" }}>
          <h2>Something went wrong</h2>
          <button onClick={() => reset()}>Try again</button>
        </div>
      </body>
    </html>
  );
}
