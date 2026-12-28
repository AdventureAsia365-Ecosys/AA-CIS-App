// lib/staffAddLock.ts — AA-1110 (root ADR 0006a A16): what the business owner may do on the Staff page with the narrow
// add / lock right (no React, so lib/staffAddLock.test.mjs loads it). It only decides which controls to show; the
// backend is the authority (api/services/staff_delegate.py, re-checked in every write's transaction).

import { crmRolesOf, createRoles, type StaffPreset } from "./staffPresets.ts";

/** The roles she may hand out, per app (backend staff_delegate.roles_by_app: the setting cis.staff.delegate_roles). */
export interface DelegateRoles {
  cis: string[];
  booking: string[];
  crm: string[];
}

export const NO_DELEGATE_ROLES: DelegateRoles = { cis: [], booking: [], crm: [] };

interface Account {
  id: string;
  role: string;
  custom_role?: string | null;
  booking_role: string | null;
  crm_roles?: string[];
  is_owner: boolean;
  breakglass: boolean;
}

/** Why an account is out of her reach (or only lockable): the sentence shown instead of the controls. */
export type AddLockWhy = "breakGlass" | "self" | "owner" | "admin" | "roles";

export interface AddLockActions {
  /** Lock (disable). */
  lock: boolean;
  /** Unlock (enable), send the invitation again, sync. */
  restore: boolean;
  why: AddLockWhy | null;
}

const isAdminAnywhere = (s: Account): boolean =>
  s.role === "admin" || s.booking_role === "admin" || (s.crm_roles ?? []).includes("platform_admin");

/** Every role is one she may hand out (a custom role never is). */
export function rolesAllowed(allowed: DelegateRoles, cis: string, booking: string | null, crm: readonly string[]): boolean {
  return allowed.cis.includes(cis) && (booking === null || allowed.booking.includes(booking))
    && crm.every((r) => allowed.crm.includes(r));
}

/** What she may do to one account, by the backend's rules (staff_delegate.check_target). */
export function addLockActions(s: Account, selfId: string | null, allowed: DelegateRoles): AddLockActions {
  const none = (why: AddLockWhy): AddLockActions => ({ lock: false, restore: false, why });
  if (s.breakglass) return none("breakGlass");
  if (selfId === s.id) return none("self");
  if (s.is_owner) return none("owner");
  if (isAdminAnywhere(s)) return { lock: true, restore: false, why: "admin" };   // locked by her, brought back by an owner
  const restore = rolesAllowed(allowed, s.custom_role ?? s.role, s.booking_role, s.crm_roles ?? []);
  return { lock: true, restore, why: restore ? null : "roles" };
}

/** The presets Add staff may offer her: those that give a new account only roles she may hand out. */
export function delegatePresets(presets: readonly StaffPreset[], allowed: DelegateRoles): StaffPreset[] {
  return presets.filter((p) => {
    if (p.cis_role === null) return false;   // the preset keeps the CIS role: a new account has none
    const r = createRoles(p, { role: "", booking: "", crm: [] });
    return rolesAllowed(allowed, r.role, r.booking, crmRolesOf({ crm_roles: r.crm }));
  });
}
