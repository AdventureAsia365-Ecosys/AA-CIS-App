#!/usr/bin/env python3
"""Refuse a deploy that would silently drop a runtime env var or secret of a running ECS service (AA-1425).

Deploy Dev copies the LATEST revision of each family and only changes the image. A Terraform apply that touches an ECS
task definition registers a new latest revision from its template, so a flag set by hand on the running revision is
gone from it: after apply #368 the worker's next deploy would have dropped `S1_WRITER_V2` and moved the S1 wave back
to writer v1 without a word (lesson S250, AA-835 / AA-645).

For each family (= service name) this compares, per container, the env var and secret NAMES of the family's latest
revision with those of the revision the service runs. A name the running revision has and the latest lacks fails the
job BEFORE any update-service. Names the latest adds are fine. A service that is not there yet (a first rollout) is
skipped. Values are never read into the log: names only.

When the removal is intended (Terraform dropped the variable on purpose), re-run Deploy Dev by hand with the input
`override_dropped_env` = the reason; it prints a warning instead. Otherwise put the name back: add it to the Terraform
template (AA-CIS-Infra modules/ecs), or register the running revision's env again before the deploy.

Run: python3 .github/scripts/ecs_env_guard.py --cluster C [--override "reason"] FAMILY [FAMILY ...]
Exit 0 = nothing dropped (or overridden), 1 = a name would be dropped or an AWS call failed. Stdlib only; the AWS CLI
does the calls. Tests: tests/unit/test_aa1425_ecs_env_guard.py.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import ecs_smoke_rollback as esr  # noqa: E402  (aws_cli, scrub, td_ref, describe_service)


def container_names(task_definition: dict) -> dict[str, set[str]]:
    """container name -> its env var and secret names."""
    out = {}
    for c in task_definition.get("containerDefinitions") or []:
        names = {e["name"] for e in c.get("environment") or [] if e.get("name")}
        names |= {s["name"] for s in c.get("secrets") or [] if s.get("name")}
        out[c.get("name", "?")] = names
    return out


def dropped(running: dict, latest: dict) -> dict[str, list[str]]:
    """Per container of the running task definition: the names the latest revision lacks (a container the latest no
    longer has counts all its names)."""
    new = container_names(latest)
    out = {}
    for container, names in container_names(running).items():
        gone = sorted(names - new.get(container, set()))
        if gone:
            out[container] = gone
    return out


def describe_td(aws: esr.Aws, td: str) -> dict:
    data = aws(["ecs", "describe-task-definition", "--task-definition", td])
    return (data or {}).get("taskDefinition") or {}


def check(aws: esr.Aws, cluster: str, family: str) -> tuple[dict[str, list[str]], str]:
    """(dropped names per container, "running <ref> / latest <ref>"). An absent or inactive service drops nothing."""
    try:
        svc = esr.describe_service(aws, cluster, family)
    except esr.Refused:
        return {}, "no active service yet: skipped"
    running_ref = svc.get("taskDefinition") or ""
    latest = describe_td(aws, family)
    where = f"running {esr.td_ref(running_ref)}, latest {esr.td_ref(latest.get('taskDefinitionArn', '?'))}"
    return dropped(describe_td(aws, running_ref), latest), where


def main(argv: list[str] | None = None, aws: esr.Aws = esr.aws_cli) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    ap.add_argument("--cluster", required=True)
    ap.add_argument("--override", default="", help="reason to deploy although a name would be dropped")
    ap.add_argument("families", nargs="+", help="task definition families (= service names)")
    a = ap.parse_args(argv)
    bad = False
    for family in a.families:
        try:
            gone, where = check(aws, a.cluster, family)
        except esr.AwsError as e:
            print(f"::error::env guard: {esr.scrub(str(e))}")
            return 1
        if not gone:
            print(f"env guard: {family} keeps every env / secret name ({where})")
            continue
        names = "; ".join(f"{c}: {', '.join(n)}" for c, n in gone.items())
        msg = (f"env guard: the latest revision of {family} lacks env / secret names the running one has ({where}): "
               f"{names}. Deploy Dev copies the latest revision, so these would be dropped. Put them back (Terraform "
               "template in AA-CIS-Infra modules/ecs, or register the running revision's env again)")
        if a.override.strip():
            print(f"::warning::{msg}; overridden: {a.override.strip()[:200]}")
        else:
            print(f"::error::{msg}, or re-run Deploy Dev by hand with override_dropped_env = the reason")
            bad = True
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
