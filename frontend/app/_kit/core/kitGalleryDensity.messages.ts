// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
// app/_kit/core/kitGalleryDensity.messages.ts
// The demo text of the gallery entry "density" (core/KitGalleryDensity.tsx), English and Vietnamese.

import { defineMessages } from "./i18n";

export const GALLERY_DENSITY_MESSAGES = defineMessages(
  {
    title: "Table density",
    hint: "The switch changes this box only. In an app it changes every table without its own padding.",
    follows: "Follows the density",
    fixed: "Keeps its own padding (compact)",
  },
  {
    title: "Độ dày của bảng",
    hint: "Nút này chỉ đổi khung bên dưới. Trong ứng dụng, nó đổi mọi bảng không tự đặt khoảng cách.",
    follows: "Theo độ dày đã chọn",
    fixed: "Giữ khoảng cách riêng (gọn)",
  },
);
