"use client";
// app/_kit/AdminPalette.tsx
// AA-752 / AA-1293 — what the CIS admin gives the kit command palette (Ctrl K / ⌘K, core/CommandPalette.tsx): the pages of
// the role's menu (found by their English and Vietnamese names), the search of GET /admin/search (tours, tenants, jobs;
// lib/adminSearch.ts) and the action "Retry a job". The shell renders it in the ShellFrame's palette slot, so it is inside
// the frame, where actions can be registered.
//
// Retry: the row next to a failed job and the action open the Jobs page, which asks before anything runs
// (app/admin/jobs/useJobsUrl.ts). Both only for a session that may write (ops.write) and sees the Jobs page. The API
// decides every call.

import type { ReactNode } from "react";
import { useRouter } from "next/navigation";
import { Building2, FileText, ListChecks, RotateCcw } from "lucide-react";
import { tenant360Href } from "@/lib/adminIa";
import {
  FAILED_JOBS_HREF, JOBS_PATH, SEARCH_DEBOUNCE_MS, SEARCH_MIN_CHARS, searchRows, type SearchResult, type SearchRowKind,
} from "@/lib/adminSearch";
import { tabShown } from "@/lib/roleTabs";
import { allEntries, followExternal, navLabelIn, useNavLabel } from "./adminNav";
import { apiGet } from "./api";
import { CommandPalette } from "./core/CommandPalette";
import type { PaletteRow, PaletteSource } from "./core/commandPalette";
import { useLocalized, useT } from "./core/useI18n";
import { usePaletteActions } from "./core/useShortcuts";
import { SHELL_MESSAGES } from "./shell.messages";
import { useAdminIdentity } from "./useAdminIdentity";
import { useCanWrite } from "./useCanWrite";
import { useRoleTabs } from "./useRoleTabs";

const ICON: Record<SearchRowKind, ReactNode> = {
  tour: <FileText size={16} />, tenant: <Building2 size={16} />, job: <ListChecks size={16} />, retry: <RotateCcw size={16} />,
};

export function AdminPalette({ open, onClose }: { open: boolean; onClose: () => void }) {
  const router = useRouter();
  const t = useT(SHELL_MESSAGES);
  const words = useLocalized(SHELL_MESSAGES);
  const navLabel = useNavLabel();
  const { role } = useAdminIdentity();
  const tabs = useRoleTabs();   // AA-1431: ⌘K never reveals a page outside the role's tabs
  const mayWrite = useCanWrite("ops.write");
  const entries = allEntries(role, tabs);
  const mayRetry = mayWrite && entries.some((e) => e.href === JOBS_PATH);

  usePaletteActions(mayRetry ? [{
    id: "cis.retry-job", label: t("retryAJob"), icon: ICON.retry, href: FAILED_JOBS_HREF,
    keywords: [SHELL_MESSAGES.en.retryAJob, SHELL_MESSAGES.vi.retryAJob],
  }] : []);

  const pages = entries.map((e): PaletteRow => ({
    key: e.href, label: navLabel(e.label), href: e.href, icon: e.icon, external: !!e.external,
    keywords: [navLabelIn(e.label, "en"), navLabelIn(e.label, "vi")],
  }));
  const search: PaletteSource = {
    id: "cis.search", title: t("searchSource"),
    async search(term, signal) {
      const found = await apiGet<SearchResult>(`/api/admin/search?q=${encodeURIComponent(term)}`, { admin: true, signal });
      const rows = searchRows(found, {
        words, shown: (path) => tabShown(tabs, path), mayRetry, tenantHref: tenant360Href,
      });
      return { rows: rows.map(({ kind, ...row }) => ({ ...row, icon: ICON[kind] })) };
    },
  };

  return (
    <CommandPalette open={open} onClose={onClose} pages={pages} sources={[search]}
      minChars={SEARCH_MIN_CHARS} debounceMs={SEARCH_DEBOUNCE_MS}
      words={{ placeholder: t("searchPlaceholder"), label: t("globalSearch") }}
      // AA-1037: a Trade entry is a page of Booking admin: same tab, full page load (not the Next router).
      onNavigate={(row) => { if (!followExternal(row)) router.push(row.href); }} />
  );
}
