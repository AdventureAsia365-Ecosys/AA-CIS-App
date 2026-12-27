// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
"use client";
// app/_kit/core/useLeaveGuard.tsx
// AA-1238 — a page with unsaved changes asks before it is left. `useKitForm` calls it for every form; a page with its
// own state may call it alone: `const leaveDialog = useLeaveGuard(dirty)` and render `{leaveDialog}` once.
//
// What is caught, with no router in the kit (upstreamed from AA-Partner components/settings/UnsavedGuard.tsx):
//   - a link clicked anywhere in the app that opens another page in this tab: the kit confirm;
//   - Back / Forward, where the browser has the Navigation API: the same confirm;
//   - closing, reloading or leaving the site: the browser's own dialog.
// What is not: a page the app itself opens from code (router.push); ask before calling it.
//
// Several dirty forms on one page ask once: the guards share one list, and only the first dirty one asks.

import { useEffect, useMemo, useRef, type ReactNode } from "react";
import { FORM_MESSAGES } from "./form.messages";
import { useConfirm } from "./Modal";
import { useT } from "./useI18n";

type Guard = object;

/** The mounted guards with unsaved changes, oldest first, and whether the person has just chosen to leave. */
const page: { dirty: Guard[]; leaving: boolean } = { dirty: [], leaving: false };

function drop(guard: Guard) {
  page.dirty = page.dirty.filter((g) => g !== guard);
  if (page.dirty.length === 0) page.leaving = false; // the page was left (or saved): the next one asks again
}

/** The part of the Navigation API used here (not in every browser, nor in TypeScript's DOM types). */
interface NavigateEventLike extends Event {
  navigationType: string;
  destination: { key: string };
}
interface NavigationLike extends EventTarget {
  traverseTo: (key: string) => unknown;
}

/** True when going from `from` to `to` leaves the page inside this site (another path or query; not a #hash). */
export function leavesPage(from: string, to: string): boolean {
  const a = new URL(from);
  const b = new URL(to, from);
  return a.origin === b.origin && (a.pathname !== b.pathname || a.search !== b.search);
}

/** The same-site link a plain click opens in this tab, when it leads to another page. */
function leavingLink(event: MouseEvent): HTMLAnchorElement | null {
  const plain = event.button === 0 && ![event.metaKey, event.ctrlKey, event.shiftKey, event.altKey].some(Boolean);
  if (event.defaultPrevented || !plain || !(event.target instanceof Element)) return null;
  const link = event.target.closest<HTMLAnchorElement>("a[href]:not([download])");
  if (!link || !["", "_self"].includes(link.target)) return null;
  return leavesPage(window.location.href, link.href) ? link : null;
}

/** Listens while the guard is dirty; `ask` resolves to true when the person chooses to leave. */
function listen(guard: Guard, ask: () => Promise<boolean>): () => void {
  const asks = () => page.dirty[0] === guard && !page.leaving;
  const leave = async (go: () => void) => {
    if (!(await ask())) return;
    page.leaving = true;
    go();
  };
  const onClick = (event: MouseEvent) => {
    // A new click by the person after "leave" means that navigation did not happen: ask again.
    if (event.isTrusted) page.leaving = false;
    const link = asks() ? leavingLink(event) : null;
    if (!link) return;
    event.preventDefault();
    event.stopPropagation();
    // The link's own click again (a router link), or its address when the menu holding it has closed.
    void leave(() => (link.isConnected ? link.click() : window.location.assign(link.href)));
  };
  const onUnload = (event: BeforeUnloadEvent) => {
    if (asks()) event.preventDefault();
  };
  const navigation = (window as { navigation?: NavigationLike }).navigation;
  const onNavigate = (event: Event) => {
    const { navigationType, destination } = event as NavigateEventLike;
    if (navigationType !== "traverse" || !event.cancelable || !asks()) return;
    event.preventDefault();
    void leave(() => navigation?.traverseTo(destination.key));
  };
  window.addEventListener("click", onClick, true); // before React's own listeners (a router link)
  window.addEventListener("beforeunload", onUnload);
  navigation?.addEventListener("navigate", onNavigate);
  return () => {
    window.removeEventListener("click", onClick, true);
    window.removeEventListener("beforeunload", onUnload);
    navigation?.removeEventListener("navigate", onNavigate);
  };
}

/** Asks before the page is left while `dirty`. Render the returned dialog once. */
export function useLeaveGuard(dirty: boolean): ReactNode {
  const t = useT(FORM_MESSAGES);
  const { confirm, confirmDialog } = useConfirm();
  const request = useMemo(() => ({
    title: t("leaveTitle"), body: t("leaveBody"), confirmLabel: t("leave"), cancelLabel: t("stay"), destructive: true,
    testId: "kit-leave-confirm",
  }), [t]);
  const latest = useRef(request);
  useEffect(() => {
    latest.current = request;
  }, [request]);
  useEffect(() => {
    if (!dirty) return;
    const guard: Guard = {};
    page.dirty = [...page.dirty, guard];
    const stop = listen(guard, async () => (await confirm(latest.current)) !== null);
    return () => {
      stop();
      drop(guard);
    };
  }, [dirty, confirm]);
  return confirmDialog;
}
