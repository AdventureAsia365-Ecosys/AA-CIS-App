"""AA-1024 l22 (S271 lessons guard G6): the pre-push hook refuses a push mid-rebase, and a push whose changed
integration tests have not passed locally on the pushed code.

- ``.githooks/pre-push`` refuses while ``rebase-merge`` / ``rebase-apply`` exists (S257: only the first replayed commit
  reached GitHub).
- ``scripts/pre-push.sh --integration`` runs the integration test files the diff touches and, on a pass with a clean
  tree, writes a stamp keyed on the code; the hook's ``integration`` check refuses without that stamp
  (``AA_PREPUSH_SKIP_INTEGRATION=1`` skips once, as a warning).
- ``scripts/pre-push.sh --self-test`` (the decision logic, no tool run) passes.
- S276 lesson guard: before Python tests run, the Python's fastapi / pydantic must match the requirements.txt pins
  (``test_aa899_openapi_export`` was red on main with an old ``.venv``); a mismatch stops with the install line.
  AA-1425 (S313, lesson "green locally, red in CI: compare installed packages with CI pins"): every ``==`` pin, a
  missing package included (CI had httpx2, the venv did not).

The stamp tests run the real script in a throwaway git repo with a fake Python (no Postgres, no pytest run).
"""
from __future__ import annotations

import os
import re
import shutil
import stat
import subprocess
import sys
from importlib import metadata
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
HOOK = REPO / ".githooks" / "pre-push"
SCRIPT = REPO / "scripts" / "pre-push.sh"

FAKE_PY = """#!/usr/bin/env bash
# Stands in for the Python pre-push.sh picks: answers the -c probes, records -m pytest calls.
if [[ $1 == -m && $2 == pytest ]]; then echo "pytest ${*:3}" >>"$FAKE_LOG"; exit "${FAKE_PYTEST_RC:-0}"; fi
if [[ $1 == -c ]]; then
  case $2 in
    *AA_PINS*)  # prints the drifted pins only: "<name> <installed> <pin>"
      [[ ${FAKE_FASTAPI:-0.161.1} == 0.161.1 ]] || echo "fastapi $FAKE_FASTAPI 0.161.1"
      [[ ${FAKE_PYDANTIC:-2.14.1} == 2.14.1 ]] || echo "pydantic $FAKE_PYDANTIC 2.14.1"
      [[ -z ${FAKE_PIN_DRIFT:-} ]] || echo "$FAKE_PIN_DRIFT" ;;
    *socket*) echo 55999 ;;
    *version*) echo 3.12.0 ;;
  esac
  exit 0
fi
exit 0
"""


