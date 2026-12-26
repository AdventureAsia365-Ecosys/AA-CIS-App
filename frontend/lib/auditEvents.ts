// lib/auditEvents.ts — AA-1311: Platform › Audit log reads as events. The event keys of acp_shared.audit_log in plain
// words (English and Vietnamese), the areas of the filter, and the admin page of the object a row is about. Pure, so the
// node tests import it. A key that is not listed here shows as its raw key (eventLabel answers null): a new event of the
// backend needs a line here to read well, never to be readable.

/** The raw request rows the staff-audit middleware writes (api/services/platform_audit.py REQUEST_ACTIONS): the
 *  default "Changes" view leaves them out on the server. */
export const REQUEST_ACTIONS: readonly string[] = ["staff.request", "machine.request"];

const EVENTS: Record<string, readonly [en: string, vi: string]> = {
  "staff.request": ["Request from a staff page", "Yêu cầu từ trang nhân sự"],
  "machine.request": ["Request from a machine", "Yêu cầu từ máy"],
  // staff accounts
  "staff.created": ["Staff account created", "Đã tạo tài khoản nhân sự"],
  "staff.disabled": ["Staff account disabled", "Đã khoá tài khoản nhân sự"],
  "staff.enabled": ["Staff account enabled", "Đã mở lại tài khoản nhân sự"],
  "staff.roles_changed": ["Staff roles changed", "Đã đổi vai trò nhân sự"],
  "staff.signed_out": ["Staff member signed out everywhere", "Đã đăng xuất nhân sự khỏi mọi nơi"],
  "staff.invite_requested": ["Staff invitation requested", "Đã yêu cầu lời mời nhân sự"],
  "staff.invite_sent": ["Staff invitation sent", "Đã gửi lời mời nhân sự"],
  "staff.invite_not_sent": ["Staff invitation not sent", "Chưa gửi được lời mời nhân sự"],
  "staff.cognito_pending": ["Sign-in account waiting to be updated", "Tài khoản đăng nhập đang chờ cập nhật"],
  "staff.cognito_synced": ["Sign-in account updated", "Đã cập nhật tài khoản đăng nhập"],
  "staff.role_created": ["Staff role created", "Đã tạo vai trò nhân sự"],
  "staff.role_updated": ["Staff role changed", "Đã sửa vai trò nhân sự"],
  "staff.preset_created": ["Role preset created", "Đã tạo mẫu vai trò"],
  "staff.preset_updated": ["Role preset changed", "Đã sửa mẫu vai trò"],
  "staff.business_owner_changed": ["Business owner changed", "Đã đổi chủ doanh nghiệp"],
  "staff.security.reset_by_admin": ["Staff sign-in reset by an administrator", "Quản trị viên đã đặt lại đăng nhập"],
  "staff.security.notice_sent": ["Security notice sent", "Đã gửi thông báo bảo mật"],
  "staff.security.notice_not_sent": ["Security notice not sent", "Chưa gửi được thông báo bảo mật"],
  "staff.view_as_started": ["View as a staff role started", "Bắt đầu xem dưới vai trò nhân sự"],
  "staff.view_as_ended": ["View as a staff role ended", "Kết thúc xem dưới vai trò nhân sự"],
  "admin_user.email_linked": ["Staff e-mail linked to a sign-in", "Đã nối e-mail nhân sự với đăng nhập"],
  "admin_user.owner_granted": ["Owner role granted", "Đã cấp vai trò chủ sở hữu"],
  // tenants
  "agency.onboard": ["Tenant created", "Đã tạo tenant"],
  "agency.offboard": ["Tenant offboarded", "Đã dừng tenant"],
  "tenant.status_changed": ["Tenant suspended or reactivated", "Đã tạm dừng hoặc mở lại tenant"],
  "tenant.restored": ["Tenant restored", "Đã khôi phục tenant"],
  "tenant.plan_changed": ["Tenant plan changed", "Đã đổi gói của tenant"],
  "tenant.subscription_changed": ["Tenant subscription changed", "Đã đổi thuê bao của tenant"],
  "tenant.subscription_terms_set": ["Subscription terms set", "Đã đặt điều khoản thuê bao"],
  "tenant.billing_details_set": ["Billing details changed", "Đã đổi thông tin thanh toán"],
  "tenant.pilot_ended": ["Tenant pilot ended", "Đã kết thúc giai đoạn dùng thử"],
  "tenant.rate_limit_changed": ["Request limit changed", "Đã đổi giới hạn yêu cầu"],
  "tenant.daily_publish_limit_changed": ["Daily publish limit changed", "Đã đổi giới hạn đăng mỗi ngày"],
  "tenant.key_rotated": ["Tenant API key replaced", "Đã thay API key của tenant"],
  "tenant.brand_updated": ["Tenant brand voice changed", "Đã đổi giọng thương hiệu"],
  "tenant.config_updated": ["Tenant settings changed", "Đã đổi cài đặt của tenant"],
  "tenant.entitlement_override_set": ["Feature exception set", "Đã đặt ngoại lệ tính năng"],
  "tenant.entitlement_override_removed": ["Feature exception removed", "Đã bỏ ngoại lệ tính năng"],
  "tenant.addon_requested": ["Add-on requested", "Đã yêu cầu tiện ích thêm"],
  "tenant.addon_request_approved": ["Add-on request approved", "Đã duyệt yêu cầu tiện ích"],
  "tenant.addon_request_declined": ["Add-on request declined", "Đã từ chối yêu cầu tiện ích"],
  "tenant.member_invited": ["Tenant member invited", "Đã mời thành viên"],
  "tenant.member_activated": ["Tenant member joined", "Thành viên đã tham gia"],
  "tenant.member_removed": ["Tenant member removed", "Đã gỡ thành viên"],
  "tenant.member_role_changed": ["Tenant member role changed", "Đã đổi vai trò thành viên"],
  "tenant.assignment_set": ["Staff member assigned to a tenant", "Đã phân công nhân sự cho tenant"],
  "tenant.assignment_removed": ["Staff member unassigned from a tenant", "Đã bỏ phân công nhân sự"],
  "tenant.crm_onboarded": ["Tenant set up in the partner CRM", "Đã thiết lập tenant trong CRM đại lý"],
  "tenant.view_as_started": ["View as tenant started", "Bắt đầu xem dưới quyền tenant"],
  "tenant.view_as_request": ["Page opened while viewing as a tenant", "Đã mở trang khi xem dưới quyền tenant"],
  "tenant.view_as_ended": ["View as tenant ended", "Kết thúc xem dưới quyền tenant"],
  "tenant.tripplanner_appearance_changed": ["Trip planner site look changed", "Đã đổi giao diện trang trip planner"],
  "tenant.tripplanner_lead_route_changed": ["Trip planner enquiry route changed", "Đã đổi nơi nhận yêu cầu"],
  "tenant.tripplanner_domain_added": ["Trip planner domain added", "Đã thêm tên miền trip planner"],
  "tenant.tripplanner_domain_removed": ["Trip planner domain removed", "Đã gỡ tên miền trip planner"],
  "tenant.tripplanner_domain_retried": ["Trip planner domain check retried", "Đã kiểm tra lại tên miền trip planner"],
  "tenant.tour_retirement_settings_changed": ["Tour retirement setting changed", "Đã đổi cài đặt ngừng tour"],
  "tenant.restore_drill": ["Tenant backup restore tested", "Đã thử khôi phục bản sao lưu"],
  "tenant.erasure_approved": ["Tenant erasure approved", "Đã duyệt xoá dữ liệu tenant"],
  "tenant.erasure_drill": ["Tenant erasure drill started", "Bắt đầu diễn tập xoá dữ liệu"],
  "tenant.erasure_round": ["Tenant erasure dry run started", "Bắt đầu chạy thử xoá dữ liệu"],
  "tenant.erasure_stopped": ["Tenant erasure stopped", "Đã dừng xoá dữ liệu tenant"],
  "tenant.erasure_done": ["Tenant erasure finished", "Đã xoá xong dữ liệu tenant"],
  "tenant.erased": ["Tenant data erased", "Đã xoá dữ liệu tenant"],
  "tenant.login": ["Tenant signed in", "Tenant đã đăng nhập"],
  "integration.disconnected": ["Channel disconnected", "Đã ngắt kết nối kênh"],
  // settings, spend, alerts
  "settings.value_proposed": ["Setting change proposed", "Đã đề xuất đổi cài đặt"],
  "settings.value_approved": ["Setting change approved", "Đã duyệt đổi cài đặt"],
  "settings.value_rejected": ["Setting change rejected", "Đã từ chối đổi cài đặt"],
  "spend_budget.updated": ["Spend budget changed", "Đã đổi ngân sách chi tiêu"],
  "spend_budget.deleted": ["Spend budget deleted", "Đã xoá ngân sách chi tiêu"],
  "provider_credit.entry_added": ["Provider credit added", "Đã thêm tín dụng nhà cung cấp"],
  "provider_credit.entry_deleted": ["Provider credit deleted", "Đã xoá tín dụng nhà cung cấp"],
  "aws_bill.invoice_proposed": ["AWS invoice proposed", "Đã đề xuất hoá đơn AWS"],
  "aws_bill.invoice_approved": ["AWS invoice approved", "Đã duyệt hoá đơn AWS"],
  "aws_bill.close": ["AWS bill month closed", "Đã chốt tháng hoá đơn AWS"],
  "alert_recipient.added": ["Alert recipient added", "Đã thêm người nhận cảnh báo"],
  "alert_recipient.removed": ["Alert recipient removed", "Đã gỡ người nhận cảnh báo"],
  "alert_recipient.confirmation_sent": ["Alert confirmation sent again", "Đã gửi lại thư xác nhận cảnh báo"],
  "alert_recipient.reconciled": ["Alert recipient status updated", "Đã cập nhật trạng thái người nhận"],
  "alert_recipient.test_queued": ["Test alert e-mail queued", "Đã xếp hàng e-mail cảnh báo thử"],
  "llm_batch.sent": ["AI batch sent", "Đã gửi lô AI"],
  "llm_batch.cancelled": ["AI batch cancelled", "Đã huỷ lô AI"],
  // tours and places
  "raw_tour.fields_edited": ["Tour details edited", "Đã sửa thông tin tour"],
  "raw_tour.manual_created": ["Tour created by hand", "Đã tạo tour thủ công"],
  "raw_tour.manual_facts_saved": ["Tour facts saved", "Đã lưu dữ kiện tour"],
  "raw_tour.facts_draft_saved": ["Tour facts draft saved", "Đã lưu nháp dữ kiện tour"],
  "raw_tour.facts_draft_published": ["Tour facts published", "Đã đăng dữ kiện tour"],
  "raw_tour.facts_draft_discarded": ["Tour facts draft discarded", "Đã bỏ nháp dữ kiện tour"],
  "raw_tour.sheet_draft_published": ["Sheet values published to a tour", "Đã đăng giá trị từ sheet vào tour"],
  "raw_tour.sheet_draft_discarded": ["Sheet values discarded", "Đã bỏ giá trị từ sheet"],
  "raw_tour.supplier_linked": ["Supplier linked to a tour", "Đã nối nhà cung cấp với tour"],
  "raw_tour.supplier_linked_by_match": ["Supplier matched to a tour", "Đã khớp nhà cung cấp với tour"],
  "tour.sku_changed": ["Tour code changed", "Đã đổi mã tour"],
  "tour.sku_backfilled": ["Tour code filled in", "Đã điền mã tour"],
  "tour.rewrite_triggered": ["Tour rewrite started", "Đã bắt đầu viết lại tour"],
  "tour_version.draft_saved": ["Tour text draft saved", "Đã lưu nháp nội dung tour"],
  "tour_version.draft_discarded": ["Tour text draft discarded", "Đã bỏ nháp nội dung tour"],
  "tour_version.sent_for_approval": ["Tour text sent for approval", "Đã gửi nội dung tour chờ duyệt"],
  "tour_version.send_withdrawn": ["Tour text approval request withdrawn", "Đã rút yêu cầu duyệt nội dung tour"],
  "tour_version.published": ["Tour text published", "Đã đăng nội dung tour"],
  "tour_version.unlocked": ["Tour text unlocked", "Đã mở khoá nội dung tour"],
  "reference_price.saved": ["Reference price saved", "Đã lưu giá tham khảo"],
  "reference_price.confirmed": ["Reference price confirmed", "Đã xác nhận giá tham khảo"],
  "reference_price.cleared": ["Reference price cleared", "Đã xoá giá tham khảo"],
  "reference_price.parsed": ["Reference prices read from source texts", "Đã đọc giá tham khảo từ nguồn"],
  "reference_price.imported": ["Reference prices imported", "Đã nhập giá tham khảo"],
  "place_card.status": ["Place card reviewed", "Đã duyệt thẻ địa điểm"],
  "place_card.merge": ["Place cards merged", "Đã gộp thẻ địa điểm"],
  "place_card.facts_edited": ["Place card facts edited", "Đã sửa dữ kiện thẻ địa điểm"],
  "photo_source.added": ["Photo source added", "Đã thêm nguồn ảnh"],
  "photo_source.changed": ["Photo source changed", "Đã sửa nguồn ảnh"],
  "photo_folder.decided": ["Photo folder matched", "Đã khớp thư mục ảnh"],
  "photo_place.decided": ["Photo label matched to a place", "Đã khớp nhãn ảnh với địa điểm"],
  "photo_tour_cover.chosen": ["Tour cover photo chosen", "Đã chọn ảnh bìa tour"],
  "photo_place_cover.chosen": ["Place cover photo chosen", "Đã chọn ảnh bìa địa điểm"],
  "fact.created": ["Fact added", "Đã thêm dữ kiện"],
  "fact.updated": ["Fact changed", "Đã sửa dữ kiện"],
  "fact.deleted": ["Fact deleted", "Đã xoá dữ kiện"],
  // review and content
  "review.assigned": ["Review assigned", "Đã giao việc duyệt"],
  "review.unassigned": ["Review unassigned", "Đã bỏ giao việc duyệt"],
  "review.decided": ["Review decided", "Đã quyết định duyệt"],
  "review.expired": ["Review expired", "Lượt duyệt đã hết hạn"],
  "review.reopened": ["Review reopened", "Đã mở lại lượt duyệt"],
  "review.policy_reworded": ["Policy sentence reworded", "Đã viết lại câu theo chính sách"],
  "review.policy_reword_undone": ["Policy rewording undone", "Đã hoàn tác viết lại theo chính sách"],
  "review.sentence_kept": ["Sentence kept as correct", "Đã giữ câu vì đúng"],
  "review.sentence_keep_undone": ["Kept sentence undone", "Đã hoàn tác giữ câu"],
  "review.sentence_marked_unsupported": ["Sentence marked as unsupported", "Đã đánh dấu câu không có nguồn"],
  "review.sentence_unsupported_undone": ["Unsupported mark undone", "Đã hoàn tác đánh dấu không có nguồn"],
  "review_queue.batch_approved": ["Reviews approved together", "Đã duyệt nhiều mục cùng lúc"],
  "content_piece.created": ["Content piece created", "Đã tạo bài viết"],
  "content_piece.finished": ["Content piece finished", "Đã viết xong bài"],
  "content_piece.edited": ["Content piece edited", "Đã sửa bài viết"],
  "content_piece.exported": ["Content piece downloaded", "Đã tải bài viết"],
  "content_piece.published": ["Content piece published", "Đã đăng bài viết"],
  "content_piece.published_anyway": ["Content piece published before its final check", "Đã đăng bài trước bước kiểm cuối"],
  "content_piece.unpublished": ["Content piece taken offline", "Đã gỡ bài viết"],
  "content_piece.moved_to_draft": ["Content piece moved to draft", "Đã chuyển bài về nháp"],
  "content_piece.put_back_online": ["Content piece put back online", "Đã đưa bài trở lại"],
  "content_piece.admin_sentence_cut": ["Sentence removed by staff", "Nhân sự đã xoá câu"],
  "content_piece.admin_sentence_edited": ["Sentence edited by staff", "Nhân sự đã sửa câu"],
  "content_piece.admin_sentence_rewritten": ["Suggested sentence accepted by staff", "Nhân sự đã nhận câu gợi ý"],
  "tenant_tour_version.approved": ["Tenant tour text approved", "Đã duyệt nội dung tour của tenant"],
  "tenant_tour_version.rejected": ["Tenant tour text rejected", "Đã từ chối nội dung tour của tenant"],
  "tenant_tour_version.edited": ["Tenant tour text edited", "Đã sửa nội dung tour của tenant"],
  "tenant_tour_version.edit_refused": ["Tenant tour text edit refused", "Đã từ chối lần sửa nội dung tour"],
  "tenant_tour_version.exported": ["Tenant tour text downloaded", "Đã tải nội dung tour của tenant"],
  "tenant_tour_version.admin_sentence_cut": ["Tour sentence removed by staff", "Nhân sự đã xoá câu trong tour"],
  "tenant_tour_version.admin_sentence_edited": ["Tour sentence edited by staff", "Nhân sự đã sửa câu trong tour"],
  "tenant_tour_version.admin_sentence_rewritten":
    ["Suggested tour sentence accepted by staff", "Nhân sự đã nhận câu gợi ý trong tour"],
  "slate.subject_picked": ["Topic picked", "Đã chọn chủ đề"],
  "write.started": ["Writing started", "Đã bắt đầu viết"],
  "aa_content.sent_draft_published": ["AA content draft published", "Đã đăng nháp nội dung AA"],
  "supply_content.sent_draft_published": ["Supplier text draft published", "Đã đăng nháp nội dung nhà cung cấp"],
  // compliance and writing memory
  "compliance.exception_proposed": ["Compliance exception proposed", "Đã đề xuất ngoại lệ tuân thủ"],
  "compliance.exception_approved": ["Compliance exception approved", "Đã duyệt ngoại lệ tuân thủ"],
  "compliance.exception_rejected": ["Compliance exception rejected", "Đã từ chối ngoại lệ tuân thủ"],
  "compliance.exception_revoked": ["Compliance exception ended", "Đã huỷ ngoại lệ tuân thủ"],
  "compliance.review_recorded": ["Compliance review recorded", "Đã ghi nhận đợt rà soát tuân thủ"],
  "content_compliance.released": ["Held content released", "Đã mở nội dung bị giữ"],
  "writing_memory.memory_switch": ["Writing memory switched on or off", "Đã bật hoặc tắt bộ nhớ viết"],
  "lab.tenant_text_read": ["Tenant text read in Writing Lab", "Đã đọc nội dung tenant trong Writing Lab"],
};

