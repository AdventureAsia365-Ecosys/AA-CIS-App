// app/admin/photos/NoPhotosYet.tsx — AA-1414: an empty photo list says why. A country without any photo is not a search
// that found nothing: photos come from the Drive folders under Content › Photos › Sources, so it links there. Used by the
// Tours tab of Photos and by the photo picker of a hand-made tour.

import Link from "next/link";
import { Callout, K, useT } from "../../_kit";
import { CV } from "./CoveragePanel.messages";

export function NoPhotosYet({ country }: { country: string }) {
  const t = useT(CV);
  return (
    <Callout tone="info" title={t("noneYet", country)} testId="no-photos-yet">
      {t("noneYetHint")}{" "}
      <Link href="/admin/photos?tab=sources" style={{ color: K.accentDeep, textDecoration: "underline" }}>{t("openSources")}</Link>
    </Callout>
  );
}