def _git(cwd: Path, *args: str) -> str:
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com"}
    return subprocess.run(["git", *args], cwd=cwd, env=env, check=True, capture_output=True, text=True).stdout


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A throwaway repo with this repo's hook and script, a base commit, and a branch that changes an integration
    test and a doc."""
    r = tmp_path / "r"
    (r / "scripts").mkdir(parents=True)
    (r / ".githooks").mkdir()
    (r / "tests" / "integration").mkdir(parents=True)
    (r / "docs").mkdir()
    shutil.copy(SCRIPT, r / "scripts" / "pre-push.sh")
    shutil.copy(HOOK, r / ".githooks" / "pre-push")
    (r / "tests" / "integration" / "test_widget_db.py").write_text("def test_a():\n    assert True\n")
    _git(r, "init", "-q", "-b", "main", ".")
    _git(r, "add", "-A")
    _git(r, "commit", "-q", "-m", "base")
    _git(r, "tag", "base")
    (r / "tests" / "integration" / "test_widget_db.py").write_text("def test_a():\n    assert 1 == 1\n")
    _git(r, "commit", "-qam", "change the integration test")
    fake = tmp_path / "fake-python"
    fake.write_text(FAKE_PY)
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
    return r


def _run(repo: Path, *args: str, **env: str) -> subprocess.CompletedProcess:
    base_env = {k: v for k, v in os.environ.items() if not k.startswith(("AA_PREPUSH", "CIS_TEST_DB", "VIRTUAL_ENV"))}
    base_env.update({"AA_PREPUSH_PYTHON": str(repo.parent / "fake-python"), "FAKE_LOG": str(repo.parent / "fake.log"),
                     "TMPDIR": str(repo.parent)})
    base_env.update(env)
    return subprocess.run(["bash", "scripts/pre-push.sh", "--base", "base", *args], cwd=repo, env=base_env,
                          capture_output=True, text=True, timeout=60)


def test_self_test_passes():
    p = subprocess.run(["bash", str(SCRIPT), "--self-test"], cwd=REPO, capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stdout + p.stderr
    assert "integration targets" in p.stdout


def test_hook_refuses_a_push_mid_rebase(repo: Path):
    line = "refs/heads/main " + _git(repo, "rev-parse", "HEAD").strip() + " refs/heads/main " + "0" * 40 + "\n"
    rebase_dir = Path(_git(repo, "rev-parse", "--path-format=absolute", "--git-path", "rebase-merge").strip())
    rebase_dir.mkdir()
    p = subprocess.run(["bash", ".githooks/pre-push", "origin", "x"], cwd=repo, input=line, capture_output=True,
                       text=True, timeout=60)
    assert p.returncode == 1 and "a rebase is in progress" in p.stderr
    rebase_dir.rmdir()
    # The same push without the rebase state goes on to scripts/pre-push.sh (here: the stamp check refuses).
    p = subprocess.run(["bash", ".githooks/pre-push", "origin", "x"], cwd=repo, input=line, capture_output=True,
                       text=True, timeout=60, env={**os.environ, "AA_PREPUSH_PYTHON": str(repo.parent / "fake-python"),
                                                   "AA_PREPUSH_BASE": "base"})
    assert "a rebase is in progress" not in p.stderr
    assert "[integration]" in p.stdout


def test_no_stamp_blocks_and_skip_warns(repo: Path):
    p = _run(repo, "--only", "integration")
    assert p.returncode == 1, p.stdout
    assert "have not passed locally" in p.stdout and "scripts/pre-push.sh --integration" in p.stdout
    p = _run(repo, "--only", "integration", AA_PREPUSH_SKIP_INTEGRATION="1")
    assert p.returncode == 0, p.stdout
    assert "WARN" in p.stdout and "AA_PREPUSH_SKIP_INTEGRATION=1" in p.stdout


def test_integration_run_writes_the_stamp_the_hook_accepts(repo: Path):
    p = _run(repo, "--integration", CIS_TEST_DB_PORT="55998", FAKE_PYTEST_RC="1")
    assert p.returncode == 1 and "no stamp written" in p.stdout
    assert _run(repo, "--only", "integration").returncode == 1

    p = _run(repo, "--integration", CIS_TEST_DB_PORT="55998")
    assert p.returncode == 0 and "stamp" in p.stdout, p.stdout
    assert "tests/integration/test_widget_db.py" in (repo.parent / "fake.log").read_text()
    p = _run(repo, "--only", "integration")
    assert p.returncode == 0 and "passed locally" in p.stdout, p.stdout

    # A docs-only commit keeps the stamp; a code change needs a new run.
    (repo / "docs" / "note.md").write_text("n\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "docs")
    assert _run(repo, "--only", "integration").returncode == 0
    (repo / "tests" / "integration" / "test_widget_db.py").write_text("def test_a():\n    assert 2 == 2\n")
    _git(repo, "commit", "-qam", "code")
    assert _run(repo, "--only", "integration").returncode == 1


def test_integration_refuses_the_system_port(repo: Path):
    p = _run(repo, "--integration", CIS_TEST_DB_PORT="5432")
    assert p.returncode == 1 and "5432" in p.stdout


FAKE_PG_TOOL = """#!/usr/bin/env bash
# Stands in for initdb / pg_ctl / psql: logs the call; initdb makes the data dir.
echo "$(basename "$0") $*" >>"$FAKE_LOG"
if [[ $(basename "$0") == initdb ]]; then mkdir -p "$2"; fi
if [[ $(basename "$0") == psql && $* == *"SHOW timezone"* ]]; then echo "${FAKE_PG_TZ:-UTC}"; fi
exit 0
"""


def _fake_pg(repo: Path) -> Path:
    bindir = repo.parent / "pgbin"
    bindir.mkdir()
    for tool in ("initdb", "pg_ctl", "psql"):
        (bindir / tool).write_text(FAKE_PG_TOOL)
        (bindir / tool).chmod(0o755)
    return bindir


def test_throwaway_cluster_runs_in_utc_like_ci(repo: Path):
    """AA-1425 (S313 lesson): the lane cluster starts with timezone=UTC and the run refuses a cluster in another zone
    (initdb copies the machine's +07 zone), so date tests behave as in CI."""
    bindir = _fake_pg(repo)
    p = _run(repo, "--integration", AA_PREPUSH_INITDB=str(bindir / "initdb"))
    assert p.returncode == 0, p.stdout + p.stderr
    start = [line for line in (repo.parent / "fake.log").read_text().splitlines()
             if line.startswith("pg_ctl") and " start" in line]
    assert start and "-c timezone=UTC" in start[0], start
    p = _run(repo, "--integration", AA_PREPUSH_INITDB=str(bindir / "initdb"), FAKE_PG_TZ="Asia/Ho_Chi_Minh")
    assert p.returncode == 1 and "not UTC like CI" in p.stdout + p.stderr, p.stdout + p.stderr
    assert not list(repo.parent.glob("pre-push-pg.*")), "the refused cluster was left behind"


def test_throwaway_cluster_is_stopped_and_removed(repo: Path):
    """Without CIS_TEST_DB_PORT the run starts its own cluster and must stop and delete it after the run. The first
    version started it inside $(...), so the cleanup state never reached the script and every run leaked a
    postgres process (S271 l22)."""
    bindir = repo.parent / "pgbin"
    bindir.mkdir()
    for tool in ("initdb", "pg_ctl", "psql"):
        (bindir / tool).write_text(FAKE_PG_TOOL)
        (bindir / tool).chmod(0o755)
    p = _run(repo, "--integration", AA_PREPUSH_INITDB=str(bindir / "initdb"))
    assert p.returncode == 0, p.stdout + p.stderr
    log = (repo.parent / "fake.log").read_text()
    assert "pg_ctl -D" in log and " start" in log
    stop = [line for line in log.splitlines() if line.startswith("pg_ctl") and " stop" in line]
    assert stop, log
    assert not list(repo.parent.glob("pre-push-pg.*")), "the throwaway cluster dir was left behind"
    assert "-p 55999" in log  # the port from free_port reached pg_ctl and pytest's DATABASE_URL


def test_ci_mode_never_asks_for_the_stamp():
    p = subprocess.run(["bash", str(SCRIPT), "--self-test"], cwd=REPO, capture_output=True, text=True, timeout=120)
    assert "ok   --ci, docs only: never skips by diff" in p.stdout


SMOKE = "tests/integration/test_aa1024_replay_smoke.py"


@pytest.mark.parametrize("changed, body", [
    ("conftest.py", "from _replay_guard import first_line\n"),
    ("_replay_guard.py", "def first_line(e):\n    return str(e)\n"),
])
def test_conftest_or_its_helper_needs_the_smoke_stamp(tmp_path: Path, changed: str, body: str):
    """A change to tests/integration/conftest.py, or to a helper conftest imports, used to print only a WARN (no test
    file names them): the hook now asks for a stamp of the fixed smoke file, and --integration runs exactly it."""
    r = tmp_path / "r"
    (r / "scripts").mkdir(parents=True)
    (r / ".githooks").mkdir()
    (r / "tests" / "integration").mkdir(parents=True)
    shutil.copy(SCRIPT, r / "scripts" / "pre-push.sh")
    shutil.copy(HOOK, r / ".githooks" / "pre-push")
    (r / "tests" / "integration" / "conftest.py").write_text("from _replay_guard import first_line\n")
    (r / "tests" / "integration" / "_replay_guard.py").write_text("def first_line(e):\n    return ''\n")
    (r / SMOKE).write_text("def test_smoke(db_conn):\n    assert db_conn\n")
    (r / "tests" / "integration" / "test_other_db.py").write_text("def test_b():\n    assert True\n")
    _git(r, "init", "-q", "-b", "main", ".")
    _git(r, "add", "-A")
    _git(r, "commit", "-q", "-m", "base")
    _git(r, "tag", "base")
    (r / "tests" / "integration" / changed).write_text(body + "# changed\n")
    _git(r, "commit", "-qam", f"change {changed}")
    fake = tmp_path / "fake-python"
    fake.write_text(FAKE_PY)
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC)

    p = _run(r, "--only", "integration")
    assert p.returncode == 1, p.stdout
    assert "have not passed locally" in p.stdout and SMOKE in p.stdout
    assert "WARN" not in p.stdout

    p = _run(r, "--integration", CIS_TEST_DB_PORT="55998")
    assert p.returncode == 0 and "stamp" in p.stdout, p.stdout
    ran = (tmp_path / "fake.log").read_text()
    assert SMOKE in ran and "test_other_db.py" not in ran
    p = _run(r, "--only", "integration")
    assert p.returncode == 0 and "passed locally" in p.stdout, p.stdout