/** The words of an event key, or null when the page does not know it (the caller then shows the raw key). */
export function eventLabel(action: string | null, lang: "en" | "vi" = "en"): string | null {
  // Own keys only: the key comes from the data ("constructor" is not an event).
  if (!action || !Object.hasOwn(EVENTS, action)) return null;
  return EVENTS[action][lang === "vi" ? 1 : 0];
}

/** The area filter: a prefix of the event key (the API's `action` parameter). */
export const AREAS = [
  { value: "tenant.", key: "areaTenants" },
  { value: "staff.", key: "areaStaff" },
  { value: "settings.", key: "areaSettings" },
  { value: "raw_tour.", key: "areaTourDetails" },
  { value: "tour_version.", key: "areaTourText" },
  { value: "reference_price.", key: "areaPrices" },
  { value: "photo_", key: "areaPhotos" },
  { value: "place_card.", key: "areaPlaces" },
  { value: "review.", key: "areaReviews" },
  { value: "content_piece.", key: "areaPieces" },
  { value: "alert_recipient.", key: "areaRecipients" },
  { value: "compliance.", key: "areaCompliance" },
] as const;

const UUID = /^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i;

function settingHref(id: string): string {
  const key = id.split("@")[0]; // a tenant's value is "<key>@<tenant>"
  return `/admin/platform/settings?app=${encodeURIComponent(key.split(".")[0])}&key=${encodeURIComponent(key)}`;
}

