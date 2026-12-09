"""AA-1271: a red Release Please run on main is visible as one open GitHub issue (label release-please-red).

The S300 audit found a release job red for days with no issue and no tag. release-please.yml now has a job "report"
that opens the issue on the first red run of main, comments on each further red run and closes it on the next green
one; a workflow_dispatch input "drill" fails the release job on purpose (before any token is minted) to test it once.
The workflow is read as text (no YAML parser in the test dependencies), like the AA-891 release tests.
"""

from __future__ import annotations

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
TEXT = (REPO / ".github" / "workflows" / "release-please.yml").read_text(encoding="utf-8")
RELEASE_JOB, REPORT_JOB = TEXT.split("\njobs:\n", 1)[1].split("\n  report:\n", 1)


def test_drill_is_an_opt_in_boolean_dispatch_input():
    on_block = TEXT.split("\non:\n", 1)[1].split("\npermissions:", 1)[0]
    assert re.search(
        r"  workflow_dispatch:\n    inputs:\n      drill:\n        description: [^\n]+\n"
        r"        type: boolean\n        default: false\n",
        on_block,
    ), on_block


def test_drill_step_runs_first_and_only_on_the_input():
    steps = RELEASE_JOB.split("    steps:\n", 1)[1]
    first = re.search(r"      - name: ([^\n]+)", steps)
    assert first and first.group(1) == "Drill (fail on purpose)", steps[:200]
    drill = steps.split("      - name: ", 2)[1]
    assert "if: ${{ inputs.drill }}" in drill
    assert "exit 1" in drill


def test_github_token_writes_only_issues_and_only_in_the_report_job():
    assert re.search(r"\npermissions:\n  contents: read\n", TEXT)
    assert "github.token" not in RELEASE_JOB and "secrets.GITHUB_TOKEN" not in TEXT
    assert "GH_TOKEN: ${{ github.token }}" in REPORT_JOB
    perms = REPORT_JOB.split("    permissions:\n", 1)[1].split("    env:\n", 1)[0]
    assert perms == "      issues: write\n", perms
    assert "actions/checkout" not in REPORT_JOB


def test_report_job_keeps_one_issue_for_main():
    assert "    needs: release-please\n" in REPORT_JOB
    assert "if: ${{ !cancelled() && github.ref == 'refs/heads/main' }}" in REPORT_JOB
    assert "RESULT: ${{ needs.release-please.result }}" in REPORT_JOB
    script = REPORT_JOB.split("        run: |\n", 1)[1]
    assert '[ "$RESULT" = "skipped" ] && exit 0' in script
    assert "gh issue list --label release-please-red --state open" in script
    assert 'gh issue close "$N"' in script.split('if [ "$RESULT" = "success" ]; then', 1)[1].split("exit 0", 1)[0]
    assert 'gh issue comment "$N"' in script
    assert 'gh issue create --title "$TITLE" --label release-please-red' in script
    assert "gh label create release-please-red" in script