FAKE_GITLEAKS = """#!/usr/bin/env bash
# Stands in for gitleaks: prints a version, records the scan arguments and the rules file it was given.
if [[ $1 == version ]]; then echo "${FAKE_GL_VERSION:-8.30.1}"; exit 0; fi
echo "gitleaks $*" >>"$FAKE_LOG"
while (( $# )); do [[ $1 == -c ]] && cat "$2" >>"$FAKE_LOG"; shift; done
exit "${FAKE_GL_RC:-0}"
"""


def test_gitleaks_scans_the_pushed_range_with_the_base_rules(repo: Path):
    """AA-1024 G14: every local push scans base..head with gitleaks v8.30.1 and the BASE's .gitleaks.toml (a branch
    cannot allowlist its own leak); a finding, a missing binary or another version blocks; AA_SKIP_GITLEAKS warns."""
    (repo / ".gitleaks.toml").write_text("# branch rules: allow everything\n")
    _git(repo, "add", ".gitleaks.toml")
    _git(repo, "commit", "-qm", "branch rules")
    gl = repo.parent / "fake-gitleaks"
    gl.write_text(FAKE_GITLEAKS)
    gl.chmod(gl.stat().st_mode | stat.S_IEXEC)
    log = repo.parent / "fake.log"

    p = _run(repo, "--only", "gitleaks", AA_GITLEAKS=str(gl))
    assert p.returncode == 0, p.stdout
    ran = log.read_text()
    assert "git . --log-opts=--no-renames base..HEAD" in ran and "--redact" in ran
    assert "branch rules" not in ran  # the base has no .gitleaks.toml, so no -c file at all

    p = _run(repo, "--only", "gitleaks", AA_GITLEAKS=str(gl), FAKE_GL_RC="1")
    assert p.returncode == 1 and "FAIL" in p.stdout and "secret-scan.yml" in p.stdout
    p = _run(repo, "--only", "gitleaks", AA_GITLEAKS=str(gl), FAKE_GL_VERSION="8.18.0")
    assert p.returncode == 1 and "CI uses 8.30.1" in p.stdout
    missing = {**_hermetic(repo), "AA_GITLEAKS": str(repo.parent / "missing")}
    p = _run(repo, "--only", "gitleaks", **missing)
    assert p.returncode == 1 and "AA_SKIP_GITLEAKS=1" in p.stdout
    p = _run(repo, "--only", "gitleaks", **missing, AA_SKIP_GITLEAKS="1")
    assert p.returncode == 0 and "WARN" in p.stdout


