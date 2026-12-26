// app/admin/_components/channel.messages.ts — AA-1309: the content channels by name, English and Vietnamese (moved here
// from the Content Trace page, whose table is now the pieces workspace). Brand names stay as they are.

import { defineMessages } from "../../_kit/core/i18n";

/** Keyed by the channel code ("all" = no channel picked). */
export const CHANNEL = defineMessages(
  {
    all: "All channels",
    blog: "Blog",
    linkedin: "LinkedIn",
    facebook: "Facebook",
    instagram: "Instagram",
    tiktok: "TikTok",
    email: "Email",
    landing_page: "Landing Page",
    ads: "Ads",
  },
  {
    all: "Mọi kênh",
    blog: "Blog",
    linkedin: "LinkedIn",
    facebook: "Facebook",
    instagram: "Instagram",
    tiktok: "TikTok",
    email: "Email",
    landing_page: "Trang đích",
    ads: "Quảng cáo",
  },
);
