// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
// app/_kit/core/fonts.ts
// AA-1199 (S300 audit Q15) — the brand fonts, self-hosted with next/font: Fahkwang (titles, big numbers), Poppins (UI
// and body) and JetBrains Mono (ids, codes), the families of brand.ts. next/font downloads them at build time and
// serves them from the app's own origin (/_next/static/media), so no page asks fonts.googleapis.com or
// fonts.gstatic.com at run time and those hosts leave the CSP.
//
// Each family sets its CSS variable (--font-fahkwang, --font-poppins, --font-jetbrains-mono), which tokens.css already
// reads (`--aa-font-sans: var(--font-poppins, "Poppins"), …`), and so do FONT_SANS / FONT_DISPLAY / FONT_MONO of
// brand.ts. An app layout puts the variables on <html>:
//
//   import { KIT_FONT_CLASS } from "@/app/_kit/core/fonts";        // Booking: "@/ui/core/fonts"
//   <html lang="en" className={KIT_FONT_CLASS}>
//
// S308 (AA-1231, merged into the visual refresh v2): Poppins has no Vietnamese subset, so the letters with stacked
// diacritics (ạ ầ ể ố ự …, U+1EA0 to U+1EF9) fell back to a system font. Be Vietnam Pro follows Poppins in the sans stack
// (tokens.css --aa-font-sans, brand.ts FONT_SANS). In next/font, `subsets` only picks what is preloaded: every subset
// face is still declared, each with its unicode-range, and the browser fetches a face only when the page has a
// character in that range. So a Latin letter is drawn by Poppins (first in the stack), and Be Vietnam Pro is fetched
// only for what Poppins lacks: the precomposed U+1EA0 to U+1EF9 letters (ă đ ơ ư come from Poppins latin-ext) and the
// combining marks of decomposed (NFD) text, U+0300 / 0301 / 0303 / 0309 / 0323, which then sit on a Poppins base letter
// (a mixed cluster, only when text arrives decomposed). `preload: false`: an English page never asks for it.
//
// A face an app alone uses (Booking's Satisfy script face, TripPlanner's own set) stays in that app.
import { Be_Vietnam_Pro, Fahkwang, JetBrains_Mono, Poppins } from "next/font/google";

const poppins = Poppins({
  subsets: ["latin", "latin-ext"],
  weight: ["400", "500", "600", "700"],
  display: "swap",
  variable: "--font-poppins",
});

const beVietnamPro = Be_Vietnam_Pro({
  subsets: ["vietnamese"],
  weight: ["400", "500", "600", "700"],
  display: "swap",
  preload: false,
  variable: "--font-be-vietnam-pro",
});

const fahkwang = Fahkwang({
  subsets: ["latin", "latin-ext", "vietnamese"],
  weight: ["500", "600", "700"],
  display: "swap",
  variable: "--font-fahkwang",
});

const jetbrainsMono = JetBrains_Mono({
  subsets: ["latin", "latin-ext", "vietnamese"],
  weight: ["400", "500"],
  display: "swap",
  variable: "--font-jetbrains-mono",
});

/** The class names that define the font variables; put them on <html>. */
export const KIT_FONT_CLASS = [poppins.variable, beVietnamPro.variable, fahkwang.variable, jetbrainsMono.variable].join(" ");
