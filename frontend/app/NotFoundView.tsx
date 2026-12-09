"use client";
// app/NotFoundView.tsx — the client part of app/not-found.tsx: the admin language provider (its store holds functions,
// so a server file cannot pass it) around the kit PageNotFound in a PageFrame.
import { I18nProvider } from "./_kit/core/useI18n";
import { PageNotFound } from "./_kit/core/PageNotFound";
import { langStore } from "./_kit/i18n";

export function NotFoundView() {
  return (
    <I18nProvider store={langStore}>
      <PageNotFound homeHref="/" frame />
    </I18nProvider>
  );
}
