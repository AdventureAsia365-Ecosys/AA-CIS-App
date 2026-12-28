// tests/e2e/admin-routes/fixtures/unsaved-editors.ts — AA-1484: what the API answers for the second group of editors in
// unsaved-close.spec.ts. Every name and text is invented.

const AT = "2026-12-02T08:00:00Z";
export const VERSION_ID = "00000000-0000-4000-8000-000000000511";
export const PIECE_ID = "00000000-0000-4000-8000-000000000512";
const RELEASE_ID = "00000000-0000-4000-8000-000000000513";
const REVIEW_ID = "00000000-0000-4000-8000-000000000514";

const connectionBudgets = { ready: true, apps: ["tripplanner"], crm: null, errors: [], rows: [{ connection_key: "example_direct",
  label: "Example connection", kind: "openai", enabled: true, total: { usd: 100, version: 1, created_at: AT, created_by: null, note: null },
  shares: { tripplanner: null }, cis_remainder_usd: 100, cis_cap_usd: 100, cis_cap_in_sync: true, spend: {}, cis_pool_spent_usd: 0,
  alert_pct: 80, hard_stop: true, crm_expected_usd: null, crm_copy_usd: null, crm_setting_usd: null, crm_state: "in_sync" }] };

const option = (id: string) => ({ model_id: id, label: id, available: true });
const routeControl = { ready: true, version: 4, order_mode: "model_first", env_order_mode: "model_first", updated_at: AT, updated_by: null,
  max_attempts: 6, stages: [{ stage: "example_stage", role: "writer", is_active: true, allowed_scopes: null, chain: ["model-a"],
    options: [option("model-a"), option("model-b")], product: null }],
  models: { "model-a": { label: "Model A", family: null, enabled: true }, "model-b": { label: "Model B", family: null, enabled: true } },
  provider_order: [], presets: [{ key: "prefer_aws", label: "Prefer AWS", description: "Example" }] };
/** POST .../route-control/preview: a change that may be saved without evidence. */
export const routePreview = { valid: true, errors: [], warnings: [], unchanged: false, needs_evidence: false, evidence_stages: [],
  diff: [{ kind: "order_mode", before: "model_first", after: "aws_first" }], version: 4, order_mode: "aws_first", stages: [], provider_order: [] };

const release = { release_id: RELEASE_ID, writer: "t9_social", scope: "platform", tenant_id: null, release_no: 3, train_kind: "monthly",
  content_class: "empty", rule_ids: [], items_sha256: null, status: "draft", r0_run_id: null, eval_run_id: null, shadow_run_id: null,
  previous_release_id: null, train_month: null, emergency_reason: null, emergency_ref: null, reverify: false, reverify_reasons: [],
  reverify_at: null, fingerprint: {}, approved_by: null, approved_at: null, approval_ref: null, activated_at: null, retired_at: null,
  retired_reason: null, rejected_by: null, rejected_reason: null, notes: null, created_by: null, created_at: AT, updated_at: null };
const exemplar = { exemplar_id: "ex-1", scope: "platform", tenant_id: null, writer: "t9", channel: "blog", masked_text: "An invented example text.",
  word_count: 4, source_table: "example", source_id: "example-1", source_signal_id: null, status: "candidate", status_reason: null,
  status_by: null, status_at: null, created_at: AT };

const recipients = { configured: true, topic_name: "example-alerts", topics: ["alerts", "page"], bootstrap: null, ops_fallback_email: null,
  ops_mail_configured: true, recipients: [], unmanaged: [], leaving: [], history: [], reconciled_at: AT, reconcile_error: null,
  limits: { max_active: 9, active: 0, adds_left_today: 9, max_note: 80 }, viewer: { auth: "cognito", can_write: true } };

const price = (key: string, name: string) => ({ source_key: key, tour_id: null, name, country: "Velmora", duration: "3 days", live: true,
  price_raw: "from 100", status: "parsed", text_changed: false, suggestion: null, parse_reasons: [],
  saved: { amount: "100.00", currency: "USD", basis: "per_person", origin: "staff", note: null, needs_review: false, review_reasons: [],
    price_raw_seen: null, reviewed_by: null, reviewed_at: null, updated_by: null, updated_at: AT } });
const prices = { items: [price("ref-1", "Quillmoor Coast"), price("ref-2", "Osmere Ridge")], total: 2, page: 1, page_size: 50,
  counts: { missing: 0, suggested: 0, needs_review: 0, parsed: 2, confirmed: 0, no_price: 0, needs_work: 2, all: 2 },
  countries: ["Velmora"], enabled_currencies: ["USD"] };

const queueRow = { id: REVIEW_ID, tour_id: "tour-1", generated_content_id: "v-1", aa_name: "Quillmoor Coast", src_name: "Quillmoor Coast 3D",
  country: "Velmora", version_num: 1, review_status: "pending", gate_failures: [] };

const flag = { flag_id: "flag-1", tenant_name: "Corran Ridge Travel", kind: "subject_gate", stage: "write", tour_name: "Quillmoor Coast",
  channel: "blog", external_url: null, codes: [], detail: { content_sha256: "example" }, tenant_message: "This text is held.", action: "none",
  draft_due_at: null, state: "open", resolution: null, resolved_at: null, resolved_by: null, created_at: AT, piece_title: "Example piece" };

