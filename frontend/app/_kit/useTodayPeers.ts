"use client";
// app/_kit/useTodayPeers.ts
// AA-1390 — the browser's one read of GET /admin/today/peers (what waits for the person in Booking), shared by Today and
// the sidebar's Apps list: one query key, so the sidebar's number and the page's rows are one answer. Only Today asks
// (`ask`); the sidebar is on every page, so it only reads the answer Today already has. Never polled.

import { useQuery } from "@tanstack/react-query";
import { TODAY_PEERS_API, type TodayPeers } from "@/lib/peerRows";
import { apiGet } from "./api";

export const TODAY_PEERS_KEY = ["today-peers"] as const;

export function useTodayPeers(ask: boolean) {
  return useQuery({
    queryKey: TODAY_PEERS_KEY,
    queryFn: () => apiGet<TodayPeers>(TODAY_PEERS_API, { admin: true }),
    enabled: ask,
    retry: false,   // the source says "did not answer" with its own Retry
  });
}
