// app/layout.tsx
// AA-605: brand fonts (Fahkwang display, Poppins body, JetBrains Mono for IDs). AA-1199 (S300 audit Q15): self-hosted by
// next/font through the kit (app/_kit/core/fonts.ts: KIT_FONT_CLASS on <html> sets the --font-* variables tokens.css
// reads); no Google Fonts request at run time. globals.css sets the brand sans as the body default. S308 (AA-1231): the
// Vietnamese fallback face comes from app/_kit/core/fontsVietnamese.ts (KIT_VIETNAMESE_FONT_CLASS), next to it.

import type { Metadata } from "next";
import { headers } from "next/headers";
import "./globals.css";
import { KIT_FONT_CLASS } from "./_kit/core/fonts";
import { KIT_VIETNAMESE_FONT_CLASS } from "./_kit/core/fontsVietnamese";
import { Providers } from "./_kit/core/Providers";
import { WebVitalsReporter } from "./_kit/core/WebVitalsReporter";
import { themeStore } from "./_kit/theme";
import { densityStore } from "./_kit/density";
import { langStore } from "./_kit/i18n";
import { NONCE_HEADER } from "@/lib/securityHeaders";
import { PRODUCT_NAME } from "../lib/productName";

export const metadata: Metadata = {
  // The admin shell names each tab "<page> · <section> · CIS admin" (kit ShellFrame appName, AA-1199); this is the
  // name of pages outside it (sign-in).
  title: PRODUCT_NAME,
  description: "Adventure Asia Content Intelligence System",
};

// AA-1111 (S284): the CSP allows a script only with this request's nonce (proxy.ts); reading the request headers also
// renders every page per request, so no prerendered page is served with an inline script the policy would refuse.
export default async function RootLayout({ children }: { children: React.ReactNode }) {
  const nonce = (await headers()).get(NONCE_HEADER) ?? undefined;
  return (
    // The head scripts set data-theme / data-sidebar / data-density / lang before paint, so <html> attributes may differ from the
    // server HTML on purpose.
    <html lang="en" data-theme="light" className={`${KIT_FONT_CLASS} ${KIT_VIETNAMESE_FONT_CLASS}`} suppressHydrationWarning>
      <head>
        {/* AA-601 part B — theme restore (runs before paint, no wrong-theme flash).
            localStorage.cis_theme holds the CHOICE: 'light' | 'dark' | (absent === system).
            For 'system' we resolve via prefers-color-scheme; an explicit choice wins. The RESOLVED
            value ('light'|'dark') is written to <html data-theme>, which drives the --aa-* vars. The script is the
            kit core's (app/_kit/core/theme.ts createThemeStore, AA-994 S1a) for the CIS key (app/_kit/theme.ts). */}
        <script nonce={nonce} dangerouslySetInnerHTML={{ __html: themeStore.restoreScript }} />

        {/* AA-994 — UI language restore: <html lang> from the `cis_lang` cookie (absent === English) before paint.
            The kit core's script (app/_kit/core/i18n.ts createLangStore) for the CIS cookie (app/_kit/i18n.ts). */}
        <script nonce={nonce} dangerouslySetInnerHTML={{ __html: langStore.restoreScript }} />

        {/* AA-752 — sidebar collapsed-state restore (runs before paint, no wrong-width flash).
            localStorage.cis_sidebar === 'collapsed' means the rail is collapsed; absent === expanded.
            Written to <html data-sidebar>, matching app/_kit/core/sidebarStore.ts. */}
        <script nonce={nonce} dangerouslySetInnerHTML={{ __html: `
          (function() {
            try {
              var s = localStorage.getItem('cis_sidebar');
              document.documentElement.setAttribute('data-sidebar', s === 'collapsed' ? 'collapsed' : 'expanded');
            } catch (e) {
              document.documentElement.setAttribute('data-sidebar', 'expanded');
            }
          })();
        `}} />

        {/* AA-1295 — table density restore: <html data-density> from localStorage.cis_density, before paint. Its argument
            is the app's default ("comfortable" when none is given). */}
        <script nonce={nonce} dangerouslySetInnerHTML={{ __html: densityStore.restoreScript() }} />
      </head>
      <body style={{ margin: 0 }}>
        {/* AA-662: app-wide react-query provider (client entry point) around all routes. */}
        <Providers>{children}</Providers>
        {/* AA-1201: Web Vitals of each page view to the CIS ingest through this app's own server route
            (app/api/web-vitals/route.ts); shown on Platform › Web Vitals. */}
        <WebVitalsReporter endpoint="/api/web-vitals" />
      </body>
    </html>
  );
}