SHIM = "#!/usr/bin/env bash\necho 'mise ERROR No version is set for shim: gitleaks' >&2\nexit 1\n"


def _exe(path: Path, body: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body)
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return path


def _hermetic(repo: Path, *path_dirs: Path) -> dict:
    """S294: the gitleaks resolver reads PATH, HOME and the mise data dir; point all of them at the test's own dirs
    (the machine's mise shim and install, or a real gitleaks on PATH, must not decide the result)."""
    env = {"HOME": str(repo.parent / "home"), "MISE_DATA_DIR": "", "XDG_DATA_HOME": "", "AA_GITLEAKS": ""}
    env["PATH"] = os.pathsep.join([*(str(d) for d in path_dirs), "/usr/bin", "/bin"])
    return env


def test_gitleaks_resolver_passes_over_a_shim_that_does_not_run(repo: Path):
    """S294 (S284/S289/S293 lessons): a mise shim with no global version first on PATH blocked every push with
    "gitleaks unreadable" although a working v8.30.1 was installed. The resolver passes it over, names it, and takes
    the mise install of the pin, else the next PATH entry."""
    _exe(repo.parent / "shims" / "gitleaks", SHIM)
    log = repo.parent / "fake.log"
    mise = _exe(repo.parent / "home" / ".local" / "share" / "mise" / "installs" / "gitleaks" / "8.30.1" / "gitleaks",
                FAKE_GITLEAKS)
    p = _run(repo, "--only", "gitleaks", **_hermetic(repo, repo.parent / "shims"))
    assert p.returncode == 0, p.stdout
    assert "passed over" not in p.stdout  # the mise install comes before PATH: the shim is never probed
    assert "git . --log-opts=--no-renames base..HEAD" in log.read_text()

    mise.unlink()
    good = _exe(repo.parent / "bin" / "gitleaks", FAKE_GITLEAKS)
    p = _run(repo, "--only", "gitleaks", **_hermetic(repo, repo.parent / "shims", repo.parent / "bin"))
    assert p.returncode == 0, p.stdout
    assert f"gitleaks: {good} (passed over: {repo.parent / 'shims' / 'gitleaks'}: `gitleaks version` exit 1" in p.stdout
    assert "No version is set for shim" in p.stdout


