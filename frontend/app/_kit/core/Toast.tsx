// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
"use client";
// app/_kit/core/Toast.tsx
// AA-662 — toast notifications for the UI kit.
//
// Usage: wrap a page/section in <ToastProvider>, then call const toast = useToast(); toast.success(
// "Saved"). Success and info toasts auto-dismiss after `duration` ms (default 4000). This is scoped per-provider so
// a page that doesn't mount it won't crash — useToast throws a clear error if used outside one.
//
// AA-1199 (S300 audit Q7): an error toast never closes by itself (a 4 s error was gone before anyone read it): it
// stays until its close button is pressed, it is announced as an alert (role="alert"; the others are role="status"),
// and it may carry one action, e.g. toast.error("Could not save", { action: { label: "Retry", onClick: save } }).
// Pressing the action runs it and closes the toast. The second argument is still a plain number (the duration) for
// the existing calls; an error ignores it.

import { CheckCircle2, Info, X, XCircle } from "lucide-react";
import { createContext, useCallback, useContext, useMemo, useState } from "react";
import { K, RADIUS, sans } from "./tokens";
import { KIT_MESSAGES } from "./kit.messages";
import { useT } from "./useI18n";

type ToastTone = "success" | "error" | "info";

/** One button on the toast ("Retry", "Undo"). */
export type ToastAction = { label: string; onClick: () => void };

/** The second argument of a toast call: the duration in ms (0 = stays), or options. */
export type ToastOptions = number | { duration?: number; action?: ToastAction };

type ToastItem = { id: number; tone: ToastTone; message: string; action?: ToastAction };

type ToastApi = {
  show: (message: string, tone?: ToastTone, options?: ToastOptions) => void;
  success: (message: string, options?: ToastOptions) => void;
  error: (message: string, options?: ToastOptions) => void;
  info: (message: string, options?: ToastOptions) => void;
};

/** How long a toast stays (ms; 0 = until closed): an error always stays, the others default to 4 s. */
export function toastDuration(tone: ToastTone, options?: ToastOptions): number {
  if (tone === "error") return 0;
  const d = typeof options === "number" ? options : options?.duration;
  return d ?? 4000;
}

const ToastContext = createContext<ToastApi | null>(null);

export function useToast(): ToastApi {
  const ctx = useContext(ToastContext);
  if (!ctx) {
    throw new Error("useToast must be used within a <ToastProvider>");
  }
  return ctx;
}

const TONE_STYLE: Record<
  ToastTone,
  { bg: string; fg: string; border: string; icon: React.ReactNode }
> = {
  success: {
    bg: K.successSoft,
    fg: K.success,
    border: K.success,
    icon: <CheckCircle2 size={16} />,
  },
  error: {
    bg: K.dangerSoft,
    fg: K.danger,
    border: K.dangerBorder,
    icon: <XCircle size={16} />,
  },
  info: { bg: K.infoSoft, fg: K.info, border: K.info, icon: <Info size={16} /> },
};

let nextId = 1;

export function ToastProvider({ children }: { children: React.ReactNode }) {
  const tk = useT(KIT_MESSAGES);
  const [items, setItems] = useState<ToastItem[]>([]);

  const dismiss = useCallback((id: number) => {
    setItems((prev) => prev.filter((t) => t.id !== id));
  }, []);

  const show = useCallback(
    (message: string, tone: ToastTone = "info", options?: ToastOptions) => {
      const id = nextId++;
      const action = typeof options === "object" ? options.action : undefined;
      const duration = toastDuration(tone, options);
      setItems((prev) => [...prev, { id, tone, message, action }]);
      if (duration > 0) {
        setTimeout(() => dismiss(id), duration);
      }
    },
    [dismiss],
  );

  const api = useMemo<ToastApi>(
    () => ({
      show,
      success: (m, d) => show(m, "success", d),
      error: (m, d) => show(m, "error", d),
      info: (m, d) => show(m, "info", d),
    }),
    [show],
  );

  return (
    <ToastContext.Provider value={api}>
      {children}
      <div
        style={{
          position: "fixed",
          bottom: 20,
          right: 20,
          // AA-668 — above Drawer/Modal (10000): a toast fired from inside an open drawer (export,
          // publish, copy-lock hint) was painted under the drawer's backdrop.
          zIndex: 10001,
          display: "flex",
          flexDirection: "column",
          gap: 10,
          maxWidth: 380,
          fontFamily: sans,
        }}
      >
        {items.map((t) => {
          const s = TONE_STYLE[t.tone];
          return (
            <div
              key={t.id}
              role={t.tone === "error" ? "alert" : "status"}
              data-kit-toast={t.tone}
              style={{
                display: "flex",
                alignItems: "flex-start",
                gap: 10,
                padding: "11px 13px",
                borderRadius: RADIUS.md,
                background: K.card,
                border: `1px solid ${s.border}`,
                borderLeft: `3px solid ${s.border}`,
                boxShadow: "0 6px 20px rgba(0,0,0,0.10)",
                fontSize: 13,
                color: K.body,
              }}
            >
              <span style={{ color: s.fg, flexShrink: 0, marginTop: 1 }}>{s.icon}</span>
              <span style={{ flex: 1, lineHeight: 1.4 }}>{t.message}</span>
              {t.action && (
                <button
                  type="button"
                  onClick={() => {
                    dismiss(t.id);
                    t.action?.onClick();
                  }}
                  style={{
                    border: "none",
                    background: "transparent",
                    color: t.tone === "error" ? K.danger : K.accentDeep,
                    cursor: "pointer",
                    padding: 0,
                    fontFamily: sans,
                    fontSize: 13,
                    fontWeight: 600,
                    flexShrink: 0,
                    textDecoration: "underline",
                    textUnderlineOffset: 2,
                  }}
                >
                  {t.action.label}
                </button>
              )}
              <button
                type="button"
                onClick={() => dismiss(t.id)}
                aria-label={tk("dismiss")}
                style={{
                  border: "none",
                  background: "transparent",
                  color: K.muted2,
                  cursor: "pointer",
                  padding: 0,
                  lineHeight: 0,
                  flexShrink: 0,
                }}
              >
                <X size={15} />
              </button>
            </div>
          );
        })}
      </div>
    </ToastContext.Provider>
  );
}
