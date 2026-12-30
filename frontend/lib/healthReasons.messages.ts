// lib/healthReasons.messages.ts — AA-1300: why an app has its health status, one message per code of the backend
// (api/services/health_reasons.py REASONS) in English and Vietnamese. lib/healthReasons.ts picks them;
// lib/healthReasons.test.mjs and tests/unit/test_aa1300_health_reasons.py fail when a code has no message.
// Also the words of a readiness answer (`ready.status`, `ready.db`, CIS `schema.status`).

import { defineMessages } from "../app/_kit/core/i18n.ts";

export type ReasonValues = Readonly<Record<string, unknown>>;

export const READY_MESSAGES = defineMessages(
  { ok: "OK", schema_behind: "schema behind", not_ready: "not ready", unavailable: "unavailable", degraded: "not ready",
    error: "error", not_configured: "not configured" },
  { ok: "OK", schema_behind: "schema chưa kịp", not_ready: "chưa sẵn sàng", unavailable: "không dùng được",
    degraded: "chưa sẵn sàng", error: "lỗi", not_configured: "chưa cấu hình" },
);

/** A readiness word in the UI language; a word this page does not know stays as sent. */
export function readyWord(status: unknown, words: Readonly<Record<string, string>>): string {
  const s = String(status ?? "—");
  return Object.hasOwn(words, s) ? words[s] : s.replace(/_/g, " ");
}

export const HEALTH_REASONS = defineMessages(
  {
    no_live_worker: "no live worker",
    worker_other_commit: "a live worker runs another commit than the API",
    workers_unreadable: (v: ReasonValues) => `workers unreadable (${v.error})`,
    exec_scripts_unreadable: "could not read whether a script runs in the containers",
    schema_not_ready: (v: ReasonValues) => `schema or database not ready (${readyWord(v.status, READY_MESSAGES.en)})`,
    cis_ready: "Workers on the API's commit, schema ready",
    check_no_answer: (v: ReasonValues) => `health endpoint did not answer (${v.error})`,
    endpoint_answered: (v: ReasonValues) => `${v.path} answered ${v.http_status}`,
    endpoints_ok: "Health and readiness endpoints answer 200",
    alarms_firing: (v: ReasonValues) => `${v.n} alarm${Number(v.n) > 1 ? "s" : ""} firing`,
    traffic_not_collected: "Traffic numbers are not collected for this app; its health check and alarms decide",
    no_metrics: "No metrics available",
    server_errors: (v: ReasonValues) => `${v.pct}% of requests failed with a server error`,
    throttled: (v: ReasonValues) => `${v.n} requests were throttled`,
    no_traffic: "No traffic in the last 24 hours",
    traffic_ok: "Working normally",
    all_ok: "Health check passes and traffic looks normal",
    nothing_known: "No health check and no traffic numbers right now",
    card_missing: "App details not available",
  },
  {
    no_live_worker: "không có worker nào đang chạy",
    worker_other_commit: "có worker đang chạy commit khác với API",
    workers_unreadable: (v: ReasonValues) => `không đọc được danh sách worker (${v.error})`,
    exec_scripts_unreadable: "không đọc được có script nào đang chạy trong container hay không",
    schema_not_ready: (v: ReasonValues) => `schema hoặc database chưa sẵn sàng (${readyWord(v.status, READY_MESSAGES.vi)})`,
    cis_ready: "Worker chạy đúng commit của API, schema sẵn sàng",
    check_no_answer: (v: ReasonValues) => `endpoint sức khoẻ không trả lời (${v.error})`,
    endpoint_answered: (v: ReasonValues) => `${v.path} trả lời ${v.http_status}`,
    endpoints_ok: "Endpoint sức khoẻ và sẵn sàng đều trả lời 200",
    alarms_firing: (v: ReasonValues) => `${v.n} cảnh báo đang báo động`,
    traffic_not_collected: "Ứng dụng này chưa thu số liệu lưu lượng; kiểm tra sức khoẻ và cảnh báo quyết định trạng thái",
    no_metrics: "Chưa có số liệu",
    server_errors: (v: ReasonValues) => `${v.pct}% yêu cầu thất bại vì lỗi máy chủ`,
    throttled: (v: ReasonValues) => `${v.n} yêu cầu bị giới hạn tốc độ`,
    no_traffic: "Không có lưu lượng trong 24 giờ qua",
    traffic_ok: "Hoạt động bình thường",
    all_ok: "Kiểm tra sức khoẻ đạt và lưu lượng bình thường",
    nothing_known: "Hiện không có kiểm tra sức khoẻ và không có số liệu lưu lượng",
    card_missing: "Chưa có thông tin chi tiết của ứng dụng",
  },
);