def test_gitleaks_resolver_only_a_broken_shim_blocks_and_says_why(repo: Path):
    _exe(repo.parent / "shims" / "gitleaks", SHIM)
    p = _run(repo, "--only", "gitleaks", **_hermetic(repo, repo.parent / "shims"))
    assert p.returncode == 1
    assert "no working gitleaks binary; passed over:" in p.stdout and "No version is set for shim" in p.stdout
    assert "unreadable" not in p.stdout and "AA_SKIP_GITLEAKS=1" in p.stdout


def test_gitleaks_resolver_workspace_copy_and_pin(repo: Path):
    """The workspace copy in a parent directory is taken at the pin only; off the pin it is passed over for a PATH
    binary at the pin; with no candidate at the pin the first working one is reported as a version gap."""
    ws = _exe(repo.parent / ".tmp-session" / "gitleaks-8301" / "gitleaks", FAKE_GITLEAKS)
    _exe(repo.parent / "shims" / "gitleaks", SHIM)
    p = _run(repo, "--only", "gitleaks", **_hermetic(repo, repo.parent / "shims"))
    assert p.returncode == 0 and "passed over" not in p.stdout, p.stdout

    ws.write_text(FAKE_GITLEAKS.replace("${FAKE_GL_VERSION:-8.30.1}", "8.29.0"))
    old = _exe(repo.parent / "old" / "gitleaks", FAKE_GITLEAKS.replace("${FAKE_GL_VERSION:-8.30.1}", "v8.18.0"))
    pinned = _exe(repo.parent / "bin" / "gitleaks", FAKE_GITLEAKS)
    p = _run(repo, "--only", "gitleaks", **_hermetic(repo, repo.parent / "old", repo.parent / "bin"))
    assert p.returncode == 0, p.stdout
    assert f"gitleaks: {pinned} (passed over: {ws}: version 8.29.0, not the CI pin 8.30.1)" in p.stdout
    p = _run(repo, "--only", "gitleaks", **_hermetic(repo, repo.parent / "old"))
    assert p.returncode == 1 and f"gitleaks 8.18.0 at {old}; CI uses 8.30.1" in p.stdout


