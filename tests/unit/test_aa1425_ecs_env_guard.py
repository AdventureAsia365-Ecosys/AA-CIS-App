"""AA-1425 (S313 lessons guard; lesson S250, AA-835 / AA-645): Deploy Dev never drops a runtime env var unnoticed.

Deploy Dev copies the latest revision of each family; a Terraform apply registers a latest revision from its template
without the flags set by hand on the running one (worker :379 had no ``S1_WRITER_V2``). ``.github/scripts/
ecs_env_guard.py`` compares the env / secret names of both and fails before any update-service. Here it runs against a
fake AWS; the workflow test pins where the step sits and the override input.
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[2]
SCRIPTS = REPO / ".github" / "scripts"
sys.path.insert(0, str(SCRIPTS))
_spec = importlib.util.spec_from_file_location("ecs_env_guard", SCRIPTS / "ecs_env_guard.py")
guard = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(guard)

ARN = "arn:aws:ecs:us-west-1:123456789012:task-definition/"
WORKER = "app-dev-worker"


def _td(rev: int, env: list[str], secrets: list[str] = (), container: str = "worker") -> dict:
    return {"taskDefinitionArn": f"{ARN}{WORKER}:{rev}",
            "containerDefinitions": [{"name": container, "environment": [{"name": n, "value": "x"} for n in env],
                                      "secrets": [{"name": n, "valueFrom": "y"} for n in secrets]}]}


class FakeAws:
    def __init__(self, running: dict, latest: dict, active: bool = True):
        self.running, self.latest, self.active = running, latest, active

    def __call__(self, args: list[str]):
        if args[:2] == ["ecs", "describe-services"]:
            svc = {"status": "ACTIVE", "taskDefinition": self.running["taskDefinitionArn"]} if self.active else None
            return {"services": [svc] if svc else []}
        if args[:2] == ["ecs", "describe-task-definition"]:
            td = args[args.index("--task-definition") + 1]
            return {"taskDefinition": self.latest if td == WORKER else self.running}
        raise AssertionError(args)


RUN = _td(378, ["ENVIRONMENT", "S1_WRITER_V2"], ["DATABASE_URL"])


def test_a_latest_revision_without_a_running_flag_fails(capsys):
    aws = FakeAws(RUN, _td(379, ["ENVIRONMENT"], ["DATABASE_URL"]))
    assert guard.main(["--cluster", "c", WORKER], aws=aws) == 1
    out = capsys.readouterr().out
    assert "::error::" in out and "worker: S1_WRITER_V2" in out
    assert f"running {WORKER}:378, latest {WORKER}:379" in out and "123456789012" not in out   # public log


def test_a_dropped_secret_name_fails_too():
    aws = FakeAws(RUN, _td(379, ["ENVIRONMENT", "S1_WRITER_V2"]))
    assert guard.main(["--cluster", "c", WORKER], aws=aws) == 1


@pytest.mark.parametrize("latest", [
    _td(379, ["ENVIRONMENT", "S1_WRITER_V2"], ["DATABASE_URL"]),                # equal name sets
    _td(379, ["ENVIRONMENT", "S1_WRITER_V2", "NEW_FLAG"], ["DATABASE_URL"]),    # an added name is fine
    _td(379, ["ENVIRONMENT", "DATABASE_URL"], ["S1_WRITER_V2"]),                # env <-> secret moves keep the name
])
def test_equal_or_larger_name_sets_pass(latest):
    assert guard.main(["--cluster", "c", WORKER], aws=FakeAws(RUN, latest)) == 0


def test_an_override_reason_turns_it_into_a_warning(capsys):
    aws = FakeAws(RUN, _td(379, ["ENVIRONMENT"], ["DATABASE_URL"]))
    assert guard.main(["--cluster", "c", "--override", "flag removed on purpose", WORKER], aws=aws) == 0
    out = capsys.readouterr().out
    assert "::warning::" in out and "flag removed on purpose" in out and "::error::" not in out


def test_a_missing_service_is_skipped_and_an_aws_error_fails():
    assert guard.main(["--cluster", "c", WORKER], aws=FakeAws(RUN, RUN, active=False)) == 0

    def broken(args):
        raise guard.esr.AwsError("aws ecs describe-services failed: AccessDenied")
    assert guard.main(["--cluster", "c", WORKER], aws=broken) == 1


def test_deploy_dev_runs_the_guard_before_any_update_service():
    wf = yaml.safe_load((REPO / ".github" / "workflows" / "deploy-dev.yml").read_text(encoding="utf-8"))
    steps = wf["jobs"]["deploy"]["steps"]
    names = [s.get("name", "") for s in steps]
    i = names.index("No runtime env name is dropped by this roll")
    assert i < names.index("Deploy api") and i < names.index("Deploy worker")
    run = steps[i]["run"]
    assert "ecs_env_guard.py" in run and '"$ECS_SERVICE"' in run and '"$ECS_WORKER_SERVICE"' in run
    assert "override_dropped_env" in steps[i]["env"]["OVERRIDE"]
    on = wf.get("on", wf.get(True))
    assert "override_dropped_env" in on["workflow_dispatch"]["inputs"]
