// app/not-found.tsx
// S300 UI audit P2-06 — the CIS 404: the kit PageNotFound (an h1, one sentence, the start page). It renders outside the
// admin shell (an unknown address matches no admin route), so its client part (NotFoundView.tsx) wraps the kit
// I18nProvider itself: the page reads the `cis_lang` choice like the shell does.
import { NotFoundView } from "./NotFoundView";
import { PRODUCT_NAME } from "../lib/productName";

export const metadata = { title: `Page not found · ${PRODUCT_NAME}` };

export default function NotFound() {
  return <NotFoundView />;
}
