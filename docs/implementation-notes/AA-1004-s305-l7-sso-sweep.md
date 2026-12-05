# AA-1004 S305 lane l7-sso-sweep: CIS run lines name the Identity Center profile

The tech lead's daily acc2 profile is `aa365-sso` (Identity Center, permission set AA-Admin) since S305; the MFA
IAM-user profile `aa365-admin` is the fallback. AA-CIS-Infra lets the Identity Center admin read the e2e mailbox
prefix `inbound-admin/` in the same wave, so the agent-only admin-evidence specs can run with it.

## Decisions

- Only run lines, skip messages and docstrings change: the specs and scripts take the profile from the environment
  (`AWS_PROFILE`), so no code path changes.
- `api/` comments and applied migrations that say "MFA admin role" stay: migrations are immutable and the comments
  describe the mailbox rule at the time; the Infra CONTEXT carries the current reader list.
- `tests/unit/test_aa899_openapi_export.py` and `test_aa998_no_acc1_runtime.py` keep `aa365-admin` as sample strings
  (env scrub, allowed-not-acc1 list): they are profile-agnostic.

## Changed

- `tests/e2e/admin-evidence/*.spec.ts` (run lines, skip messages), `tests/e2e/helpers/mailbox.ts`,
  `playwright.config.ts` (comments), `scripts/*.py` usage docstrings, `.claude/CLAUDE.md`,
  `.claude/skills/ecs-exec-pattern.md`, `.claude/agents/db-auditor.md`, `docs/llm/eval-runbook.md`.

## Tradeoffs

- None: text only.

## Should know

- Merge after the Infra PR of the wave is applied (until then the mailbox read is denied to `aa365-sso`;
  `AWS_PROFILE=aa365-admin` still works).
- No test needed: comments, docstrings and skip strings only; the existing unit guards (opt-in switches) still pass.
