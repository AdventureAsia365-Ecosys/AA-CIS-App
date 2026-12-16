// app/admin/photos/PhotoThumbs.tsx — the row of small sample photos of a folder, tour or photo label (Content › Photos:
// Tours, Folders, Review). `label` names the photos for a screen reader where the picture itself is what a person decides
// on (Review); without it they are decoration next to the name.

import { K, SPACE, TYPE, useT } from "../../_kit";
import { PH } from "./messages";

export function Thumbs({ urls, h = 56, label }: { urls: string[]; h?: number; label?: string }) {
  const t = useT(PH);
  if (!urls.length) return <span style={{ fontSize: TYPE.caption, color: K.muted }}>{t("noPhoto")}</span>;
  return (
    <div style={{ display: "flex", gap: SPACE.xs, flexWrap: "wrap" }}>
      {urls.map((u, i) => (
        // eslint-disable-next-line @next/next/no-img-element -- public redirect URL, small thumbnails
        <img key={u} src={u} alt={label ? t("photoOf", i + 1, label) : ""} loading="lazy"
          style={{ width: h * 1.4, height: h, objectFit: "cover", borderRadius: 6, background: K.line2 }} />
      ))}
    </div>
  );
}