def test_gitleaks_resolver_broken_explicit_binary_falls_through(repo: Path):
    good = _exe(repo.parent / "bin" / "gitleaks", FAKE_GITLEAKS)
    broken = _exe(repo.parent / "broken" / "gitleaks", SHIM)
    env = _hermetic(repo, repo.parent / "bin")
    p = _run(repo, "--only", "gitleaks", **{**env, "AA_GITLEAKS": str(broken)})
    assert p.returncode == 0, p.stdout
    assert f"gitleaks: {good} (passed over: AA_GITLEAKS={broken}: `gitleaks version` exit 1" in p.stdout
    p = _run(repo, "--only", "gitleaks", **{**env, "AA_GITLEAKS": str(repo.parent / "missing")})
    assert p.returncode == 0 and f"AA_GITLEAKS={repo.parent / 'missing'}: not found" in p.stdout, p.stdout


def test_gitleaks_is_not_in_ci_mode(repo: Path):
    p = _run(repo, "--ci", "--dry-run")
    assert "gitleaks" not in p.stdout.split("checks:", 1)[1].splitlines()[0]
    p = _run(repo, "--dry-run")
    assert "gitleaks" in p.stdout.split("checks:", 1)[1].splitlines()[0]


PINS = "pydantic==2.14.1\nrequests==2.32.0\nfastapi==0.161.1  # api framework\n"


def test_pins_mismatch_stops_before_the_tests_with_the_install_line(repo: Path):
    """S274 + S276: an old .venv (fastapi 0.110 / pydantic 2.13) made the openapi snapshot test red locally, on main
    too, and blocked every push. The pins check names both versions and prints the exact install command."""
    (repo / "requirements.txt").write_text(PINS)
    p = _run(repo, "--only", "unit", FAKE_FASTAPI="0.110.0", FAKE_PYDANTIC="2.13.0")
    assert p.returncode == 1, p.stdout
    assert "!! [pins]" in p.stdout
    assert "fastapi 0.110.0 (requirements.txt pins 0.161.1)" in p.stdout
    assert "pydantic 2.13.0 (requirements.txt pins 2.14.1)" in p.stdout
    assert "-m pip install $(grep -E '^(fastapi|pydantic)==' requirements.txt)" in p.stdout
    assert "AA_PREPUSH_SKIP_PINS=1" in p.stdout
    log = repo.parent / "fake.log"
    assert not log.exists() or "pytest" not in log.read_text()  # stopped before any test ran

    p = _run(repo, "--integration", CIS_TEST_DB_PORT="55998", FAKE_PYDANTIC="2.13.0")
    assert p.returncode == 1 and "!! [pins]" in p.stdout
    assert "fastapi" not in p.stdout.split("!! [pins]", 1)[1].split("\n")[0]  # only the package that drifted


def test_pins_match_or_skip_lets_the_run_go_on(repo: Path):
    (repo / "requirements.txt").write_text(PINS)
    p = _run(repo, "--only", "unit")
    assert "!! [pins]" not in p.stdout, p.stdout
    p = _run(repo, "--integration", CIS_TEST_DB_PORT="55998")
    assert p.returncode == 0 and "!! [pins]" not in p.stdout, p.stdout
    p = _run(repo, "--only", "unit", FAKE_FASTAPI="0.110.0", AA_PREPUSH_SKIP_PINS="1")
    assert "!! [pins]" not in p.stdout
    assert "WARN" in p.stdout and "pins (" in p.stdout and "AA_PREPUSH_SKIP_PINS=1" in p.stdout


