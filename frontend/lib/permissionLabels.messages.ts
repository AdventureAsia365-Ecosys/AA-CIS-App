// lib/permissionLabels.messages.ts — AA-1311: the CIS staff permissions (backend api/core/staff_authz.py CAPABILITIES) and
// their areas in plain words, English and Vietnamese (read through lib/permissionLabels.ts). The order here is the order
// of the matrix on Platform › Roles & permissions. A permission without a line shows its code, and
// tests/unit/test_aa1311_permission_labels.py fails until it has one.

import { defineMessages } from "../app/_kit/core/i18n.ts";

export const PERMISSIONS = defineMessages(
  {
    // content
    "content.read": "See tours and their content",
    "content.write": "Upload tours and run rewrites",
    "review.act": "Decide items in the Review Queue",
    "content.publish": "Publish a tour version",
    "master.admin": "Turn a Master tour on or off, or move it to trash",
    "wave.run": "Run rewrite waves",
    "catalog.read": "See atoms and routes",
    "atoms.write": "Build and edit atoms",
    "quality.write": "Fix, label and release checked content",
    "reference_price.read": "See reference prices",
    "reference_price.write": "Enter reference prices",
    "content.settings.write": "Change content checks, brand and SEO settings",
    // places
    "photos.write": "Assign a photo or a folder",
    "photos.bulk": "Run photo jobs for many tours",
    "places.read": "See places and place cards",
    "place_cards.review": "Approve or reject a place card",
    // tenants
    "tenant.read": "See every tenant",
    "tenant.write": "Create, change and close tenants",
    "tenant.assign": "Choose who looks after a tenant",
    "tenant.book.read": "See own tenants",
    "tenant.book.account.read": "See plan, usage and cost of own tenants",
    "tenant.book.write": "Change own tenants, except billing",
    "tenant.member.write": "Invite, change and remove tenant members",
    "tenant.member.resend": "Send a member invitation again",
    "tenant.view_as": "Open a tenant's view, read-only",
    "tenant_content.read": "Read the content of every tenant",
    "tenant_content.book.read": "Read the content of own tenants",
    "a4.unpublish": "Take tenant content offline",
    // money
    "billing.read": "See plans and billing of every tenant",
    "billing.write": "Change a plan, suspend or resume a tenant",
    "spend.read": "See AI and cloud spend",
    "spend.write": "Change budgets and record credits and bills",
    // ai
    "ai.admin": "Choose AI models and their routes",
    "lab.read": "See Writing Lab results",
    "lab.tenant_text.read": "Read tenant text in Writing Lab (each read is logged)",
    // platform
    "staff.read": "See staff, roles and platform pages",
    "staff.write": "Add staff and change their access (platform owners)",
    "staff.add_lock": "Add staff, lock or unlock ordinary accounts, lock an administrator (platform owners and the business owner)",
    "staff.view_as_role": "View the admin as a lower role (platform owners)",
    "audit.read": "Read the audit log",
    "alerts.write": "Change who gets alerts",
    "ops.read": "See jobs and system health",
    "ops.write": "Cancel or retry jobs and handle incidents",
    "settings.write": "Propose a new setting value",
    "settings.approve": "Approve or reject a setting change",
    "compliance.read": "See compliance readiness",
    "compliance.write": "Refresh compliance evidence and handle exceptions",
    // everyone
    "notifications.read": "See own notifications",
    "docs.read": "Read the documentation",
    "learn.preview": "Preview draft lessons",
  },
  {
    // content
    "content.read": "Xem tour và nội dung tour",
    "content.write": "Tải tour lên và chạy viết lại",
    "review.act": "Xử lý mục trong Hàng đợi duyệt",
    "content.publish": "Đăng một phiên bản tour",
    "master.admin": "Bật, tắt tour Master hoặc chuyển vào thùng rác",
    "wave.run": "Chạy các đợt viết lại",
    "catalog.read": "Xem atom và tuyến",
    "atoms.write": "Tạo và sửa atom",
    "quality.write": "Sửa, gắn nhãn và mở lại nội dung đã kiểm",
    "reference_price.read": "Xem giá tham khảo",
    "reference_price.write": "Nhập giá tham khảo",
    "content.settings.write": "Đổi cài đặt kiểm nội dung, thương hiệu và SEO",
    // places
    "photos.write": "Gán ảnh hoặc thư mục ảnh",
    "photos.bulk": "Chạy việc xử lý ảnh hàng loạt",
    "places.read": "Xem địa điểm và thẻ địa điểm",
    "place_cards.review": "Duyệt hoặc từ chối thẻ địa điểm",
    // tenants
    "tenant.read": "Xem mọi tenant",
    "tenant.write": "Tạo, đổi và đóng tenant",
    "tenant.assign": "Chọn người phụ trách tenant",
    "tenant.book.read": "Xem tenant mình phụ trách",
    "tenant.book.account.read": "Xem gói, mức dùng và chi phí của tenant mình phụ trách",
    "tenant.book.write": "Đổi tenant mình phụ trách, trừ thanh toán",
    "tenant.member.write": "Mời, đổi vai trò và xoá thành viên tenant",
    "tenant.member.resend": "Gửi lại lời mời thành viên",
    "tenant.view_as": "Mở góc nhìn của tenant, chỉ xem",
    "tenant_content.read": "Đọc nội dung của mọi tenant",
    "tenant_content.book.read": "Đọc nội dung của tenant mình phụ trách",
    "a4.unpublish": "Gỡ nội dung tenant đã đăng",
    // money
    "billing.read": "Xem gói và thanh toán của mọi tenant",
    "billing.write": "Đổi gói, tạm dừng hoặc mở lại tenant",
    "spend.read": "Xem chi phí AI và hạ tầng",
    "spend.write": "Đổi ngân sách, ghi nhận tín dụng và hoá đơn",
    // ai
    "ai.admin": "Chọn mô hình AI và đường gọi",
    "lab.read": "Xem kết quả Writing Lab",
    "lab.tenant_text.read": "Đọc nội dung tenant trong Writing Lab (mỗi lần đọc đều ghi nhật ký)",
    // platform
    "staff.read": "Xem nhân sự, vai trò và các trang nền tảng",
    "staff.write": "Thêm nhân sự và đổi quyền truy cập (chủ sở hữu nền tảng)",
    "staff.add_lock": "Thêm nhân sự, khoá hoặc mở khoá tài khoản thông thường, khoá quản trị viên (chủ sở hữu nền tảng và chủ doanh nghiệp)",
    "staff.view_as_role": "Xem trang quản trị theo vai trò thấp hơn (chủ sở hữu nền tảng)",
    "audit.read": "Đọc nhật ký kiểm tra",
    "alerts.write": "Đổi người nhận cảnh báo",
    "ops.read": "Xem công việc nền và tình trạng hệ thống",
    "ops.write": "Huỷ, chạy lại công việc nền và xử lý sự cố",
    "settings.write": "Đề xuất giá trị cài đặt mới",
    "settings.approve": "Duyệt hoặc từ chối thay đổi cài đặt",
    "compliance.read": "Xem mức sẵn sàng tuân thủ",
    "compliance.write": "Cập nhật bằng chứng tuân thủ và xử lý ngoại lệ",
    // everyone
    "notifications.read": "Xem thông báo của mình",
    "docs.read": "Đọc tài liệu",
    "learn.preview": "Xem trước bài học nháp",
  },
);

export const PERMISSION_AREAS = defineMessages(
  {
    content: "Tour content",
    places: "Photos and places",
    tenants: "Tenants",
    money: "Billing and spend",
    ai: "AI and Writing Lab",
    platform: "Staff and platform",
    everyone: "Notifications and learning",
    other: "Other",
  },
  {
    content: "Nội dung tour",
    places: "Ảnh và địa điểm",
    tenants: "Tenant",
    money: "Thanh toán và chi phí",
    ai: "AI và Writing Lab",
    platform: "Nhân sự và nền tảng",
    everyone: "Thông báo và học tập",
    other: "Khác",
  },
);
