"use client";
// AA-998 — the AWS account directory (account key → account ID) for every admin page that names an account.
// One request per session (the IDs do not change while a page is open); pages render "AWS account" until it loads.
import { useQuery } from "@tanstack/react-query";
import { apiGet, useLang } from "../../_kit";
import { AWS_ACCOUNT_MESSAGES } from "@/lib/awsAccounts.messages";
import { useCallback } from "react";
import { withAccountIds, type AccountText, type AwsAccounts, type AwsAccountsResp } from "@/lib/awsAccounts";

export function useAwsAccounts(): AwsAccounts | undefined {
  const q = useQuery({
    queryKey: ["aws-accounts"],
    queryFn: () => apiGet<AwsAccountsResp>("/api/admin/aws-accounts"),
    staleTime: Infinity,
    gcTime: Infinity,
    retry: false,
  });
  return q.data?.accounts;
}

/** AA-994: the words accountName() / accountLabel() use, in the UI language (pass as their last argument). */
export function useAccountText(): AccountText {
  return AWS_ACCOUNT_MESSAGES[useLang()];
}

/** AA-1220: a function that shows free text from elsewhere (a connection or deployment key, repo Markdown, a registry
 *  row) with every internal account key replaced by the account ID (lib/awsAccounts withAccountIds). */
export function useAccountIds(): (text: string) => string {
  const dir = useAwsAccounts();
  const words = useAccountText();
  return useCallback((text: string) => withAccountIds(text, dir, words), [dir, words]);
}
