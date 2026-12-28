// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
"use client";
// app/_kit/core/KitGalleryForms.tsx
// The kit gallery's form entries (core/KitGallery.tsx renders them): the form controls in their states (AA-994 S6a),
// the RoleGate (AA-1240), the typed fields (AA-1242: the DateField read-back, the CountrySelect), the number, percentage,
// day-of-year and search fields (AA-1243: normal, invalid, disabled) and the settings frame
// with the form hook (AA-1238: two sections, one Save in the sticky footer). Split out of
// KitGallery.tsx to keep it under the file-size limit (AA-1097 code health). Local state only, nothing is sent.

import { useState } from "react";
import { Button } from "./Buttons";
import { CountrySelect } from "./CountrySelect";
import { DateField } from "./DateField";
import { Checkbox, Field, Input, Radio, Select, Textarea } from "./FormControls";
import { MonthDayField } from "./MonthDayField";
import { NumberStepper, PercentField } from "./NumberFields";
import { WriteOnly } from "./ReadOnly";
import { RoleGate } from "./RoleGate";
import { SearchField } from "./SearchField";
import { SettingsPage, SettingsSection } from "./SettingsPage";
import { useKitForm } from "./useKitForm";
import { K, RADIUS, SPACE, TYPE } from "./tokens";
import { GALLERY_MESSAGES } from "./kitGallery.messages";
import { GALLERY_FIELDS_MESSAGES } from "./kitGalleryFields.messages";
import { GALLERY_SETTINGS_MESSAGES } from "./kitGallerySettings.messages";
import { useT } from "./useI18n";

const GRID: React.CSSProperties = {
  display: "grid", gap: SPACE.md, gridTemplateColumns: "repeat(auto-fit, minmax(min(220px, 100%), 1fr))", minWidth: 0,
};

/** The form controls in their states; local state only, nothing is sent. */
export function FormDemo() {
  const t = useT(GALLERY_MESSAGES);
  const [name, setName] = useState(() => t("formNameValue"));
  const [code, setCode] = useState("HAN-0");
  const [currency, setCurrency] = useState("USD");
  const [day, setDay] = useState("2026-11-14");
  const [note, setNote] = useState("");
  const [notify, setNotify] = useState(true);
  const [pay, setPay] = useState("card");
  return (
    <div style={GRID}>
      <div style={{ display: "flex", flexDirection: "column", gap: SPACE.lg, minWidth: 0 }}>
        <Field label={t("formName")} required hint={t("formNameHint")}>
          <Input value={name} onChange={(e) => setName(e.target.value)} />
        </Field>
        <Field label={t("formCode")} required error={code.length < 6 ? t("formCodeError") : undefined}>
          <Input value={code} onChange={(e) => setCode(e.target.value)} />
        </Field>
        <Field label={t("formCurrency")}>
          <Select value={currency} onChange={(e) => setCurrency(e.target.value)}
            options={[{ value: "USD", label: "USD" }, { value: "EUR", label: "EUR" }, { value: "VND", label: "VND" }]} />
        </Field>
        <Field label={t("formStart")}>
          <DateField value={day} onChange={setDay} style={{ height: 40, width: "100%" }} />
        </Field>
      </div>
      <div style={{ display: "flex", flexDirection: "column", gap: SPACE.lg, minWidth: 0 }}>
        <Field label={t("formNote")} hint={t("formNoteHint")}>
          <Textarea value={note} onChange={(e) => setNote(e.target.value)} placeholder={t("formNotePlaceholder")} />
        </Field>
        <Field label={t("formLockedLabel")} locked hint={t("formLockedHint")}>
          <Input value="BK-2026-0142" disabled readOnly />
        </Field>
        <Field label={t("formPay")} as="div">
          <div style={{ display: "flex", gap: SPACE.lg, flexWrap: "wrap" }}>
            {(["card", "transfer"] as const).map((v) => (
              <Radio key={v} name="kit-gallery-pay" value={v} checked={pay === v} onChange={() => setPay(v)}
                label={t(v === "card" ? "formPayCard" : "formPayTransfer")} />
            ))}
          </div>
        </Field>
        <div style={{ display: "flex", flexDirection: "column", gap: SPACE.sm }}>
          <Checkbox checked={notify} onChange={(e) => setNotify(e.target.checked)} label={t("formNotify")} />
          <Checkbox checked={false} indeterminate onChange={() => {}} label={t("formSome")} />
          <Checkbox checked disabled onChange={() => {}} label={t("formDisabled")} />
        </div>
        <div style={{ display: "flex", gap: SPACE.sm, flexWrap: "wrap", alignItems: "center" }}>
          <Input size="sm" placeholder={t("formSmall")} aria-label={t("formSmall")} style={{ width: 180 }} />
          <Select size="sm" aria-label={t("formStatus")} placeholder={t("formAnyStatus")} defaultValue=""
            options={[{ value: "open", label: t("filterOpen") }, { value: "closed", label: t("filterClosed") }]} />
        </div>
      </div>
    </div>
  );
}

