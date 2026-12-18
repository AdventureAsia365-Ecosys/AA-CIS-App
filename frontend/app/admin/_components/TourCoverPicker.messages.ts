// app/admin/_components/TourCoverPicker.messages.ts — AA-1435: the "Set as cover" picker (TourCoverPicker.tsx), English
// and Vietnamese.

import { defineMessages } from "../../_kit/core/i18n";

export const COVER_MSG = defineMessages(
  {
    title: "Cover photo",
    hint: "The cover travellers see on TripPlanner, agency catalogues and Booking. Choose one of the tour's photos; the automatic photo refill keeps your choice.",
    handMade: "A hand-made tour takes its cover from its facts: choose it in the Facts tab.",
    noPhotos: "This tour has no matched photo yet.",
    chosen: "Chosen by staff",
    automatic: "Automatic (first photo by file name)",
    none: "No cover yet",
    current: "Cover now",
    setCover: "Set as cover",
    isCover: "Cover",
    noFile: "No picture file yet",
    countryCover: "Country cover: change it in the photo import sheet",
    useAutomatic: "Use the automatic cover",
    saved: "Cover set. TripPlanner and agency pages show it within a few minutes.",
    cleared: "Choice removed: the automatic cover shows again.",
    undo: "Undo",
    undone: "Cover restored",
    readOnly: "Only staff who may change photos can choose the cover.",
    photoAlt: (name: string) => `Photo ${name}`,
  },
  {
    title: "Ảnh bìa",
    hint: "Ảnh bìa khách thấy trên TripPlanner, danh mục của đại lý và Booking. Chọn một ảnh của tour; lần tự bổ sung ảnh giữ nguyên lựa chọn của bạn.",
    handMade: "Tour tạo tay lấy ảnh bìa từ dữ kiện của nó: chọn ở tab Facts.",
    noPhotos: "Tour này chưa có ảnh nào được khớp.",
    chosen: "Do nhân viên chọn",
    automatic: "Tự động (ảnh đầu tiên theo tên tệp)",
    none: "Chưa có ảnh bìa",
    current: "Ảnh bìa hiện tại",
    setCover: "Đặt làm ảnh bìa",
    isCover: "Ảnh bìa",
    noFile: "Chưa có tệp ảnh",
    countryCover: "Ảnh bìa của nước: đổi trong bảng nhập ảnh",
    useAutomatic: "Dùng ảnh bìa tự động",
    saved: "Đã đặt ảnh bìa. TripPlanner và trang của đại lý hiện ảnh này sau vài phút.",
    cleared: "Đã bỏ lựa chọn: ảnh bìa tự động hiện lại.",
    undo: "Hoàn tác",
    undone: "Đã khôi phục ảnh bìa",
    readOnly: "Chỉ nhân viên được sửa ảnh mới chọn được ảnh bìa.",
    photoAlt: (name: string) => `Ảnh ${name}`,
  },
);