function reviewHref(id: string): string | null {
  return UUID.test(id) ? `/admin/review/${id}` : null; // "batch:12" names no single review
}

const OBJECT_PAGES: Record<string, (id: string) => string | null> = {
  tenant: (id) => `/admin/tenants/${encodeURIComponent(id)}`,
  tour: (id) => `/admin/tours/${encodeURIComponent(id)}`,
  raw_tour: (id) => `/admin/tours/${encodeURIComponent(id)}`,
  tour_reference_price: (id) => `/admin/tours/${encodeURIComponent(id)}`,
  review_queue: reviewHref,
  admin_user: (id) => `/admin/platform/staff/${encodeURIComponent(id)}`,
  staff_tenant_assignment: (id) => `/admin/platform/staff/${encodeURIComponent(id)}`,
  setting: settingHref,
  alert_recipient: () => "/admin/platform/alerts?tab=recipients",
};

/** The admin page of the object a row is about, or null when it has none. A finished erasure or offboarding still links:
 *  the page itself says when the object is gone. */
export function objectHref(r: { resource_type: string | null; resource_id: string | null }): string | null {
  if (!r.resource_type || !r.resource_id || !Object.hasOwn(OBJECT_PAGES, r.resource_type)) return null;
  return OBJECT_PAGES[r.resource_type](r.resource_id);
}

/** "tenant_tour_version" → "tenant tour version". */
export function objectKind(type: string | null): string {
  return (type ?? "").replaceAll("_", " ").trim();
}
