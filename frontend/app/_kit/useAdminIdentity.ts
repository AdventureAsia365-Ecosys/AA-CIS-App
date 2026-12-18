"use client";
// app/_kit/useAdminIdentity.ts
// AA-752 — read the admin role + display name from the (client-readable) cis_role / cis_user
// cookies. useSyncExternalStore so there is no setState-in-effect (React-Compiler safe) and no
// SSR/client hydration warning for the admin-only nav items: the server snapshot is the
// logged-out shape, the client reads the real cookies after hydration (useSyncExternalStore is the
// supported way to render client-only values without a hydration mismatch warning).

import { useSyncExternalStore } from "react";
import { isReadOnlyRole, registerSessionCapabilities } from "@/lib/rbac";
import { parseTabsCookie } from "@/lib/roleTabs";
import { CAPS_COOKIE, ROLE_NAME_COOKIE, TABS_COOKIE } from "@/lib/staffSession";
import { STAFF_VIEW_DISPLAY_COOKIE, parseDisplayCookie } from "@/lib/staffViewAs";

export interface AdminIdentity {
  role: string;
  isAdmin: boolean;
  userName: string;
  /** AA-1155: the name of a custom role (cis_role_name), "" for a built-in role. */
  roleName: string;
  /** AA-1157: the owner is viewing as this role (read-only; the cis_view display hint), else false. */
  viewing: boolean;
  /** AA-1215: the cookies already say this session changes nothing (a view-as session or a read-only role). The API's
   *  own answer (GET /admin/session, app/_kit/useSessionAccess.ts) adds the Dev-only E2E identity; a page asks
   *  useCanWrite() (app/_kit/useCanWrite.ts), which reads both. */
  readOnly: boolean;
  /** AA-1215: the opposite of readOnly, for a page that only needs the cookie-level answer. */
  canWrite: boolean;
  /** AA-1431: the role's tabs from the cis_tabs cookie (null = no narrowing, or a view-as session: GET /admin/session
   *  answers for the view role; app/_kit/useRoleTabs.ts merges the two). */
  tabs: readonly string[] | null;
}

function readCookie(name: string): string {
  if (typeof document === "undefined") return "";
  return (
    document.cookie
      .split(";")
      .find((c) => c.trim().startsWith(name + "="))
      ?.split("=")[1] ?? ""
  );
}

function readIdentity(): AdminIdentity {
  // AA-1157: inside the owner's "view as a lower role" session the nav, the pollers and can() follow the view role
  // (display hint only; the BFF and the API decide every call with the verified session and the httpOnly token).
  const view = parseDisplayCookie(readCookie(STAFF_VIEW_DISPLAY_COOKIE));
  if (view) {
    registerSessionCapabilities(view.role, view.caps);
    const rawUser = readCookie("cis_user");
    return { role: view.role, isAdmin: view.role === "admin", userName: rawUser ? decodeURIComponent(rawUser) : "Admin",
      roleName: view.label, viewing: true, readOnly: true, canWrite: false, tabs: null };
  }
  const role = readCookie("cis_role");
  const rawName = readCookie("cis_user");
  const userName = rawName
    ? decodeURIComponent(rawName)
    : role === "admin"
      ? "Admin"
      : "Content";
  // AA-1155: a custom role's capabilities come with the session (cis_caps, set by the server from verify-admin); can()
  // and the nav read them for that role. A UI hint only: the BFF and the API decide every call.
  const caps = decodeURIComponent(readCookie(CAPS_COOKIE)).split(",").filter(Boolean);
  if (role) registerSessionCapabilities(role, caps);
  const rawRoleName = readCookie(ROLE_NAME_COOKIE);
  const readOnly = isReadOnlyRole(role);
  const rawTabs = document.cookie.split(";").some((c) => c.trim().startsWith(TABS_COOKIE + "="))
    ? readCookie(TABS_COOKIE) : null;
  return { role, isAdmin: role === "admin", userName, roleName: rawRoleName ? decodeURIComponent(rawRoleName) : "",
    viewing: false, readOnly, canWrite: !readOnly, tabs: parseTabsCookie(rawTabs) };
}

// The cookie value is read fresh each snapshot; it only changes on login/logout (a navigation),
// so there is no live subscription to maintain beyond the no-op below.
const EMPTY = () => () => {};

// AA-1215: before hydration nothing is known: no write control (canWrite false), and no read-only note either.
const SERVER: AdminIdentity = { role: "", isAdmin: false, userName: "Content", roleName: "", viewing: false,
  readOnly: false, canWrite: false, tabs: null };

// Cache the client snapshot so useSyncExternalStore gets a stable reference between renders
// (it compares by identity; a fresh object each call would loop).
let cached: AdminIdentity | null = null;
function clientSnapshot(): AdminIdentity {
  if (cached) return cached;
  cached = readIdentity();
  return cached;
}

export function useAdminIdentity(): AdminIdentity {
  return useSyncExternalStore(EMPTY, clientSnapshot, () => SERVER);
}
