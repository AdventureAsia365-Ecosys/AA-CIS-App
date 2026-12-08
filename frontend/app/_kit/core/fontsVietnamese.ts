// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
// app/_kit/core/fontsVietnamese.ts
// S308 (AA-1231, merged into the visual refresh v2): Poppins has no Vietnamese subset, so the letters with stacked
// diacritics (ạ ầ ể ố ự …, U+1EA0 to U+1EF9) fell back to a system font. Be Vietnam Pro follows Poppins in the sans stack
// (tokens.css --aa-font-sans, brand.ts FONT_SANS). In next/font, `subsets` only picks what is preloaded: every subset
// face is still declared, each with its unicode-range, and the browser fetches a face only when the page has a
// character in that range. So a Latin letter is drawn by Poppins (first in the stack), and Be Vietnam Pro is fetched
// only for what Poppins lacks: the precomposed U+1EA0 to U+1EF9 letters (ă đ ơ ư come from Poppins latin-ext) and the
// combining marks of decomposed (NFD) text, U+0300 / 0301 / 0303 / 0309 / 0323, which then sit on a Poppins base letter
// (a mixed cluster, only when text arrives decomposed). `preload: false`: an English page never asks for it.
//
// A module of its own, next to fonts.ts, so KIT_FONT_CLASS and the next/font loaders fonts.ts imports stay unchanged
// for the apps that have not adopted the face yet (a vitest stub of next/font/google that lacks Be_Vietnam_Pro keeps
// working). An app layout adopts it by adding the class next to KIT_FONT_CLASS:
//
//   import { KIT_FONT_CLASS } from "@/app/_kit/core/fonts";
//   import { KIT_VIETNAMESE_FONT_CLASS } from "@/app/_kit/core/fontsVietnamese";
//   <html lang="en" className={`${KIT_FONT_CLASS} ${KIT_VIETNAMESE_FONT_CLASS}`}>
import { Be_Vietnam_Pro } from "next/font/google";

const beVietnamPro = Be_Vietnam_Pro({
  subsets: ["vietnamese"],
  weight: ["400", "500", "600", "700"],
  display: "swap",
  preload: false,
  variable: "--font-be-vietnam-pro",
});

/** The class name that defines --font-be-vietnam-pro; put it on <html> next to KIT_FONT_CLASS. */
export const KIT_VIETNAMESE_FONT_CLASS = beVietnamPro.variable;