const tenantCopy = { published_at: null, exported_at: null, delivered_at: null, older_copy: false, edits_after_delivery: 0 };
const ONE = "The first invented sentence.";
const TWO = "The second invented sentence.";
const sentence = (key: string, text: string, start: number) => ({ key, start, end: start + text.length, text, sentence: text,
  problems: [{ gate: "F2_lexicon", problem: "An invented finding.", blocking: true, severity: "block" }] });
const flagged = (key: string, text: string, start: number) => ({ ...sentence(key, text, start), gates: ["F2_lexicon"], blocking: true });
const piece = { piece_id: PIECE_ID, tenant_id: "t-1", tenant_name: "Corran Ridge Travel", channel: "social", status: "held", held_reason: null,
  attempt_number: 1, created_at: AT, job_id: null, angle_name: "Example angle", goal: null, cost_usd: 0, content_text: `${ONE} ${TWO}`,
  seo_title: null, meta_description: null, slug: null, gate_ledger: [], flags: null, repair_log: [], discarded_attempts: [],
  writer_input: { seed: "example" }, angle_why: null, angle_style: null, highlights: [], published: false, exported: false,
  flagged_sentences: [flagged("s1", ONE, 0), flagged("s2", TWO, ONE.length + 1)], tenant_copy: tenantCopy, admin_edits: [],
  cost_by_stage: [], other_pieces_for_request: [] };
const version = { id: VERSION_ID, tenant_id: "t-1", tenant_name: "Corran Ridge Travel", tour_name: "Quillmoor Coast", version_number: 1,
  status: "pending_review", quality_score: 8, qa_status: null, qa_auto_passed: null, qa_repair_count: 0, edit_source: "ai", created_at: AT,
  published_tour_id: "p-1", latest_version_number: 1, rewritten_content: {}, reviews: [], cost_by_stage: [],
  sections: [{ field: "summary", index: null, text: `${ONE} ${TWO}`, sentences: [sentence("s1", ONE, 0), sentence("s2", TWO, ONE.length + 1)] }],
  flagged_sentences: [{ ...flagged("s1", ONE, 0), field: "summary", index: null }, { ...flagged("s2", TWO, ONE.length + 1), field: "summary", index: null }],
  admin_edits: [], editable: true, edit_block_reason: null, tenant_copy: tenantCopy, judge_breakdown: null };

/** GET answers by path, for the tenant of the spec. */
export const moreReads = (tenantId: string): Record<string, unknown> => ({
  "ai-gateway/connection-budgets": connectionBudgets,
  "ai-gateway/route-control": routeControl, "ai-gateway/route-control/versions": { versions: [] },
  "content-workspace/options": { countries: [], limits: { bulk_max: 50 } },
  "content-workspace/supplier-links": { items: [{ tour_id: "tour-1", name: "Quillmoor Coast", provider: "Example DMC", country: "Velmora",
    live: true, entry_origin: "import", suggestion: null }], total: 1, unlinked: 1, with_suggestion: 0, linked: 0, suppliers_available: true },
  "content-workspace/suppliers": { available: true, items: [{ id: "sup-1", company_name: "Example DMC", code: null }] },
  "writing-memory/releases": { items: [release], total: 1, limit: 200, offset: 0 }, "writing-memory/releases/active": { items: [], writers: [] },
  [`writing-memory/releases/${RELEASE_ID}`]: { ...release, runs: {}, activation: null },
  "writing-memory/exemplars": { items: [exemplar], total: 1, limit: 200, offset: 0 },
  "platform/alert-recipients": recipients, "reference-prices": prices,
  "review-queue": { data: [queueRow], pagination: { total: 1 } },
  "review-queue/reviewers": { reviewers: [{ id: "u-1", name: "Example Person", is_default: true }, { id: "u-2", name: "Another Person", is_default: false }],
    due_days: 5, default_due_at: AT, default_choice: "setting" },
  [`tenants/${tenantId}/members`]: { tenant_id: tenantId, members: [] },
  [`tenants/${tenantId}/members/access`]: { read_only: false, actions: { invite: true }, invite_roles: ["owner", "editor", "viewer"], owner_writes: true },
  [`tenants/${tenantId}/tripplanner-site/lead-route`]: { tenant_id: tenantId, has_tripplanner: true, site: false, lead_channel: "none",
    lead_webhook_url: null, lead_email: null, updated_at: null, updated_by: null },
  [`tenants/${tenantId}/tripplanner-site/domains`]: { tenant_id: tenantId, has_tripplanner: true, available: true, max_domains: 2, domains: [] },
  "tenant-assignments": { tenants: [{ tenant_id: tenantId, name: "Corran Ridge Travel", slug: "corran-ridge", kind: "agency", segment: null,
    status: "active", in_pool: false, assignments: [] }], can_assign: true, scope: "all" },
  "tenant-assignments/staff": { staff: [{ admin_user_id: "u-1", display_name: "Example Person", email: null, role: "content" }] },
  "tenant-qa/compliance": { data: [flag], total: 1, open_counts: { subject_gate: 1, tour_retired: 0 } },
  [`content-quality/pieces/${PIECE_ID}`]: piece, [`content-quality/pieces/${PIECE_ID}/label`]: { piece_id: PIECE_ID, labels: [], mine: null },
  [`content-quality/tour-versions/${VERSION_ID}`]: version,
  [`content-quality/tour-versions/${VERSION_ID}/label`]: { subject_type: "t2_version", subject_id: VERSION_ID, status: "pending_review",
    labellable: true, labels: [], mine: null },
});
