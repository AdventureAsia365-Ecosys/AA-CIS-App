// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
"use client";
// app/_kit/core/RouteStates.tsx
// AA-1199 (S300 audit Q8) — what a route shows while it loads and when it fails, the same in every app. A Next.js
// route folder re-exports them:
//
//   // app/(crm)/loading.tsx (a server file may re-export it)
//   export { RouteLoading as default } from "@/app/_kit/core/RouteStates";
//
//   // app/(crm)/error.tsx: Next.js requires the error file itself to start with "use client"
//   "use client";
//   import { RouteError } from "@/app/_kit/core/RouteStates";
//   export default function SectionError({ error, reset }: { error: Error & { digest?: string }; reset: () => void }) {
//     return <RouteError error={error} reset={reset} />;
//   }
//
// RouteLoading: a skeleton of the usual page (a title bar, a line of text, a table), announced once as "Loading this
// page" (role="status", aria-busy). RouteError: the kit ErrorState with a Retry that calls Next's `reset` (render the
// segment again); the error itself goes to the console only (never its message on screen: it may hold internals).
// `frame` wraps either in the kit PageFrame, for an app whose pages render their own frame (CIS, Booking: the shell's
// main="page"); an app whose shell renders the <main> (the CRM) leaves it off.
import { useEffect } from "react";
import { PageFrame } from "./PageFrame";
import { ErrorState, SkeletonBar, SkeletonStyle, TableSkeleton } from "./primitives";
import { KIT_MESSAGES } from "./kit.messages";
import { SPACE, space } from "./tokens";
import { useT } from "./useI18n";

function Framed({ frame, children }: { frame: boolean; children: React.ReactNode }) {
  return frame ? <PageFrame>{children}</PageFrame> : <>{children}</>;
}

export function RouteLoading({ frame = false }: { frame?: boolean } = {}) {
  const t = useT(KIT_MESSAGES);
  return (
    <Framed frame={frame}>
      <div role="status" aria-busy="true" aria-label={t("routeLoading")} data-kit-route="loading"
        style={{ display: "flex", flexDirection: "column", gap: space(5), padding: frame ? 0 : `${SPACE.xl} 0` }}>
        <SkeletonStyle />
        <div style={{ display: "flex", flexDirection: "column", gap: SPACE.sm }}>
          <SkeletonBar w={260} h={24} />
          <SkeletonBar w="45%" h={12} />
        </div>
        <TableSkeleton rows={6} cols={4} />
      </div>
    </Framed>
  );
}

export function RouteError({
  error,
  reset,
  frame = false,
}: {
  error: Error & { digest?: string };
  reset?: () => void;
  frame?: boolean;
}) {
  const t = useT(KIT_MESSAGES);
  useEffect(() => {
    console.error(error);
  }, [error]);
  return (
    <Framed frame={frame}>
      <div role="alert" data-kit-route="error">
        <ErrorState message={t("routeError")} onRetry={reset} />
      </div>
    </Framed>
  );
}
