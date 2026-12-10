"""AA-1299 (S309 decision D11) — the UX measurement harness: the workflow, the Playwright project and the journeys.

Static checks only (no browser, no network, no AWS): the workflow runs from main in environment ``e2e`` after a
successful admin deploy, shares the mailbox concurrency group, configures the mailbox role after every install step and
uploads the measurement files only (never a report, trace or auth state); the ``ux-measure`` project signs in through
the smoke setup with retries, traces and videos off; every journey spec watches writes and writes its result file;
journey ids are unique and named ``<app>.<task>``; the recorder writes the shared format ``ux-measure.v1``.
"""
from __future__ import annotations

import glob
import os
import re

import yaml

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
WORKFLOW = os.path.join(ROOT, ".github", "workflows", "ux-measure.yml")
CONFIG = os.path.join(ROOT, "playwright.config.ts")
JOURNEY = os.path.join(ROOT, "tests", "e2e", "ux-measure", "journey.ts")
SPECS = sorted(
    glob.glob(os.path.join(ROOT, "tests", "e2e", "ux-measure", "*.spec.ts"))
    + glob.glob(os.path.join(ROOT, "tests", "e2e", "admin-evidence", "ux-*.spec.ts"))
)


def _read(path: str) -> str:
    with open(path, encoding="utf-8") as f:
        return f.read()


def _workflow() -> dict:
    return yaml.safe_load(_read(WORKFLOW))


def _steps() -> list[dict]:
    return _workflow()["jobs"]["measure"]["steps"]


def test_workflow_runs_after_a_successful_admin_deploy_of_main_and_on_dispatch():
    wf = _workflow()
    on = wf.get("on", wf.get(True))  # PyYAML reads the bare key `on` as True
    assert on["workflow_run"]["workflows"] == ["Deploy Admin Dev"]
    assert on["workflow_run"]["branches"] == ["main"]
    assert "workflow_dispatch" in on
    assert "pull_request" not in on and "push" not in on
    job = wf["jobs"]["measure"]
    assert "github.ref == 'refs/heads/main'" in job["if"]
    assert "github.event.workflow_run.conclusion == 'success'" in job["if"]
    assert "github.event.workflow_run.head_branch == 'main'" in job["if"]
    assert job["environment"] == "e2e"
    assert job["concurrency"]["group"] == "e2e-cognito"
    assert job["concurrency"]["cancel-in-progress"] is False
    assert wf["permissions"] == {"contents": "read"}
    assert job["permissions"] == {"contents": "read", "id-token": "write"}


def test_a_fork_pull_request_deploy_run_never_starts_the_measurement():
    # "Deploy Admin Dev" also runs (build only) on pull_request: a fork PR from the fork's own `main` ends as success
    # with head_branch 'main'. The job checks out workflow_run.head_sha with id-token: write, so it must also require a
    # push event of this repository.
    job = _workflow()["jobs"]["measure"]
    cond = " ".join(job["if"].split())
    assert "github.event.workflow_run.event == 'push'" in cond
    assert "github.event.workflow_run.head_repository.full_name == github.repository" in cond


def test_the_install_step_runs_no_dependency_install_script():
    install = next(s for s in _steps() if s.get("name", "").startswith("Install dependencies"))
    assert "--ignore-scripts" in install["run"]


def test_the_mailbox_role_comes_after_every_install_step():
    names = [s.get("name", "") for s in _steps()]
    creds = next(i for i, n in enumerate(names) if "AWS credentials" in n)
    installs = [i for i, n in enumerate(names) if "Install" in n]
    assert installs and max(installs) < creds
    run = next(i for i, n in enumerate(names) if n == "Walk and measure the journeys")
    assert run > creds
    assert "--project=ux-measure" in _steps()[run]["run"]


def test_the_artifact_holds_the_measurement_files_only():
    upload = next(s for s in _steps() if s.get("uses", "").startswith("actions/upload-artifact@"))
    paths = [p.strip() for p in upload["with"]["path"].splitlines() if p.strip()]
    assert paths == ["tests/e2e/results/ux-measure/*.json", "tests/e2e/results/ux-measure/*.md"]
    text = _read(WORKFLOW)
    for forbidden in ("playwright-report", ".auth/", "trace.zip", "report.json"):
        assert forbidden not in upload["with"]["path"], forbidden
    # Agent-only switches never appear in a workflow (tests/unit/test_aa816_e2e_cis_admin.py keeps the general rule).
    assert not re.search(r"\bE2E(ADMIN|CS)\b", text)


def test_the_ux_measure_project_signs_in_through_the_smoke_setup_without_traces():
    cfg = _read(CONFIG)
    block = cfg[cfg.index("name: 'ux-measure'"):]
    block = block[: block.index("},\n    },") + 1]
    assert "dependencies: ['smoke-setup']" in block
    assert "retries: 0" in block
    for off in ("screenshot: 'off'", "trace: 'off'", "video: 'off'"):
        assert off in block, off
    assert "locale: 'en-US'" in block
    assert re.search(r"testIgnore:[^\n]*ux-measure", cfg), "the legacy chromium project must not run the journeys"


def test_every_journey_spec_watches_writes_and_writes_its_result():
    assert any(p.endswith("review-decision.spec.ts") for p in SPECS)
    assert any(p.endswith("ux-morning-check.spec.ts") for p in SPECS)
    ids: list[str] = []
    for path in SPECS:
        spec = _read(path)
        assert "guardWrites(" in spec, path
        assert "writeResults(" in spec, path
        assert "toEqual([])" in spec, f"{path} must fail on a write"
        found = re.findall(r"\bid: '([a-z]+\.[a-z_]+)'", spec)
        assert found, f"{path} names no journey id"
        ids.extend(found)
    assert len(ids) == len(set(ids)), ids


def test_the_agent_only_journey_is_opt_in():
    spec = _read(os.path.join(ROOT, "tests", "e2e", "admin-evidence", "ux-morning-check.spec.ts"))
    assert "test.skip(process.env.E2EADMIN !== '1'" in spec


def test_the_recorder_writes_the_shared_format():
    src = _read(JOURNEY)
    assert "export const UX_SCHEMA = 'ux-measure.v1';" in src
    # The result carries counts, times, names and paths: the step path is the pathname, never the query string.
    assert "new URL(url).pathname" in src and "<id>" in src
    assert "storageState" not in src and "cookies(" not in src