/** AA-1240: the same small form behind a "change" gate (values visible, fields disabled, Save hidden) and a "see"
 *  gate (the panel only). Local state only, nothing is sent. */
export function RoleGateDemo() {
  const t = useT(GALLERY_MESSAGES);
  const form = (
    <div style={{ display: "flex", flexDirection: "column", gap: SPACE.md }}>
      <Field label={t("roleGatePrefix")}>
        <Input defaultValue="NWD" />
      </Field>
      <Field label={t("roleGateTerms")}>
        <Textarea defaultValue={t("roleGateTermsValue")} rows={2} />
      </Field>
      <WriteOnly>
        <span><Button variant="primary">{t("roleGateSave")}</Button></span>
      </WriteOnly>
    </div>
  );
  return (
    <div style={GRID}>
      <div style={{ display: "flex", flexDirection: "column", gap: SPACE.sm, minWidth: 0 }}>
        <span style={{ fontSize: TYPE.caption, color: K.muted }}>{t("roleGateChangeNote")}</span>
        <RoleGate allowed={false} role={t("roleGateRole")} holder={t("roleGateHolder")} action={{ onClick: () => {} }}>
          {form}
        </RoleGate>
      </div>
      <div style={{ display: "flex", flexDirection: "column", gap: SPACE.sm, minWidth: 0 }}>
        <span style={{ fontSize: TYPE.caption, color: K.muted }}>{t("roleGateSeeNote")}</span>
        <div style={{ border: `1px solid ${K.line}`, borderRadius: RADIUS.lg, background: K.card }}>
          <RoleGate allowed={false} need="see" role={t("roleGateRole")} holder={t("roleGateHolder")}
            action={{ label: t("roleGateSeeAction"), onClick: () => {} }}>
            {form}
          </RoleGate>
        </div>
      </div>
    </div>
  );
}

/** AA-1242: a DateField in a narrow wrapper (the calendar button stays at the box's edge) and the CountrySelect. */
export function TypedFieldsDemo() {
  const t = useT(GALLERY_MESSAGES);
  const [day, setDay] = useState("2026-11-03");
  const [dest, setDest] = useState("LA");
  const [nat, setNat] = useState("");
  return (
    <div style={GRID}>
      <div style={{ display: "flex", flexDirection: "column", gap: SPACE.lg, minWidth: 0 }}>
        <Field label={t("typedDate")} hint={t("typedDateHint")}>
          <DateField value={day} onChange={setDay} wrapperStyle={{ width: 200, maxWidth: "100%" }} />
        </Field>
        <Field label={t("typedNationality")}>
          <CountrySelect value={nat} onChange={(e) => setNat(e.target.value)} />
        </Field>
      </div>
      <div style={{ display: "flex", flexDirection: "column", gap: SPACE.lg, minWidth: 0 }}>
        <Field label={t("typedDestination")} hint={t("typedDestinationHint")}>
          <CountrySelect value={dest} onChange={(e) => setDest(e.target.value)} allowed={["KH", "LA", "TH", "VN"]} />
        </Field>
        <Field label={t("typedStored")} hint={t("typedStoredHint")}>
          <CountrySelect value="JP" onChange={() => {}} allowed={["KH", "LA", "TH", "VN"]} />
        </Field>
      </div>
    </div>
  );
}

