// app/_kit/index.ts
// AA-662 — barrel for the shared UI kit. UI-v2 pages import from "@/app/_kit" (or a relative path
// to this file). The kit is the single source for DataTable, Drawer, Modal, PageHeader, Toast,
// Tabs, Badge/StatusBadge, EmptyState/ErrorState/Skeleton, plus the react-query fetch helpers.
//
// AA-994 S1a (root ADR 0016): the portable part of the kit lives in ./core, the canonical copy that AA-Partner,
// AA-Booking and AA-TripPlanner-Web vendor byte for byte. This barrel re-exports it next to the CIS-local parts
// (API helpers, the admin shell and nav, the guide checks), so pages keep importing "@/app/_kit" and never ./core.

// ── kit core (portable) ────────────────────────────────────────────────────────────────────────────────────
export * from "./core/tokens";
// BRAND (the raw hex palette) is not re-exported (AA-1227, kit rule 14 no-brand-object): pages read the theme-aware K.
export { FONT_DISPLAY, FONT_SANS, FONT_MONO, LOGO_SRC, SUPPORT_EMAIL, SITE_URL } from "./core/brand";
export * from "./core/primitives";
export * from "./core/Modal";
export * from "./core/Drawer";
export * from "./core/Toast";
export * from "./core/DataTable";
export * from "./core/csv";
export * from "./core/savedViews";
export { Providers } from "./core/Providers";
// S252 page frame; `PageFrame*` is the AA-994 name, `AdminMain` / `AdminPane*` the aliases pages use today.
export {
  PageFrame, PageFrameHeader, PageFrameBody, AdminMain, AdminPaneHeader, AdminPaneBody, type PageFrameWidth,
} from "./core/PageFrame";
// AA-919 — the Guide tab pattern: every admin page with a Guide tab keeps a GuideContent in
// app/admin/<page>/guide.ts and renders it with GuidePanel; the shape is core/guide.ts, the CIS checks are
// guideContent.ts (which re-exports the shape).
export * from "./guideContent";
export { GuidePanel } from "./core/GuidePanel";
export { useMediaQuery, useIsPhone, PHONE_QUERY } from "./core/useMediaQuery";
// AA-994 S4a — upstreamed from AA-Booking: card region, KPI tile, URL-backed filter bar, row action menu, date field,
// money / date text and their pure formatters, and the gallery that shows them (admin Settings → UI kit).
export { Section } from "./core/Section";
export { KpiTile, deltaTone, sparkPoints, type KpiDelta, type KpiTarget } from "./core/KpiTile";
// AA-1232: the validated chart tokens and chrome (series slots, grid, axis, label, tooltip) and the kit Sparkline
// (aria-hidden drawing + a text summary).
export {
  CHART, CHART_LABEL_SIZE, CHART_PAIRS_MAX, CHART_SERIES, CHART_TOOLTIP, seriesColor,
} from "./core/chart";
export { Sparkline, sparkRange, type SparkMark, type SparklineProps } from "./core/Sparkline";
// AA-1234 (root D5 "Today inbox"): the NeedsYouNow list of a Today page, its pure rules, and the kit link (an app sets
// next/link once with KitLinkProvider).
export {
  NeedsYouNow, NeedsYouNowRow, NeedsYouNowQueueRow, NeedsYouNowSources, NeedsYouNowSkeleton, DueChip, NEEDS_ROW_HEIGHT,
  type NeedsHeadingLevel, type NeedsYouNowProps,
} from "./core/NeedsYouNow";
export {
  NEEDS_BANDS, ageParts, bandCount, bandOf, countsToward, dueInstant, dueParts, durationParts, hasWork as needsHasWork,
  needsTotal, rowCount,
  sortRows, splitNeeds,
  type DueParts, type DurationParts, type NeedsAction, type NeedsBand, type NeedsBandRows, type NeedsItem,
  type NeedsQueue, type NeedsRow, type NeedsSource, type NeedsSourceState, type NeedsTotal,
} from "./core/needsYouNow";
export { NEEDS_MESSAGES } from "./core/needsYouNow.messages";
export { KitLink, KitLinkProvider, useKitLink, type KitLinkComponent, type KitLinkLook, type KitLinkProps } from "./core/KitLink";
export {
  FilterBar, FilterField, useUrlFilters, filterControlStyle, FILTER_CONTROL_CLASS, type FilterSelect, type FilterSegment,
} from "./core/FilterBar";
// AA-1235 — active-filter chips (the FilterBar draws them; a page with its own filter state can too).
export { FilterChips } from "./core/FilterChips";
export { activeFilterCount, chipText, filterChips, type FilterChip, type FilterStateSpec } from "./core/filterState";
export { RowMenu, type RowMenuItem } from "./core/RowMenu";
export { DateField, dateReadBack } from "./core/DateField";
// AA-994 S6a — form controls (lint rule no-raw-form-control): a labelled Field around native Input / Select / Textarea /
// Checkbox / Radio.
export {
  Field, Input, Select, Textarea, Checkbox, Radio, controlStyle, CONTROL_CLASS,
  type ControlSize, type InputProps, type SelectProps, type SelectOption, type TextareaProps, type ChoiceProps,
} from "./core/FormControls";
// AA-1238 — the form hook (errors, focus on the first error, the unsaved-changes guard) and the settings frame.
export {
  useKitForm, type KitForm, type KitFormHandle, type KitFormMessage, type KitFormOptions, type KitFormResult,
} from "./core/useKitForm";
export type { FieldErrors } from "./core/formState";
export { useLeaveGuard } from "./core/useLeaveGuard";
export { useUnsavedClose, type UnsavedClose } from "./core/useUnsavedClose";
export { SettingsPage, SettingsSection, type SettingsPageProps, type SettingsSectionProps } from "./core/SettingsPage";
export { Money } from "./core/Money";
// AA-1219 — the enabled currencies (CIS Platform › Settings, AA-1191): one provider, one hook, one currency picker.
export { CurrencySelect, CurrencyNotEnabled, type CurrencySelectProps } from "./core/CurrencySelect";
export { EnabledCurrenciesProvider, useEnabledCurrencies } from "./core/useEnabledCurrencies";
// AA-1242 — the country picker (ISO 3166-1 alpha-2 values, names in the UI language) and its pure rules.
export { CountrySelect, type CountrySelectProps } from "./core/CountrySelect";
export {
  COUNTRY_CODES, countryChoices, countryCode, countryName, isCountryCode, type CountryChoice,
} from "./core/country";
// AA-1243 — number, percentage, day-of-year and search fields (string values, like Input) and their pure rules.
export { NumberStepper, PercentField, type NumberStepperProps, type PercentFieldProps } from "./core/NumberFields";
export { MonthDayField, type MonthDayFieldProps } from "./core/MonthDayField";
export { SearchField, type SearchFieldProps } from "./core/SearchField";
// AA-1243: pick one thing by typing its name (the page gives the search), and its tour version.
export { Combobox, type ComboboxProps, type ComboboxTestIds } from "./core/Combobox";
export { TourPicker, type TourOption, type TourPickerProps } from "./core/TourPicker";
export { TourListPicker, type TourListPickerProps } from "./core/TourListPicker";
export {
  daysInMonth, monthDayText, parseMonthDay, parseNumberText, stepValue, type NumberLimit, type NumberTextError,
} from "./core/numberFields";
export {
  BASE_CURRENCY, currencyCode, normaliseCurrencies, isCurrencyEnabled, currencyNotEnabled, currencyChoices,
  offeredCurrencies, defaultCurrency, type CurrencyChoice,
} from "./core/currency";
export { TraceTimeline, formatDuration, sinceStart, type TimelineEvent } from "./core/TraceTimeline";
export { LatencyStrip, latencyStats, type LatencyPoint, type LatencyStats } from "./core/LatencyStrip";
export { DateText, relativeTime } from "./core/DateText";
// AA-1226: the before / after table of an audit entry (field and enum labels, names of ids, local times).
export {
  ChangeDiff, useDiffFormat, changeRows, diffValueText, fieldWords, isUuid, localizeText, looksLikeId,
  type ChangeDiffProps, type ChangeRow, type DiffCell, type DiffFormat, type DiffLabels,
} from "./core/ChangeDiff";
export {
  formatMoney, formatUsd, type MoneyForm, type MoneyOptions, formatNumber, minorUnits, formatDay, isIsoDay,
  parseDayInput, relativeParts, type RelativeParts,
} from "./core/format";
export { KitGallery } from "./core/KitGallery";
// AA-1008 (S6e): the shell frame every app shell configures (CIS: ./AdminShell).
export { ShellFrame, useShell, isPaletteShortcut, type ShellControls, type ShellFrameProps, type ShellBreakpoint } from "./core/ShellFrame";
// AA-1297: the one sidebar, drawn from data (docs/context/kit-app-shell.md). No page uses it yet.
export { SideNav, type SideNavProps } from "./core/SideNav";
export type { ShellBrand, ShellItem, ShellItemOpen, ShellSection } from "./core/sideNav";
// AA-1297: the top bar, the phone's bottom bar, and the whole shell from one config. No page uses them yet.
export { AppShell, type AppShellProps } from "./core/AppShell";
export { ShellTopbar, type ShellTopbarProps } from "./core/ShellTopbar";
export { BottomBar, type BottomBarProps } from "./core/BottomBar";
export type { ShellAccount, ShellAction, ShellChoice, ShellCrumb } from "./core/appShell";
export { useSidebarCollapsed, useNavGroups, type NavGroups } from "./core/useSidebar";
// S264 — collapsible sidebar nav groups (the same component and store in every app's sidebar).
export { NavGroup, NavGroupHeader, navBadgeText, type NavGroupProps, type NavGroupHeaderProps } from "./core/NavGroup";
export { navGroupId, resolveNavGroupOpen, type NavGroupState } from "./core/sidebarStore";
// AA-994 — UI language (EN default, VI second): one typed catalogue per area (`messages.ts`), `useT(M)` in components.
export {
  defineMessages, localized, missingTranslations, parseLang, translator, DEFAULT_LANG, LANGS, LANG_LABEL,
  type Lang, type Messages, type Translator,
} from "./core/i18n";
export { I18nProvider, useLang, useSetLang, useT, useLocalized, useFormat } from "./core/useI18n";
export { KIT_MESSAGES } from "./core/kit.messages";
export { LangSwitch } from "./core/LangSwitch";
// AA-1295: the density of the tables (comfortable / compact); CIS binds its store in ./density.
export { DensitySwitch } from "./core/DensitySwitch";
export { createDensityStore, type Density, type DensityStore } from "./core/density";
export { useDensity } from "./core/useDensity";
// AA-1127 C3 — the read-only session hint (the shell provides it from GET /admin/session; pages hide write controls).
export { ReadOnlyProvider, useReadOnly, WriteOnly, ReadOnlyNote } from "./core/ReadOnly";
// AA-1240 — the one "only <role> can …" state (a display rule; the API stays the authority).
export {
  RoleGate, RoleLockNote, type RoleGateAction, type RoleGateNeed, type RoleGateProps,
} from "./core/RoleGate";
// AA-1241 — one propose / approve pattern (maker-checker): the drawer that proposes a change and the band of the
// proposals waiting for a second person (display rules; the API stays the authority).
export {
  ProposeDrawer, approverOptions, proposeBlocked, proposeWritable,
  type ProposeAnswer, type ProposeApprover, type ProposeDrawerProps, type ProposeGate, type ProposeReason,
} from "./core/ProposeDrawer";
export {
  PendingBand, pendingActions, pendingConfirm, visiblePending, type PendingBandProps, type PendingItem, type PendingReason,
} from "./core/PendingBand";
export { PROPOSE_MESSAGES } from "./core/propose.messages";
export { AiNotice, type AiNoticeForm } from "./core/AiNotice";
// S300 UI audit P2-04 / P2-06 — Tabs v2 URL rules, the in-page notice, the 404 page and their text (Tabs itself and
// PageHeader v2's PageIaProvider come with ./core/primitives).
export { tabFromSearch, searchWithTab, splitOverflow } from "./core/tabsUrl";
export { Callout, type CalloutProps, type CalloutRole, type CalloutTone } from "./core/Callout";
// AA-1252 — a card or panel whose read failed (Retry), in place of its content.
export { LoadError, type LoadErrorProps } from "./core/LoadError";
// AA-1293 / AA-1294 — the command palette and what a page adds to it and to the `?` list.
export { CommandPalette, type CommandPaletteProps } from "./core/CommandPalette";
export type { PaletteAction, PaletteAnswer, PaletteRow, PaletteSource } from "./core/commandPalette";
export type { Shortcut } from "./core/shortcuts";
export { usePaletteActions, useShortcuts } from "./core/useShortcuts";
export { PageNotFound, type PageNotFoundProps } from "./core/PageNotFound";
// S300 UI audit P2-11 / P2-13 — the record page frame, its label / value rows, and the one-card page.
export {
  RecordLayout, type RecordFact, type RecordLayoutProps, type RecordTabs,
} from "./core/RecordLayout";
export { Fact, FactList, isEmptyFact, type FactListLayout, type FactProps } from "./core/FactList";
export { CenteredCard, type CenteredCardProps } from "./core/CenteredCard";
// AA-1346 — the layout of a legal page and its generated AI facts (server-safe).
export {
  LegalAiFacts, LegalDocument, LegalSection, legalContents,
  type LegalAiFact, type LegalBrief, type LegalDocumentProps, type LegalSectionProps,
} from "./core/LegalDocument";
export { NAV_PATTERN_MESSAGES } from "./core/navPatterns.messages";
export {
  AI_BADGE_MESSAGES, AI_NOTICE_MESSAGES, AI_NOTICE_VARIANTS, aiBadgeText, aiNoticeText, type AiNoticeVariant,
} from "./core/aiNotice.messages";

// ── CIS-local ──────────────────────────────────────────────────────────────────────────────────────────────
export * from "./api";
export { langStore, LANG_COOKIE } from "./i18n";
export { SHELL_MESSAGES } from "./shell.messages";
export { NAV_MESSAGES } from "./nav.messages";
// AA-1006 — CIS-local names for the `--aa-*` colours K does not name (on-solid, dark surface, link blue…).
export { KX } from "./adminTokens";

// AA-752 — admin shell (collapsible sidebar, topbar, ⌘K command palette, phone bottom nav).
export { AdminShell } from "./AdminShell";
export { Sidebar } from "./Sidebar";
export { Topbar } from "./Topbar";
export { BottomNav } from "./BottomNav";
export * from "./adminNav";
export { useAdminIdentity } from "./useAdminIdentity";
export { PageLink } from "./PageLink";
export { useCanWrite } from "./useCanWrite";
export { useReviewPendingCount, REVIEW_PENDING_KEY } from "./useReviewPendingCount";
