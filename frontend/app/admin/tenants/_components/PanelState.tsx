"use client";
// app/admin/tenants/_components/PanelState.tsx
// AA-1308: what a section of Tenant 360 shows while its own data loads and when the load failed: the kit skeleton,
// announced once, and the kit ErrorState with Retry (it was a line of 12 px text without a way to try again).

import { ErrorState, SkeletonStyle, TableSkeleton } from "../../../_kit";

export function PanelLoading({ label, rows = 5, cols = 4 }: { label: string; rows?: number; cols?: number }) {
  return (
    <div role="status" aria-busy="true" aria-label={label} data-testid="tenant-panel-loading">
      <SkeletonStyle />
      <TableSkeleton rows={rows} cols={cols} />
    </div>
  );
}

export function PanelError({ message, onRetry }: { message: string; onRetry: () => void }) {
  return (
    <div role="alert" data-testid="tenant-panel-error">
      <ErrorState message={message} onRetry={onRetry} />
    </div>
  );
}
