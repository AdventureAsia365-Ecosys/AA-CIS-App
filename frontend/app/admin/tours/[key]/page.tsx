"use client";
// app/admin/tours/[key]/page.tsx — AA-1436: the read-only tour workspace, one page per tour, by catalog key (a source
// tour id works too). See ./TourWorkspace.tsx. Readers: lib/rbac.ts PAGE_RULES /admin/tours (content.read).
import { useParams } from "next/navigation";
import TourWorkspace from "./TourWorkspace";

export default function TourWorkspacePage() {
  const params = useParams<{ key: string }>();
  return <TourWorkspace tourKey={decodeURIComponent(params.key)} />;
}