type FieldsState = "normal" | "invalid" | "disabled";

const FIELDS_START: Record<FieldsState, { days: string; percent: string; monthDay: string }> = {
  normal: { days: "14", percent: "12.5", monthDay: "02-29" },
  invalid: { days: "120", percent: "12.345", monthDay: "02-30" },
  disabled: { days: "7", percent: "30", monthDay: "11-01" },
};

function NumberFieldsColumn({ state }: { state: FieldsState }) {
  const t = useT(GALLERY_FIELDS_MESSAGES);
  const [days, setDays] = useState(FIELDS_START[state].days);
  const [percent, setPercent] = useState(FIELDS_START[state].percent);
  const [monthDay, setMonthDay] = useState(FIELDS_START[state].monthDay);
  const [term, setTerm] = useState(() => t(state === "invalid" ? "searchShort" : "searchValue"));
  const disabled = state === "disabled";
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: SPACE.lg, minWidth: 0 }}>
      <span style={{ fontSize: TYPE.caption, color: K.muted }}>{t(state)}</span>
      <Field label={t("days")} hint={t("daysHint")}>
        <NumberStepper value={days} onChange={setDays} min={0} max={90} unit={t("daysUnit")} disabled={disabled} />
      </Field>
      <Field label={t("percent")} hint={t("percentHint")}>
        <PercentField value={percent} onChange={setPercent} min={0} max={100} step={0.5} disabled={disabled} />
      </Field>
      <Field label={t("monthDay")} required hint={t("monthDayHint")}>
        <MonthDayField value={monthDay} onChange={setMonthDay} disabled={disabled} />
      </Field>
      <Field label={t("search")} error={state === "invalid" && term.length < 3 ? t("searchError") : undefined}>
        <SearchField value={term} onChange={setTerm} placeholder={t("searchPlaceholder")} disabled={disabled} />
      </Field>
    </div>
  );
}

/** AA-1243: each number, percentage, day-of-year and search field in its normal, invalid and disabled state. */
export function NumberFieldsDemo() {
  return (
    <div style={GRID}>
      {(["normal", "invalid", "disabled"] as const).map((state) => <NumberFieldsColumn key={state} state={state} />)}
    </div>
  );
}

/** AA-1238: two sections on one Save. The server refuses the code "TAKEN" at its own field and "DOWN" with a message
 *  only; "BREAK" is a call that throws. An action keeps its button. Local state only, nothing is sent. */
export function SettingsPageDemo() {
  const t = useT(GALLERY_SETTINGS_MESSAGES);
  const [initial] = useState(() => ({ name: t("nameValue"), code: "RIVER-01" }));
  const agency = useKitForm({
    initial,
    validate: (v) => ({ name: v.name.trim() ? undefined : t("nameError"), code: v.code.trim() ? undefined : t("codeError") }),
    onSubmit: async ({ code }) => {
      if (code === "BREAK") throw new Error("kit gallery: the call broke");
      if (code === "DOWN") return { ok: false, message: t("refused") };
      return code === "TAKEN"
        ? { ok: false, errors: { code: t("codeTaken") }, message: t("refused") }
        : { ok: true, message: t("saved") };
    },
  });
  const mail = useKitForm({ initial: { weekly: true }, onSubmit: async () => ({ ok: true, message: t("saved") }) });
  return (
    <div data-kit-gallery-state="settings-invalid">
      <SettingsPage testId="kit-gallery-settings">
        <SettingsSection title={t("agencyTitle")} description={t("agencyHelp")} form={agency}>
          <Field label={t("name")} required error={agency.errors.name}>
            <Input {...agency.field("name")} />
          </Field>
          <Field label={t("code")} required hint={t("codeHint")} error={agency.errors.code}>
            <Input {...agency.field("code")} />
          </Field>
        </SettingsSection>
        <SettingsSection title={t("mailTitle")} form={mail}
          actions={<Button size="sm" variant="secondary">{t("sendTest")}</Button>}>
          <Checkbox {...mail.check("weekly")} label={t("weekly")} />
        </SettingsSection>
      </SettingsPage>
    </div>
  );
}
