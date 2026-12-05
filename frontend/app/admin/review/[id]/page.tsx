"use client";
// app/admin/review/[id]/page.tsx — AA-1376 (S305 UX rework): one review of the Review Queue as a full-width workspace
// (opened from a queue row; the drawer it replaces was 760 px wide). See ../ReviewWorkspace.tsx.
import { useParams } from "next/navigation";
import { ToastProvider } from "../../../_kit";
import { ReviewWorkspace } from "../ReviewWorkspace";

export default function ReviewWorkspacePage() {
  const params = useParams<{ id: string }>();
  return (
    <ToastProvider>
      <ReviewWorkspace reviewId={params.id} />
    </ToastProvider>
  );
}
