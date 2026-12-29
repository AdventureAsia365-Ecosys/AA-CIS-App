// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
// app/_kit/core/kitGalleryPicker.messages.ts
// Demo text of the gallery's tour picker (KitGalleryPicker.tsx), English and Vietnamese. Invented examples only.

import { defineMessages } from "./i18n";

export const GALLERY_PICKER_MESSAGES = defineMessages(
  {
    entry: "Tour picker",
    listEntry: "List of tours",
    listLabel: "Tours of the batch",
    listDisabled: "Tours of a published item",
    label: "Tour",
    hint: "Try \"lan\". \"offline\" shows a failed search.",
    placeholder: "Name of the tour",
    picked: "Picked tour",
    error: "Tour to replace",
    errorText: "Choose a tour.",
    disabled: "Tour of a closed proposal",
    chosen: (id: string) => `Chosen: ${id}`,
    nothing: "nothing",
    openDrawer: "Open in a drawer",
    drawerTitle: "Add a tour",
    country: "Velmora",
    days: (n: number) => `${n} days`,
    price: "Agency price",
    noPrice: "No agency price",
    supplier: "Lotus Boats",
  },
  {
    entry: "Chọn tour",
    listEntry: "Danh sách tour",
    listLabel: "Tour của lô",
    listDisabled: "Tour của mục đã xuất bản",
    label: "Tour",
    hint: "Thử \"lan\". \"offline\" cho thấy lần tìm bị lỗi.",
    placeholder: "Tên tour",
    picked: "Tour đã chọn",
    error: "Tour cần thay",
    errorText: "Hãy chọn một tour.",
    disabled: "Tour của đề xuất đã đóng",
    chosen: (id: string) => `Đã chọn: ${id}`,
    nothing: "chưa có",
    openDrawer: "Mở trong ngăn kéo",
    drawerTitle: "Thêm tour",
    country: "Velmora",
    days: (n: number) => `${n} ngày`,
    price: "Giá đại lý",
    noPrice: "Chưa có giá đại lý",
    supplier: "Lotus Boats",
  },
);