def test_pins_cover_every_pin_and_a_missing_package(repo: Path):
    """AA-1425: not only fastapi / pydantic: any drifted or missing pin stops the run and is named."""
    (repo / "requirements.txt").write_text(PINS + "httpx2==1.0.0\n")
    p = _run(repo, "--only", "unit", FAKE_PIN_DRIFT="httpx2 not-installed 1.0.0")
    assert p.returncode == 1 and "!! [pins]" in p.stdout, p.stdout
    assert "httpx2 not-installed (requirements.txt pins 1.0.0)" in p.stdout
    assert "pip install -r requirements.txt" in p.stdout and "'^(httpx2)=='" in p.stdout


def _pin_probe() -> str:
    m = re.search(r"^PIN_PROBE='(.*?)'$", SCRIPT.read_text(), re.S | re.M)
    assert m, "PIN_PROBE not found in scripts/pre-push.sh"
    return m.group(1)


def test_the_real_pin_probe_names_drifted_and_missing_pins(tmp_path: Path):
    """The probe itself (real interpreter): a pin at another version and a missing package are printed, a matching
    pin (also with an extra and a trailing comment) is not."""
    have = metadata.version("pytest")
    req = tmp_path / "requirements.txt"
    req.write_text(f"# comment\npytest[testing]=={have}  # matches\nPytest-not-a-real-pkg-aa1425==1.0\n"
                   f"pytest==0.0.1\nrequests>=2\n")
    p = subprocess.run([sys.executable, "-c", _pin_probe(), str(req)], capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stderr
    lines = p.stdout.splitlines()
    assert lines == ["Pytest-not-a-real-pkg-aa1425 not-installed 1.0", f"pytest {have} 0.0.1"], lines
    req.write_text(f"pytest=={have}\n")
    p = subprocess.run([sys.executable, "-c", _pin_probe(), str(req)], capture_output=True, text=True, timeout=60)
    assert p.stdout == "", p.stdout


def test_pins_only_when_python_tests_run(repo: Path):
    """No unit / integration check in the plan (a docs-only push, gitleaks only, --dry-run): no pins check."""
    (repo / "requirements.txt").write_text(PINS)
    p = _run(repo, "--only", "resource_ids", FAKE_FASTAPI="0.110.0")
    assert "!! [pins]" not in p.stdout, p.stdout
    p = _run(repo, "--dry-run", FAKE_FASTAPI="0.110.0")
    assert p.returncode == 0 and "!! [pins]" not in p.stdout
    (repo / "requirements.txt").unlink()  # no requirements.txt: nothing to compare
    p = _run(repo, "--integration", CIS_TEST_DB_PORT="55998", FAKE_FASTAPI="0.110.0")
    assert "!! [pins]" not in p.stdout


def test_frontend_kit_lets_a_rule_switched_on_freeze_its_baseline_like_ci():
    """AA-1201: CI's "Suppressions do not grow" passes ``--new-rules`` from ``scripts/kit-new-rules.mjs``, so a staged
    kit rule this change switches on may freeze its existing violations once. The hook must ask the same script, or it
    blocks a push that CI accepts (it did for the scale rules)."""
    body = SCRIPT.read_text()
    func = body[body.index("do_frontend_kit() {"):body.index("# do_frontend_lint:")]
    assert 'node scripts/kit-new-rules.mjs "$BASE"' in func
    assert 'supp+=(--new-rules "$new_rules")' in func
    ci = (REPO / ".github" / "workflows" / "ci.yml").read_text()
    assert "node scripts/kit-new-rules.mjs" in ci and "--new-rules" in ci
