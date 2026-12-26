"use client";
// app/admin/tenant-qa/_filters.ts — AA-1309: the filters every Tenant content QA page shares (tenant, channel, dates),
// as kit FilterBar props. The tenants are the staff reader's own list (GET /admin/tenant-names), by name; a suspended
// one stays offered because its content is still here.

import { useCallback, useMemo } from "react";
import { defineMessages } from "../../_kit/core/i18n";
import { useT, type FilterSelect } from "../../_kit";
import { CHANNELS } from "@/lib/tenantQa";
import { tenantOptionText } from "@/lib/tenants";
import { CHANNEL } from "../_components/channel.messages";
import { useTenants } from "../_components/TenantSelect";

const F = defineMessages(
  { tenant: "Tenant", allTenants: "All tenants", channel: "Channel", dates: "Dates" },
  { tenant: "Tenant", allTenants: "Mọi tenant", channel: "Kênh", dates: "Ngày" },
);

/** A select grows with its longest option: a fixed width keeps the bar still when the names arrive. */
const TENANT_WIDTH = 220;
const CHANNEL_WIDTH = 170;

/** A channel's name; an unknown code as it is, "—" for none. */
export function useChannelLabel(): (code: string | null | undefined) => string {
  const t = useT(CHANNEL) as unknown as (key: string) => string;
  return useCallback((code) => (!code ? "—" : Object.hasOwn(CHANNEL.en, code) ? t(code) : code), [t]);
}

/** `counts`: how many matches each channel has (shown beside its name while no channel is picked). */
export function useQaFilters(counts?: Record<string, number> | null) {
  const t = useT(F);
  const channelLabel = useChannelLabel();
  const { tenants } = useTenants();
  return useMemo(() => {
    const tenant: FilterSelect = {
      key: "tenant", label: t("tenant"), allLabel: t("allTenants"), width: TENANT_WIDTH,
      options: tenants.map((x) => ({ value: x.tenant_id, label: tenantOptionText(x) })),
    };
    const named = (c: string) => (counts ? `${channelLabel(c)} (${counts[c] ?? 0})` : channelLabel(c));
    const channel: FilterSelect = {
      key: "channel", label: t("channel"), allLabel: channelLabel("all"), width: CHANNEL_WIDTH,
      options: CHANNELS.map((c) => ({ value: c, label: named(c) })),
    };
    return { tenant, channel, dates: { fromKey: "from", toKey: "to", label: t("dates") } };
  }, [t, tenants, channelLabel, counts]);
}
