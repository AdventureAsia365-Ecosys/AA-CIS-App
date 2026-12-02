// AA-998 — accounts are shown by their AWS account ID, never by the internal key.
import { test } from "node:test";
import assert from "node:assert/strict";
import {
  LLM_ACCOUNT, MAIN_ACCOUNT, RETIRED_ACCOUNT, VENDOR_CONNECTION_LABELS, accountLabel, accountName, extraLiveAccounts,
  isLiveAccount, withAccountNames,
} from "./awsAccounts.ts";

// AWS documentation example accounts (the resource-ID check allows them).
const DIR = {
  [MAIN_ACCOUNT]: { account_id: "111122223333", name: "111122223333", label: "111122223333 (main infrastructure)", role: "main infrastructure" },
  [LLM_ACCOUNT]: { account_id: "444455556666", name: "444455556666", label: "444455556666 (LLM)", role: "LLM" },
  [RETIRED_ACCOUNT]: { account_id: null, name: "Retired account", label: "Retired account", role: "history" },
};
const KEY = /acc[0-9]/;

test("live keys show the account ID", () => {
  assert.equal(accountName(LLM_ACCOUNT, DIR), "444455556666");
  assert.equal(accountLabel(MAIN_ACCOUNT, DIR), "111122223333 (main infrastructure)");
});

test("before the directory loads a live key shows a neutral name, never the key", () => {
  assert.equal(accountName(LLM_ACCOUNT), "AWS account");
  assert.doesNotMatch(accountLabel(LLM_ACCOUNT), KEY);
});

test("any other stored key is the retired account, with no ID", () => {
  for (const k of [RETIRED_ACCOUNT, "acc9", "something-old"]) {
    assert.equal(accountName(k, DIR), "Retired account");
    assert.equal(accountLabel(k, DIR), "Retired account");
  }
});

test("a vendor-API connection is named by its vendor, never 'Retired account' (gateway S6)", () => {
  assert.equal(accountName("openai-direct", DIR), "OpenAI API");
  assert.equal(accountLabel("anthropic-direct", DIR), "Anthropic API");
  assert.equal(accountName("openai-direct"), "OpenAI API");          // no directory needed
  assert.deepEqual(Object.keys(VENDOR_CONNECTION_LABELS).sort(), ["anthropic-direct", "openai-direct"]);
  assert.equal(accountName("constructor", DIR), "Retired account");  // own keys only, not the prototype's
});

test("no account shows nothing", () => {
  for (const k of [null, undefined, "", "unknown", "none"]) assert.equal(accountName(k, DIR), "");
});

test("JSON views get names for account fields only", () => {
  const out = withAccountNames({ account: LLM_ACCOUNT, nested: [{ account_route: MAIN_ACCOUNT }], note: LLM_ACCOUNT,
                                 satellite_account: "x" }, DIR);
  assert.deepEqual(out, { account: "444455556666", nested: [{ account_route: "111122223333" }], note: LLM_ACCOUNT,
                          satellite_account: "x" });
});

// AA-1095 — another Bedrock satellite comes from the directory (a registry row), never a key in the UI code.
const SAT = "sat-payer";
const DIR_PLUS = {
  ...DIR,
  [SAT]: { account_id: "777788889999", name: "777788889999", label: "777788889999 (LLM)", role: "LLM" },
};

test("a satellite the directory lists is live and named by its ID with the LLM role", () => {
  assert.equal(isLiveAccount(SAT, DIR_PLUS), true);
  assert.equal(accountName(SAT, DIR_PLUS), "777788889999");
  assert.equal(accountLabel(SAT, DIR_PLUS), "777788889999 (LLM)");
  assert.deepEqual(extraLiveAccounts(DIR_PLUS), [SAT]);
});

test("without the directory row the satellite key stays the retired account", () => {
  assert.equal(isLiveAccount(SAT, DIR), false);
  assert.equal(isLiveAccount(SAT), false);
  assert.equal(accountName(SAT, DIR), "Retired account");
  assert.deepEqual(extraLiveAccounts(DIR), []);
  assert.deepEqual(extraLiveAccounts(null), []);
  assert.equal(isLiveAccount(RETIRED_ACCOUNT, DIR_PLUS), false);
});

// AA-1220: account keys inside free text and status connection keys.
import { connectionKeyLabel, hasAccountKey, withAccountIds } from "./awsAccounts.ts";

test("withAccountIds replaces every account key in a text", () => {
  const dir = { acc2: { account_id: "111122223333", name: "111122223333", label: null, role: "main" },
                acc3: { account_id: "444455556666", name: "444455556666", label: null, role: "llm" },
                acc1: { account_id: "777788889999", name: "777788889999", label: null, role: "llm" } };
  const k = (n) => "acc" + n;
  assert.equal(withAccountIds(`${k(3)} Bedrock (main chat account)`, dir), "444455556666 Bedrock (main chat account)");
  assert.equal(withAccountIds(`gpt-6-luna@${k(1)}`, dir), "gpt-6-luna@777788889999");
  assert.equal(withAccountIds(`${k(2)} MTD and ${k(3)} gross`, dir), "111122223333 MTD and 444455556666 gross");
  assert.equal(withAccountIds(`ai_in_aws_${k(2)}_usd stays`, dir), `ai_in_aws_${k(2)}_usd stays`);
  assert.equal(withAccountIds(`${k(2)} before the directory`, undefined), "AWS account before the directory");
  assert.equal(withAccountIds("accent and account", dir), "accent and account");
  assert.equal(hasAccountKey(`x-${k(2)}-usw2`), true);
  assert.equal(hasAccountKey("account"), false);
});

test("connectionKeyLabel names a status connection by provider and account ID", () => {
  const dir = { acc1: { account_id: "777788889999", name: "777788889999", label: null, role: "llm" } };
  assert.equal(connectionKeyLabel("bedrock:" + "acc1", dir), "Bedrock · 777788889999");
  assert.equal(connectionKeyLabel("openai", dir), "OpenAI");
  assert.equal(connectionKeyLabel("bedrock:" + "acc2", undefined), "Bedrock · AWS account");
});
