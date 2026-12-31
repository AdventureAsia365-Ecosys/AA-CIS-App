#!/usr/bin/env bash
# AA-993 H1 (design D5): run this repo's CI checks locally before a push.
#
# Every command here is copied from .github/workflows/ci.yml (jobs Lint, Unit Tests, Frontend Lint, Frontend Build).
# When ci.yml changes, change the matching CI_CMD entry below in the same PR.
#
# Modes
#   (default) fast  checks picked from `git diff --name-only <base>...<head>`; flake8 on the changed files only,
#                   unit tests of the changed files (importers, tests that name the file, a changed conftest's tree)
#                   plus the files that failed last time (both capped); never `next build`.
#   --full          the exact CI Unit Tests command (with coverage) + coverage ratchet, flake8 on the whole CI scope.
#                   AA_PREPUSH=full in the environment does the same.
#   --ci            reserved for H2 (CI calls `scripts/pre-push.sh --full --ci`): never skips by diff, and a missing
#                   node_modules is a failure instead of a skip. A missing Python tool (flake8 + flake8-bugbear,
#                   pytest) is a failure in every mode.
#   --integration   AA-1024 l22 (G6): run the integration test files the diff touches (changed tests/integration/test_*.py,
#                   the tests that name a changed migration or import a changed integration helper, and a fixed smoke
#                   file when conftest.py or a helper it imports changed) on a throwaway
#                   Postgres: the port in CIS_TEST_DB_PORT when set (never 5432), else a cluster made with initdb under
#                   $TMPDIR and removed after. A pass on a clean tree writes a stamp for this code; the hook (every mode
#                   but --ci) then blocks a push whose changed integration tests have no stamp. Skip once, visibly:
#                   AA_PREPUSH_SKIP_INTEGRATION=1 git push (say so in the PR body).
#   frontend_node   AA-1449 (S316): when frontend/ changed, every `node --test` line of ci.yml and admin-routes.yml
#                   (read from the workflow files at run time, so the list never drifts), run in frontend/; before, a
#                   node test only CI ran turned a lane red a queue round later. Needs frontend/node_modules (SKIP
#                   outside --ci without it, like frontend_tsc).
#   --self-test     runs the decision logic on fixture diffs; invokes no lint/test tool.
#   --select-only   AA-1136: print the test files fast mode and --integration would pick for the changes vs the base,
#                   committed or not ("unit <path>" / "integration <path>" lines, "note <text>" for warnings), and exit
#                   0; runs no tool and writes nothing (for the agent change hooks, to call once when a lane stops).
#   --dry-run       prints the changed-file count and the checks it would run, then exits.
#   --only a,b      run only these check ids (see CHECK_IDS, plus lean_guard and gitleaks).
#   lean_guard      AA-1161: every mode but --ci runs tools/repo/lean_guard.py on <base>...<head> (change-guard.yml job
#                   `lean`): a raster image > 500 KiB, > 10 MiB of images, a dist/**/*.zip, an ELF / Mach-O / PE binary or
#                   a file > 5 MiB that .lean-allow does not list blocks the push. A missing base is a note, not a block.
#   gitleaks        AA-1024 G14: every mode but --ci scans the pushed commits (<base>..<head>) with gitleaks v8.30.1 (the
#                   secret-scan.yml pin) and the BASE's .gitleaks.toml / .gitleaksignore, as CI reads them. Binary
#                   (gitleaks_resolve, S294): $AA_GITLEAKS, <workspace>/.tmp-session/gitleaks-8301/gitleaks, the mise
#                   install of the pin, then `gitleaks` on PATH; a candidate whose `gitleaks version` fails (a mise
#                   shim with no version set) is passed over and named. No working or an other-version binary
#                   blocks; skip once, visibly: AA_SKIP_GITLEAKS=1 git push.
#   pins            AA-1024 (S274, S276): before a run that starts Python tests (unit, integration, --integration) the
#                   Python it uses must have the fastapi / pydantic versions requirements.txt pins (CI installs them);
#                   another version makes test_aa899_openapi_export red on main too. A mismatch stops at once with the
#                   install line; skip once, visibly: AA_PREPUSH_SKIP_PINS=1 git push.
#   code_health     AA-1097: complexity + file-size ratchets (.github/scripts/code_health.py check --base <base>) whenever
#                   code changed: Python complexity (ruff C901) and file size always, TypeScript complexity when
#                   frontend/ changed (or --full). A missing ruff / frontend node_modules is a SKIP outside --ci.
#   --base REF      diff base (default origin/main, or AA_PREPUSH_BASE).
#   --head REF      commit being pushed (default HEAD; the hook passes the pushed SHA).
#
# Bypass a blocked push once: git push --no-verify
# Install the hook: scripts/install-hooks.sh   Remove it: git config --unset core.hooksPath
set -uo pipefail

SELF=$(realpath "${BASH_SOURCE[0]}")
CHECK_IDS=(resource_ids text_guard quality_lint code_health flake8 unit integration frontend_kit frontend_node frontend_tsc frontend_lint)

# --- CI command lines, verbatim from .github/workflows/ci.yml (printed when a check fails) -----------------------
# shellcheck disable=SC2054  # the commas belong to flake8's option values
FLAKE8_ARGS=(--max-line-length=120
  --extend-ignore=E203,W503,E302,E303,E305,E221,F401,E128,E124,E401,E127,E126,B008,E701,F821,F841,W291,E272,W293,E231
  --exclude=__pycache__,.venv,migrations)
FLAKE8_SCOPE=(api/ services/ shared/)
declare -A CI_CMD
CI_CMD[flake8]="flake8 api/ services/ shared/ ${FLAKE8_ARGS[*]}   (ci.yml Lint > Run flake8; CI installs: pip install flake8==7.5.0 flake8-bugbear==26.12.18 pyyaml==6.0.3)"
FLAKE8_INSTALL="pip install flake8==7.5.0 flake8-bugbear==26.12.18 pyyaml==6.0.3"
CI_CMD[resource_ids]="python3 .github/scripts/check_resource_ids.py   (ci.yml Lint > Resource-ID check)"
CI_CMD[text_guard]="python3 -m services.golden_set.text_guard scan   (ci.yml Lint > Golden-set text guard; locally markers only unless GOLDEN_GUARD_KEY is set)"
CI_CMD[code_health]="python3 .github/scripts/code_health.py check --kind python,files --base <base>   (ci.yml Lint > Code health ratchets; the TypeScript part: Frontend Lint > Code health (TypeScript complexity), --kind typescript; CI installs ruff==0.16.9. Improved code: python3 .github/scripts/code_health.py update, commit .github/code-health-baseline.json)"
CI_CMD[quality_lint]="python -m services.quality.lint --report   (ci.yml Lint > Quality registry lint)"
CI_CMD[unit]="COVERAGE_CORE=sysmon pytest tests/unit/ -v --tb=short --cov=services --cov=shared --cov-report=term-missing --cov-report=xml:coverage.xml && pytest tests/acp/ -v --tb=short && python3 .github/scripts/coverage_ratchet.py coverage.xml --base <base>   (ci.yml Unit Tests; CI installs: .github/actions/url-wheels, then uv pip install --system -r <its rewritten requirements.txt> -r requirements-dev.txt)"
UNIT_INSTALL="pip install -r requirements.txt -r requirements-dev.txt"
CI_CMD[integration]="scripts/pre-push.sh --integration   (runs the changed integration test files on a throwaway Postgres and stamps this code; CI: Integration shard i/4, postgres:15)"
INTEGRATION_INSTALL="pip install -r requirements.txt -r tests/integration/requirements-integration.txt"
CI_CMD[lean_guard]="python3 -I -B tools/repo/lean_guard.py --base <base> --head HEAD --prefetch --github   (change-guard.yml lean; compress images with AA-Ecosys tools/docs/compress_images.py, list a justified big file in .lean-allow)"
CI_CMD[gitleaks]="gitleaks git . --log-opts=\"--no-renames <base>..<head>\" -c .gitleaks.toml -i .gitleaksignore --redact   (secret-scan.yml gitleaks, rules from the PR base; a finding: rewrite the branch, never fix it in a later commit)"
GITLEAKS_VERSION=8.30.1 # .github/workflows/secret-scan.yml (gitleaks v8.30.1 in every repo)
GITLEAKS_LOCAL=.tmp-session/gitleaks-8301/gitleaks # where the PR opener and the lanes keep the checked download
CI_CMD[frontend_tsc]="cd frontend && npx tsc --noEmit -p .   (ci.yml Frontend Build > Type-check; next build stays CI-only)"
CI_CMD[frontend_kit]="cd frontend && node app/_kit/core/check-kit-copy.mjs --self && node app/_kit/core/check-kit-copy.mjs --css . && node app/_kit/core/check-kit-copy.mjs --copy-text . && node app/_kit/core/check-kit-copy.mjs --suppressions <base eslint-suppressions.json> eslint-suppressions.json --base-files <git ls-tree -r --name-only <base> -- frontend/> [--new-rules <output of node scripts/kit-new-rules.mjs <base>>] && node app/_kit/core/check-kit-copy.mjs --no-kit-disable app --ignore _kit/core   (ci.yml Frontend Build > Kit core self-check; Frontend Lint > Suppressions do not grow, No inline disable of a kit rule)"
CI_CMD[frontend_node]="cd frontend && <every 'node --test ...' line of .github/workflows/ci.yml and admin-routes.yml>   (ci.yml Frontend Build / Frontend Lint node tests; admin-routes.yml)"
CI_CMD[frontend_lint]="cd frontend && npx eslint --prune-suppressions && git diff --exit-code eslint-suppressions.json   (ci.yml Frontend Lint; locally only the changed files, or all of frontend/ when the lint config, the kit rules or the suppressions file changed; fix, or after fixing old violations: npx eslint --prune-suppressions <files>)"
# Checks that CI runs with continue-on-error: a failure is reported, never blocks.
REPORT_ONLY=" "
# Unit Tests job env (ci.yml test-unit > Run unit tests): dummy values only, no real secret. COVERAGE_CORE only matters
# with --cov (full mode); CI pins the coverage version it was verified on in requirements-dev.txt.
UNIT_ENV=(COVERAGE_CORE=sysmon ENVIRONMENT=test AWS_REGION=us-west-1 AWS_DEFAULT_REGION=us-west-1
  DATABASE_URL=postgresql://test:test@localhost:5432/test OPENAI_API_KEY=sk-test-dummy
  JWT_SECRET=test-jwt-secret-ci-only-not-real DATAFORSEO_LOGIN=test DATAFORSEO_PASSWORD=test
  LANGFUSE_SECRET_KEY=test LANGFUSE_PUBLIC_KEY=test LANGFUSE_HOST=http://localhost:3000)
# Fast mode: above this many test files matched by grep, run only the name-matched ones (+ --full hint); above this
# many last-failed files, drop them (+ --full hint). Keeps a fast run small on a low-RAM machine.
MAX_TEST_FILES=${AA_PREPUSH_MAX_TEST_FILES:-30}
TEST_DIRS=(tests/unit tests/acp)
# AA-1467 (S320): repo-wide registry / lint tests that no name or import match finds, as "<changed path glob>|<test
# glob>": a matching change (added, changed or deleted) always runs every test of the glob, outside the cap. #1964: a
# new router file did not run the route-policy tests (test_aa882_*: every router's sample row) and CI went red.
# AA-1255 (S322): the settings lints read every Python file of api/, services/ and shared/ and name none of them.
# CIS #2037 (S327): a new {tenant_id} route and a new reader of a tour table must be declared in these two lists.
REGISTRY_TESTS=("api/routers/*.py|tests/unit/test_aa882_*.py"
  "api/routers/*.py|tests/unit/test_aa1035_tenant_scope_routes.py"
  "api/routers/admin_pipeline/*.py|tests/unit/test_aa1097_admin_pipeline_package.py")
for _dir in api services shared; do
  REGISTRY_TESTS+=("$_dir/*.py|tests/unit/test_s279_settings_lint.py"
    "$_dir/*.py|tests/unit/test_aa1449_inline_policy_literals.py"
    "$_dir/*.py|tests/unit/test_aa1428_tour_sync_readers.py")
done
unset _dir
# --integration: above this many matched integration test files only the changed ones run (each pytest session replays
# every migration once; the cap keeps a run short on a low-RAM machine).
MAX_INTEGRATION_FILES=${AA_PREPUSH_MAX_INTEGRATION_FILES:-12}
# A changed tests/integration/conftest.py, or an integration helper conftest imports (_replay_guard.py, _constants.py),
# changes every integration session (the schema replay and its guards) but no test file names it: the stamp then
# covers this fixed smoke set (one cheap DB test; its session runs the whole replay). CI's shards run the rest.
SMOKE_INTEGRATION=(tests/integration/test_aa1024_replay_smoke.py)

# --- decision logic (pure: file names in, check ids out; used by --self-test) -------------------------------------

# is_doc FILE: Markdown or anything under docs/ (no code check needed beyond the always-on scans).
is_doc() { [[ $1 == docs/* || $1 == *.md ]]; }

# plan_checks MODE CI FILE...: print the check ids to run, one per line, in CHECK_IDS order.
plan_checks() {
  local mode=$1 ci=$2; shift 2
  local f code=0 py_lint=0 py=0 fe=0 it=0
  # --ci: everything but the integration stamp (CI runs its own Integration shards).
  if [[ $ci == 1 ]]; then printf '%s\n' "${CHECK_IDS[@]}" | grep -vx integration; return; fi
  for f in "$@"; do
    is_doc "$f" || code=1
    case $f in
      api/*.py|services/*.py|shared/*.py) py_lint=1; py=1 ;;
      *.py) py=1 ;;
      # Data the unit tests read: test fixtures and Q0 cases, workflows / CI scripts / ratchet config, migrations.
      tests/unit/*|tests/acp/*|.github/*|api/migrations/*) py=1 ;;
    esac
    case $f in pyproject.toml|requirements.txt|requirements-dev.txt|.trivyignore) py=1 ;; esac
    [[ $f == frontend/* ]] && fe=1
    case $f in tests/integration/*.py|api/migrations/*.sql) it=1 ;; esac
  done
  echo resource_ids
  echo text_guard
  if [[ $mode == full ]]; then echo quality_lint; echo code_health; echo flake8; echo unit
  else
    [[ $code == 1 ]] && { echo quality_lint; echo code_health; }
    [[ $py_lint == 1 ]] && echo flake8
    [[ $py == 1 ]] && echo unit
  fi
  [[ $it == 1 ]] && echo integration
  [[ $fe == 1 ]] && { echo frontend_kit; echo frontend_node; echo frontend_tsc; echo frontend_lint; }
  return 0
}

# flake8_targets FILE...: changed .py files inside the CI flake8 scope (the --exclude still applies).
flake8_targets() {
  local f
  for f in "$@"; do
    case $f in api/*.py|services/*.py|shared/*.py) echo "$f" ;; esac
  done
}

# frontend_lint_targets FILE...: what ESLint lints in fast mode, relative to frontend/: the changed files ESLint reads
# (still present), or "." (all of frontend/) when a change can move results in files that did not change: the lint
# config, the kit rules, the suppressions file, the package set. Prints nothing when no frontend code changed.
frontend_lint_targets() {
  local f all=0 out=()
  for f in "$@"; do
    case $f in
      frontend/eslint.config.mjs|frontend/eslint-suppressions.json|frontend/app/_kit/core/eslint-kit.mjs|\
      frontend/package.json|frontend/package-lock.json|frontend/tsconfig.json) all=1 ;;
      frontend/*.ts|frontend/*.tsx|frontend/*.js|frontend/*.jsx|frontend/*.mjs|frontend/*.cjs)
        [[ -f $f ]] && out+=("${f#frontend/}") ;;
    esac
  done
  if (( all )); then echo .; return; fi
  printf '%s\n' "${out[@]}" | sed '/^$/d'
}

# module_of FILE: services/quality/lint.py -> services.quality.lint ; shared/x/__init__.py -> shared.x
module_of() {
  local m=${1%.py}
  m=${m%/__init__}
  echo "${m//\//.}"
}

# import_pattern FILE: ERE for an import of FILE's module (`a.b.c`, or `from a.b import ... c`).
import_pattern() {
  local mod pkg leaf pat
  mod=$(module_of "$1"); leaf=${mod##*.}; pkg=${mod%.*}
  pat="\\b${mod//./\\.}\\b"
  [[ $pkg != "$mod" ]] && pat+="|from ${pkg//./\\.} import .*\\b${leaf}\\b"
  echo "$pat"
}

# unit_targets FILE...: test files to run in fast mode, from the test dirs CI runs (tests/unit, tests/acp):
#   - a changed test_*.py: itself, unless the change deleted it (AA-1111: a deleted file is never selected);
#   - a changed conftest.py: every test file in its directory tree; the root conftest of tests/unit or tests/acp
#     prints "WARN <reason>" instead (everything depends on it: --full);
#   - any other changed file: the test files that name it (its file name), plus
#       .py module (also helpers under tests/): the test files that import it, and name-matched test_*<leaf>*.py;
#       a helper under a tests/ sub-folder: also the test files beside it that use the word <leaf>;
#       a data file under tests/unit or tests/acp: the test files in its folder and the folder above
#         (quality/cases/*.json -> quality/test_*.py), never the whole root;
#       .github/workflows/*: the test files that read the workflows folder (paths are often built in segments);
#       api/migrations/*.sql: the test files that glob the migrations;
#   - a file matching a REGISTRY_TESTS path glob (also when deleted): every test file of its test glob.
# Prints "OVER <n>" first when more than MAX_TEST_FILES grep matches were cut to the name-matched ones.
unit_targets() {
  local f name dir parent leaf rule hits=() named=() direct=()
  for f in "$@"; do
    name=${f##*/}; dir=.; [[ $f == */* ]] && dir=${f%/*}
    for rule in "${REGISTRY_TESTS[@]}"; do
      # shellcheck disable=SC2053  # the left part of the rule is a glob on purpose
      [[ $f == ${rule%%|*} ]] && mapfile -t -O "${#direct[@]}" direct < <(compgen -G "${rule#*|}")
    done
    if [[ $f == tests/unit/* || $f == tests/acp/* ]]; then
      # AA-1111 (S303): a test file the branch deleted is in the diff but cannot be run (pytest: "file not found").
      if [[ $name == test_*.py ]]; then [[ -f $f ]] && direct+=("$f"); continue; fi
      if [[ $name == conftest.py ]]; then
        if [[ $dir == tests/unit || $dir == tests/acp ]]; then
          echo "WARN $f changed: every test under $dir depends on it"
        else
          mapfile -t -O "${#direct[@]}" direct < <(find "$dir" -name 'test_*.py' 2>/dev/null)
        fi
        continue
      fi
    fi
    [[ $name != __init__.py ]] &&
      mapfile -t -O "${#hits[@]}" hits < <(grep -rlF --include='test_*.py' -- "$name" "${TEST_DIRS[@]}" 2>/dev/null)
    case $f in
      *.py)
        mapfile -t -O "${#hits[@]}" hits < <(grep -rlE --include='test_*.py' "$(import_pattern "$f")" "${TEST_DIRS[@]}" 2>/dev/null)
        leaf=$(module_of "$f"); leaf=${leaf##*.}
        mapfile -t -O "${#named[@]}" named < <(find "${TEST_DIRS[@]}" -name "test_*${leaf}*.py" 2>/dev/null)
        if [[ $f == tests/*/*/* && $dir != tests/unit && $dir != tests/acp ]]; then
          mapfile -t -O "${#hits[@]}" hits < <(grep -rlE --include='test_*.py' "\\b${leaf}\\b" "$dir" 2>/dev/null)
        fi
        ;;
      tests/unit/*|tests/acp/*)
        parent=${dir%/*}
        [[ $dir != tests/unit && $dir != tests/acp ]] &&
          mapfile -t -O "${#hits[@]}" hits < <(find "$dir" -maxdepth 1 -name 'test_*.py' 2>/dev/null)
        [[ $parent != tests && $parent != tests/unit && $parent != tests/acp ]] &&
          mapfile -t -O "${#hits[@]}" hits < <(find "$parent" -maxdepth 1 -name 'test_*.py' 2>/dev/null)
        ;;
      .github/workflows/*)
        mapfile -t -O "${#hits[@]}" hits < <(grep -rlF --include='test_*.py' -- workflows "${TEST_DIRS[@]}" 2>/dev/null) ;;
      api/migrations/*.sql)
        mapfile -t -O "${#hits[@]}" hits < <(grep -rlE --include='test_*.py' 'glob\(.*\.sql' "${TEST_DIRS[@]}" 2>/dev/null) ;;
    esac
  done
  mapfile -t hits < <(printf '%s\n' "${hits[@]}" | sed '/^$/d' | sort -u)
  if (( ${#hits[@]} > MAX_TEST_FILES )); then
    echo "OVER ${#hits[@]}"
    hits=("${named[@]}")
  fi
  printf '%s\n' "${direct[@]}" "${hits[@]}" | sed '/^$/d' | sort -u
}

# integration_targets FILE...: the integration test files a diff touches (--integration runs them, the hook asks for
# their stamp):
#   - a changed tests/integration/test_*.py (still present): itself;
#   - a changed integration helper (tests/integration/_*.py): the test files that import it, plus SMOKE_INTEGRATION
#     when conftest.py imports it;
#   - a changed api/migrations/NNN_name.sql: the test files that name it (NNN_name) and test_*migration_NNN*.py;
#   - a changed tests/integration/conftest.py: SMOKE_INTEGRATION (every file depends on it; CI's shards run them all).
# Prints "OVER <n>" first when more than MAX_INTEGRATION_FILES matched; then only the changed test files and the smoke
# set are listed (the cap never drops them).
integration_targets() {
  local f name stem leaf num direct=() hits=()
  for f in "$@"; do
    name=${f##*/}
    case $f in
      tests/integration/conftest.py) direct+=("${SMOKE_INTEGRATION[@]}") ;;
      tests/integration/test_*.py) [[ -f $f ]] && direct+=("$f") ;;
      tests/integration/_*.py)
        leaf=${name%.py}
        grep -qE "^[[:space:]]*(import|from) ${leaf}\b" tests/integration/conftest.py 2>/dev/null && direct+=("${SMOKE_INTEGRATION[@]}")
        mapfile -t -O "${#hits[@]}" hits < <(grep -rlE --include='test_*.py' "(import|from) ${leaf}\b" tests/integration 2>/dev/null) ;;
      api/migrations/[0-9][0-9][0-9]_*.sql)
        stem=${name%.sql}; num=${name:0:3}
        mapfile -t -O "${#hits[@]}" hits < <(grep -rlF --include='test_*.py' -- "$stem" tests/integration 2>/dev/null)
        mapfile -t -O "${#hits[@]}" hits < <(find tests/integration -maxdepth 1 -name "test_*migration_${num}*.py" 2>/dev/null) ;;
    esac
  done
  mapfile -t hits < <(printf '%s\n' "${hits[@]}" | sed '/^$/d' | sort -u)
  if (( ${#hits[@]} + ${#direct[@]} > MAX_INTEGRATION_FILES )); then
    echo "OVER $(( ${#hits[@]} + ${#direct[@]} ))"
    hits=()
  fi
  printf '%s\n' "${direct[@]}" "${hits[@]}" | sed '/^$/d' | sort -u
}

# integration_key HEAD TARGET...: one hash for "these integration tests on this code": the target list plus the blob
# ids at HEAD of every changed file that is not a doc. A later docs-only commit keeps the stamp; any code change drops it.
integration_key() {
  local head=$1; shift
  local code=() f
  for f in "${CHANGED[@]}"; do is_doc "$f" || code+=("$f"); done
  {
    printf 'target %s\n' "$@"
    (( ${#code[@]} )) && git ls-tree -r "$head" -- "${code[@]}"
  } | sha256sum | cut -c1-40
}

# stamp_dir: per worktree (git-path), so a lane's stamp is read only by pushes from that worktree.
stamp_dir() { git rev-parse --path-format=absolute --git-path aa-prepush/integration; }

# changed_files BASE HEAD: the changed paths, NUL-separated and never C-quoted (git quotes non-ASCII names by default,
# which no `case` pattern or -f test would then match). Read with: mapfile -d '' -t ARRAY < <(changed_files ...)
changed_files() { git -c core.quotePath=false diff --name-only -z "$1...$2"; }

# last_failed_files: test files pytest recorded as failed last run (the `--lf` part of fast mode).
last_failed_files() {
  local cache=.pytest_cache/v/cache/lastfailed
  [[ -s $cache ]] || return 0
  "$PY" - "$cache" <<'PYEOF'
import json, os, sys
try:
    data = json.load(open(sys.argv[1]))
except Exception:
    sys.exit(0)
seen = set()
for node in data:
    path = node.split("::", 1)[0]
    if path.startswith(("tests/unit/", "tests/acp/")) and os.path.isfile(path) and path not in seen:
        seen.add(path)
        print(path)
PYEOF
}

# worktree_changes BASE HEAD: the changed paths since the merge base, committed or not (the committed diff, staged and
# unstaged changes of tracked files, untracked files git does not ignore), one per line. Fails when the diff fails.
worktree_changes() {
  local out
  out=$(changed_files "$1" "$2" 2>/dev/null | tr '\0' '\n') || return 1
  {
    [[ -n $out ]] && printf '%s\n' "$out"
    git -c core.quotePath=false diff --name-only HEAD
    git -c core.quotePath=false ls-files --others --exclude-standard
  } | sed '/^$/d' | sort -u
}

# select_only BASE HEAD (--select-only): the unit and integration test files for the changes, as "unit <path>" /
# "integration <path>" lines, warnings as "note <text>" lines. Always exits 0; runs no tool and writes nothing.
select_only() {
  local files=() line
  if ! git rev-parse -q --verify "$1^{commit}" >/dev/null || ! git merge-base "$1" "$2" >/dev/null 2>&1; then
    echo "note cannot diff $2 against $1 (git fetch origin?): nothing selected"
    return 0
  fi
  if ! line=$(worktree_changes "$1" "$2"); then
    echo "note cannot diff $2 against $1: nothing selected"
    return 0
  fi
  [[ -n $line ]] && mapfile -t files <<<"$line"
  while IFS= read -r line; do
    case $line in
      OVER*) echo "note ${line#OVER } unit test files match (cap $MAX_TEST_FILES): only the name-matched ones are listed" ;;
      WARN*) echo "note ${line#WARN }" ;;
      ?*) echo "unit $line" ;;
    esac
  done < <(unit_targets "${files[@]}")
  while IFS= read -r line; do
    case $line in
      OVER*) echo "note ${line#OVER } integration test files match (cap $MAX_INTEGRATION_FILES): only the changed ones are listed" ;;
      WARN*) echo "note ${line#WARN }" ;;
      ?*) echo "integration $line" ;;
    esac
  done < <(integration_targets "${files[@]}")
  return 0
}

# --- self-test ------------------------------------------------------------------------------------------------------
self_test() {
  local fails=0 n=0 r
  expect() {  # expect DESC MODE CI "ids" FILE...
    local desc=$1 mode=$2 ci=$3 want=$4; shift 4
    local got; got=$(plan_checks "$mode" "$ci" "$@" | tr '\n' ' '); got=${got% }
    n=$((n + 1))
    if [[ $got == "$want" ]]; then echo "ok   $desc"; else echo "FAIL $desc"; echo "     want: $want"; echo "     got:  $got"; fails=$((fails + 1)); fi
  }
  verdict() {  # verdict DESC GOT RC
    n=$((n + 1))
    if (( $3 == 0 )); then echo "ok   $1"; else echo "FAIL $1: $2"; fails=$((fails + 1)); fi
  }
  local all tmp; all=$(printf '%s\n' "${CHECK_IDS[@]}" | grep -vx integration | tr '\n' ' '); all=${all% }
  expect "empty diff: always-on scans only"        fast 0 "resource_ids text_guard"
  expect "docs only"                               fast 0 "resource_ids text_guard" docs/implementation-notes/AA-1.md README.md
  expect "service module"                          fast 0 "resource_ids text_guard quality_lint code_health flake8 unit" services/quality/lint.py
  expect "api route + doc"                         fast 0 "resource_ids text_guard quality_lint code_health flake8 unit" api/routers/x.py docs/a.md
  expect "test file only: no flake8 (CI scope)"    fast 0 "resource_ids text_guard quality_lint code_health unit" tests/unit/test_x.py
  expect "worker only: no flake8 (CI scope)"       fast 0 "resource_ids text_guard quality_lint code_health unit" worker/main.py
  expect "requirements bump: unit"                 fast 0 "resource_ids text_guard quality_lint code_health unit" requirements.txt
  expect "requirements-dev bump: unit"             fast 0 "resource_ids text_guard quality_lint code_health unit" requirements-dev.txt
  expect "migration sql: unit + integration stamp" fast 0 "resource_ids text_guard quality_lint code_health unit integration" api/migrations/300_x.sql
  expect "integration test: unit + stamp"          fast 0 "resource_ids text_guard quality_lint code_health unit integration" tests/integration/test_x.py
  expect "full mode, integration test: stamp too"  full 0 "resource_ids text_guard quality_lint code_health flake8 unit integration" tests/integration/test_x.py
  expect "test helper module: unit, no flake8"     fast 0 "resource_ids text_guard quality_lint code_health unit" tests/unit/quality/chain.py
  expect "Q0 case json: unit"                      fast 0 "resource_ids text_guard quality_lint code_health unit" tests/unit/quality/cases/a1_contract.json
  expect ".trivyignore: unit"                      fast 0 "resource_ids text_guard quality_lint code_health unit" .trivyignore
  expect "yaml registry: quality lint"             fast 0 "resource_ids text_guard quality_lint code_health" services/quality/registry.yaml
  expect "frontend only: tsc + lint, never build"  fast 0 "resource_ids text_guard quality_lint code_health frontend_kit frontend_node frontend_tsc frontend_lint" frontend/app/page.tsx
  expect "workflow only: unit (CI gate tests)"     fast 0 "resource_ids text_guard quality_lint code_health unit" .github/workflows/ci.yml
  expect "ratchet config: unit"                    fast 0 "resource_ids text_guard quality_lint code_health unit" .github/coverage-ratchet.json
  expect "mixed backend + frontend"                fast 0 "resource_ids text_guard quality_lint code_health flake8 unit frontend_kit frontend_node frontend_tsc frontend_lint" shared/db.py frontend/lib/a.ts
  expect "full mode, docs only: python checks"     full 0 "resource_ids text_guard quality_lint code_health flake8 unit" docs/a.md
  expect "full mode + frontend"                    full 0 "resource_ids text_guard quality_lint code_health flake8 unit frontend_kit frontend_node frontend_tsc frontend_lint" frontend/a.tsx
  expect "--ci, docs only: never skips by diff"    full 1 "$all" docs/a.md
  expect "--ci, empty diff"                        fast 1 "$all"

  # helpers
  local got
  got=$(flake8_targets services/a.py tests/unit/test_a.py worker/w.py api/b.py frontend/x.ts | tr '\n' ' ')
  r=0; [[ $got == "services/a.py api/b.py " ]] || r=1; verdict "flake8 targets stay in CI scope" "$got" "$r"
  got="$(module_of services/quality/lint.py) $(module_of shared/llm_client/__init__.py)"
  r=0; [[ $got == "services.quality.lint shared.llm_client" ]] || r=1; verdict "module names" "$got" "$r"
  # AA-1449: the CI node test list is read from the workflows: `run: node --test` and run-block lines, deduplicated,
  # never a line with an expression or a shell operator; the repo's own workflows yield the kit core tests.
  local wf; wf=$(mktemp)
  printf '%s\n' '      - run: node --test --no-warnings lib/a.test.mjs' '        run: |' \
    '          node --test lib/b.test.mjs lib/c.test.mjs' '          node --test lib/b.test.mjs lib/c.test.mjs' \
    '          node --test lib/${{ matrix.x }}.mjs' '          node --test lib/d.test.mjs && rm -rf x' \
    '          echo node --test lib/e.test.mjs' >"$wf"
  got=$(ci_node_tests "$wf" | tr '\n' '|')
  r=0; [[ $got == "node --test --no-warnings lib/a.test.mjs|node --test lib/b.test.mjs lib/c.test.mjs|" ]] || r=1
  verdict "ci node tests: run lines, deduplicated, no expression or operator" "$got" "$r"
  rm -f "$wf"
  got=$(ci_node_tests | grep -c 'lib/kitCore.test.mjs')
  r=0; [[ $got == 1 ]] || r=1; verdict "ci node tests: the repo workflows list the kit core tests once" "$got" "$r"
  # Frontend lint targets: changed lintable files only (relative to frontend/); a config / rule / suppressions change
  # lints everything; non-code and deleted files are dropped.
  got=$(frontend_lint_targets frontend/app/layout.tsx frontend/app/globals.css frontend/app/gone.tsx docs/a.md | tr '\n' ' ')
  r=0; [[ $got == "app/layout.tsx " ]] || r=1; verdict "frontend lint targets: changed code files only" "$got" "$r"
  got=$(frontend_lint_targets frontend/app/layout.tsx frontend/eslint-suppressions.json | tr '\n' ' ')
  r=0; [[ $got == ". " ]] || r=1; verdict "frontend lint targets: suppressions change lints all" "$got" "$r"
  got=$(frontend_lint_targets frontend/app/_kit/core/eslint-kit.mjs | tr '\n' ' ')
  r=0; [[ $got == ". " ]] || r=1; verdict "frontend lint targets: kit rule change lints all" "$got" "$r"
  # Uses the repo's own tests (grep only, nothing is run): a changed test file maps to itself, and the lint
  # module maps to its test file.
  got=$(MAX_TEST_FILES=1000 unit_targets tests/unit/test_aa926_lint.py services/quality/lint.py docs/x.md | tr '\n' ' ')
  r=0; [[ $got == *"tests/unit/test_aa926_lint.py"* && $got != *"docs/x.md"* ]] || r=1; verdict "unit targets for a changed module" "$got" "$r"
  # AA-1111 (S303): a test file the branch deleted maps to nothing (pytest would stop on "file or directory not found").
  got=$(unit_targets tests/unit/test_aa1111_deleted_by_this_branch.py tests/acp/test_aa1111_gone.py | tr '\n' ' ')
  r=0; [[ -z $got ]] || r=1; verdict "unit targets: a deleted test file is not selected" "$got" "$r"
  got=$(MAX_TEST_FILES=0 unit_targets services/quality/lint.py | head -1)
  r=0; [[ $got == OVER* ]] || r=1; verdict "unit targets over the cap fall back to name matches" "$got" "$r"
  # AA-1467 (S320): a router file, new, changed or deleted, runs every route-policy test (test_aa882_*), never capped.
  got=$(MAX_TEST_FILES=0 unit_targets api/routers/aa1467_new_router.py api/routers/admin_pipeline/gone.py | tr '\n' ' ')
  local want; want=$(compgen -G 'tests/unit/test_aa882_*.py' | sort | tr '\n' ' ')
  r=0; [[ -n $want && $got == *"$want"* && $got == *test_aa882_gd3_router_samples.py*
    && $got == *test_aa1035_tenant_scope_routes.py* ]] || r=1
  verdict "registry tests: a router file runs every test_aa882_* route-policy test" "$got" "$r"
  got=$(unit_targets services/aa1467_not_a_router.py | tr '\n' ' ')
  r=0; [[ $got != *test_aa882_* ]] || r=1; verdict "registry tests: a non-router file does not" "$got" "$r"
  # AA-1255 (S322): a Python file of api/, services/ or shared/ runs the settings lints, outside the cap; others do not.
  local lints="tests/unit/test_aa1449_inline_policy_literals.py tests/unit/test_s279_settings_lint.py"
  for want in api/services/zz_new.py services/zz/zz_new.py shared/zz_new.py; do
    got=$(MAX_TEST_FILES=0 unit_targets "$want" | sort | tr '\n' ' ')
    r=0; [[ $got == *"$lints"* && $got == *test_aa1428_tour_sync_readers.py* ]] || r=1
    verdict "registry tests: $want runs the settings lints and the tour reader list" "$got" "$r"
  done
  got=$(unit_targets worker/zz_new.py scripts/zz_new.py | tr '\n' ' ')
  r=0; [[ $got != *settings_lint* && $got != *inline_policy* ]] || r=1
  verdict "registry tests: a file outside api/, services/, shared/ does not" "$got" "$r"
  got=$(unit_targets tests/unit/conftest.py | tr '\n' ' ')
  r=0; [[ $got == WARN* ]] || r=1; verdict "root conftest: WARN (run --full), not a quiet skip" "$got" "$r"
  got=$(MAX_TEST_FILES=1000 unit_targets tests/unit/quality/conftest.py | tr '\n' ' ')
  r=0; [[ $got == *tests/unit/quality/test_q0_corpus.py* && $got != *tests/unit/test_* ]] || r=1
  verdict "sub-folder conftest: the tests in its tree only" "$got" "$r"
  got=$(MAX_TEST_FILES=1000 unit_targets tests/unit/quality/chain.py | tr '\n' ' ')
  r=0; [[ $got == *test_q0_corpus.py* && $got == *test_red_on_base_script.py* ]] || r=1
  verdict "test helper module: its importers and the tests that name it" "$got" "$r"
  got=$(MAX_TEST_FILES=1000 unit_targets tests/unit/quality/cases/a1_contract.json | tr '\n' ' ')
  r=0; [[ $got == *tests/unit/quality/test_q0_corpus.py* ]] || r=1; verdict "Q0 case json: the Q0 corpus test" "$got" "$r"
  got=$(MAX_TEST_FILES=1000 unit_targets .github/workflows/ci.yml | tr '\n' ' ')
  r=0; [[ $got == *tests/unit/test_aa879_ci_gates.py* ]] || r=1; verdict "ci.yml: the CI gate tests" "$got" "$r"
  got=$(MAX_TEST_FILES=1000 unit_targets api/migrations/261_place_locate_sonnet.sql | tr '\n' ' ')
  r=0; [[ $got == *tests/unit/test_aa847_backfill_ids_prices.py* ]] || r=1; verdict "migration sql: the tests that read it" "$got" "$r"
  # AA-1024 l22 (G6): integration targets, from the repo's own integration tests (grep only, nothing is run).
  got=$(integration_targets tests/integration/test_aa1002_migration_304.py services/x.py docs/a.md | tr '\n' ' ')
  r=0; [[ $got == "tests/integration/test_aa1002_migration_304.py " ]] || r=1
  verdict "integration targets: a changed integration test is itself, a service module is unit-only" "$got" "$r"
  got=$(MAX_INTEGRATION_FILES=1000 integration_targets api/migrations/304_llm_connection_deployment.sql | tr '\n' ' ')
  r=0; [[ $got == *tests/integration/test_aa1002_migration_304.py* ]] || r=1
  verdict "integration targets: a migration maps to the tests that replay it" "$got" "$r"
  got=$(MAX_INTEGRATION_FILES=1000 integration_targets tests/integration/_rls_fixture_helpers.py | tr '\n' ' ')
  r=0; [[ $got == *tests/integration/test_aa919_migration_284.py* && $got != *test_aa1002_* ]] || r=1
  verdict "integration targets: a helper maps to its importers only" "$got" "$r"
  got=$(integration_targets tests/integration/conftest.py | tr '\n' ' ')
  r=0; [[ $got == "${SMOKE_INTEGRATION[*]} " && -f ${SMOKE_INTEGRATION[0]} ]] || r=1
  verdict "integration conftest: the smoke set needs a stamp, not a WARN" "$got" "$r"
  got=$(integration_targets tests/integration/_replay_guard.py | tr '\n' ' ')
  r=0; [[ $got == *"${SMOKE_INTEGRATION[0]}"* ]] || r=1; verdict "a helper conftest imports: the smoke set too" "$got" "$r"
  got=$(MAX_INTEGRATION_FILES=1000 integration_targets tests/integration/_rls_fixture_helpers.py | tr '\n' ' ')
  r=0; [[ $got != *"${SMOKE_INTEGRATION[0]}"* ]] || r=1; verdict "a helper conftest does not import: no smoke set" "$got" "$r"
  got=$(MAX_INTEGRATION_FILES=0 integration_targets tests/integration/test_aa1002_migration_304.py | head -1)
  r=0; [[ $got == OVER* ]] || r=1; verdict "integration targets over the cap: OVER first" "$got" "$r"
  # The stamp key: same code = same key, a code change = another key, a docs-only change = the same key.
  tmp=$(mktemp -d "${TMPDIR:-/tmp}/pre-push-key.XXXXXX")
  got=$(
    cd "$tmp" && git init -q . && mkdir -p tests/integration docs && echo a >tests/integration/test_k.py &&
      git add -A && git -c user.name=t -c user.email=t@t commit -q -m a &&
      CHANGED=(tests/integration/test_k.py docs/n.md) && k1=$(integration_key HEAD tests/integration/test_k.py) &&
      echo n >docs/n.md && git add -A && git -c user.name=t -c user.email=t@t commit -q -m d &&
      k2=$(integration_key HEAD tests/integration/test_k.py) &&
      echo b >tests/integration/test_k.py && git add -A && git -c user.name=t -c user.email=t@t commit -q -m b &&
      k3=$(integration_key HEAD tests/integration/test_k.py) &&
      echo "$([[ $k1 == "$k2" ]] && echo same)-$([[ $k2 != "$k3" ]] && echo new)"
  )
  rm -rf "$tmp"
  r=0; [[ $got == same-new ]] || r=1; verdict "integration stamp key: docs keep it, code changes it" "$got" "$r"
  # A throwaway repo (no network, no tool): a non-ASCII name with a space comes back raw, not C-quoted.
  tmp=$(mktemp -d "${TMPDIR:-/tmp}/pre-push-st.XXXXXX")
  got=$(
    cd "$tmp" && git init -q . && git -c user.name=t -c user.email=t@t commit -q --allow-empty -m a &&
      mkdir services && : >$'services/\xc3\xa9 a.py' && git add -A &&
      git -c user.name=t -c user.email=t@t commit -q -m b && changed_files HEAD~1 HEAD | tr '\0' '\n'
  )
  rm -rf "$tmp"
  r=0; [[ $got == $'services/\xc3\xa9 a.py' ]] || r=1; verdict "non-ASCII file name is listed raw (core.quotePath=false)" "$got" "$r"
  # AA-1136 --select-only on a throwaway repo: committed, staged, unstaged and untracked changes count, ignored files
  # do not; a missing base is a note (exit 0).
  tmp=$(mktemp -d "${TMPDIR:-/tmp}/pre-push-sel.XXXXXX")
  got=$(
    cd "$tmp" && git init -q -b main . && mkdir -p services tests/unit tests/integration &&
      for m in alpha beta gamma delta; do : >"services/$m.py"; echo "import services.$m" >"tests/unit/test_$m.py"; done &&
      : >tests/integration/test_epsilon.py && echo 'scratch_*' >.gitignore && git add -A &&
      git -c user.name=t -c user.email=t@t commit -q -m a && git switch -q -c lane &&
      echo x >services/alpha.py && git -c user.name=t -c user.email=t@t commit -q -am b &&
      echo y >services/beta.py && git add services/beta.py && echo z >services/gamma.py &&
      echo w >tests/integration/test_epsilon.py && : >services/scratch_x.py && : >tests/unit/test_zeta.py &&
      select_only main HEAD | tr '\n' '|' && select_only no-such-ref HEAD; echo "rc=$?"
  )
  rm -rf "$tmp"
  local want="unit tests/unit/test_alpha.py|unit tests/unit/test_beta.py|unit tests/unit/test_gamma.py|"
  want+="unit tests/unit/test_zeta.py|integration tests/integration/test_epsilon.py|"
  want+=$'note cannot diff HEAD against no-such-ref (git fetch origin?): nothing selected\nrc=0'
  r=0; [[ $got == "$want" ]] || r=1; verdict "--select-only: committed + staged + unstaged + untracked, not ignored" "$got" "$r"

  echo
  if (( fails )); then echo "self-test: $fails of $n FAILED"; return 1; fi
  echo "self-test: $n passed"
}

# --- runner ---------------------------------------------------------------------------------------------------------
now() { echo "${EPOCHREALTIME:-$(date +%s)}"; }
elapsed() { awk -v a="$1" -v b="$2" 'BEGIN { printf "%.1f", b - a }'; }

RESULTS=() BLOCKED=0 TOTAL_START=$(now)
# run_check ID LOCAL_DESC CMD...: run CMD, time it, record the result, print the CI line on failure.
run_check() {
  local id=$1 desc=$2; shift 2
  local t0 rc t log; t0=$(now)
  echo "==> [$id] $desc"
  # Output is kept quiet unless the check fails (--ci and AA_PREPUSH_VERBOSE=1 stream it).
  if [[ $CI_MODE == 1 || ${AA_PREPUSH_VERBOSE:-0} == 1 ]]; then
    "$@"; rc=$?
  else
    log="$LOG_DIR/$id.log"
    "$@" >"$log" 2>&1; rc=$?
  fi
  t=$(elapsed "$t0" "$(now)")
  if (( rc == 0 )); then
    RESULTS+=("PASS  ${t}s  $id")
    return
  fi
  if [[ -n ${log:-} ]]; then
    echo "---- [$id] output (last 150 lines; full log: $log) ----"
    tail -n 150 "$log"
  fi
  if [[ $REPORT_ONLY == *" $id "* ]]; then
    RESULTS+=("WARN  ${t}s  $id (report-only, as in CI)")
    return
  fi
  RESULTS+=("FAIL  ${t}s  $id")
  BLOCKED=1
  echo
  echo "!! [$id] failed (exit $rc)."
  echo "   ran locally:  $*"
  echo "   CI step that goes red the same way:"
  echo "   ${CI_CMD[$id]}"
  echo
}
skip_check() {  # skip_check ID REASON  (a failure in --ci)
  if [[ $CI_MODE == 1 ]]; then RESULTS+=("FAIL  -     $1 ($2)"); BLOCKED=1
  else RESULTS+=("SKIP  -     $1 ($2)"); fi
}
fail_check() {  # fail_check ID REASON HINT: a check that cannot run the way CI runs it (missing tool) blocks, any mode.
  RESULTS+=("FAIL  -     $1 ($2)")
  BLOCKED=1
  echo "!! [$1] $2"
  echo "   $3"
}
warn_result() {  # warn_result ID TEXT: printed now and listed in the summary; never blocks.
  echo "warning: [$1] $2"
  RESULTS+=("WARN  -     $1 ($2)")
}

# need_pytest: pytest importable by $PY, else a blocking FAIL with the install line.
need_pytest() {
  "$PY" -m pytest --version >/dev/null 2>&1 && return 0
  fail_check unit "pytest is not installed for $PY" "install: \"$PY\" -m $UNIT_INSTALL"
  return 1
}

# check_versions: warn when the local tools differ from what CI pins (Python 3.12; in full mode the coverage pin in
# requirements-dev.txt, which the sysmon tracer was verified on).
check_versions() {
  local v pin cov
  v=$("$PY" -c 'import sys; print("%d.%d.%d" % sys.version_info[:3])' 2>/dev/null)
  [[ $v == 3.12.* ]] || warn_result python "$PY is Python ${v:-unknown}; CI runs 3.12"
  [[ $MODE == full ]] || return 0
  pin=$(sed -n 's/^coverage==\([^ #]*\).*/\1/p' requirements-dev.txt 2>/dev/null | head -n 1)
  cov=$("$PY" -c 'import coverage; print(coverage.__version__)' 2>/dev/null)
  if [[ -n $pin && $cov != "$pin" ]]; then
    warn_result coverage "coverage ${cov:-not installed}, CI pins $pin; reinstall: \"$PY\" -m $UNIT_INSTALL"
  fi
  return 0
}

# check_pins: the Python that runs the tests has every version requirements.txt pins with `==` (CI installs exactly
# those pins). S274 + S276: the main checkout's .venv kept fastapi 0.110 / pydantic 2.13 against pins 0.161.1 / 2.14.1,
# so test_aa899_openapi_export failed locally on main and blocked every push; S247: CI had httpx2 and the venv did not,
# so a log test was green here and red in CI. AA-1425 (S313) extends the check from fastapi / pydantic to every pin,
# the way AA-TripPlanner-Web's pin_mismatches does. Returns 1 with the install line on a mismatch or a missing
# package; AA_PREPUSH_SKIP_PINS=1 turns that into a warning in the summary.
# PIN_PROBE (an AA_PINS probe, one interpreter start) prints "<name> <installed|not-installed> <pin>" for each pin of
# the file in argv[1] the Python does not satisfy.
PIN_PROBE='import re, sys  # AA_PINS probe
from importlib import metadata
try:
    from packaging.version import InvalidVersion, Version
except ImportError:  # no packaging: compare the strings
    Version = None
for line in open(sys.argv[1], encoding="utf-8"):
    m = re.match(r"\s*([A-Za-z0-9_.-]+)(\[[^\]]*\])?==([^\s;#]+)", line.split("#", 1)[0])
    if not m:
        continue
    name, want = m.group(1), m.group(3)
    try:
        have = metadata.version(name)
    except metadata.PackageNotFoundError:
        print(name, "not-installed", want)
        continue
    same = have == want
    if not same and Version is not None:
        try:
            same = Version(have) == Version(want)
        except InvalidVersion:
            pass
    if not same:
        print(name, have, want)'
check_pins() {
  [[ -f requirements.txt ]] || return 0
  local probe name have pin bad=() names=() pattern msg
  probe=$("$PY" -c "$PIN_PROBE" requirements.txt 2>/dev/null)
  while read -r name have pin; do
    [[ -n $name ]] || continue
    names+=("$name")
    bad+=("$name ${have:-unknown} (requirements.txt pins $pin)")
  done <<<"$probe"
  (( ${#bad[@]} == 0 )) && return 0
  pattern=$(IFS='|'; echo "${names[*]}")
  msg="$PY has $(printf '%s, ' "${bad[@]}" | sed 's/, $//')"
  if [[ ${AA_PREPUSH_SKIP_PINS:-0} == 1 ]]; then
    warn_result pins "$msg; skipped by AA_PREPUSH_SKIP_PINS=1 (say so in the PR body)"
    return 0
  fi
  echo "!! [pins] $msg."
  echo "   CI installs every requirements.txt pin: with another version, or a package missing, tests such as"
  echo "   test_aa899_openapi_export (the openapi.json snapshot) fail here and pass in CI, or the other way round."
  echo "   Install the pins, then retry:  \"$PY\" -m pip install -r requirements.txt"
  echo "   (only the drifted ones: \"$PY\" -m pip install \$(grep -E '^($pattern)==' requirements.txt);"
  echo "    a uv venv without pip: uv pip install --python \"$PY\" -r requirements.txt)"
  echo "   Skip once, visibly: AA_PREPUSH_SKIP_PINS=1 git push"
  return 1
}

pick_python() {
  if [[ -n ${AA_PREPUSH_PYTHON:-} ]]; then echo "$AA_PREPUSH_PYTHON"; return; fi
  if [[ -n ${VIRTUAL_ENV:-} && -x $VIRTUAL_ENV/bin/python ]]; then echo "$VIRTUAL_ENV/bin/python"; return; fi
  [[ -x .venv/bin/python ]] && { echo "$PWD/.venv/bin/python"; return; }
  # A linked worktree shares the main checkout's .venv.
  local common; common=$(git rev-parse --path-format=absolute --git-common-dir 2>/dev/null)
  [[ -n $common && -x ${common%/.git}/.venv/bin/python ]] && { echo "${common%/.git}/.venv/bin/python"; return; }
  command -v python3
}

# node_check DIR ID CMD...: run a Node check in DIR when its node_modules exist (the hook never runs npm ci).
node_check() {
  local dir=$1 id=$2; shift 2
  if [[ ! -d $dir/node_modules ]]; then skip_check "$id" "no $dir/node_modules; run npm ci in $dir"; return; fi
  run_check "$id" "(cd $dir && $*)" bash -c 'cd "$1" && shift && "$@"' _ "$dir" "$@"
}

do_unit() {
  if [[ $MODE == full ]]; then
    need_pytest || return
    run_check unit "full CI unit command with coverage + ratchet vs $BASE" bash -c '
      env "${@:3}" "$1" -m pytest tests/unit/ -v --tb=short --cov=services --cov=shared \
        --cov-report=term-missing --cov-report=xml:coverage.xml || exit $?
      env "${@:3}" "$1" -m pytest tests/acp/ -v --tb=short || exit $?
      "$1" .github/scripts/coverage_ratchet.py coverage.xml --base "$2"' _ "$PY" "$BASE" "${UNIT_ENV[@]}"
    return
  fi
  local targets=() lf=() warns=() line over="" full_hint="scripts/pre-push.sh --full runs the whole suite"
  while IFS= read -r line; do
    case $line in
      OVER*) over=${line#OVER } ;;
      WARN*) warns+=("${line#WARN }") ;;
      *) targets+=("$line") ;;
    esac
  done < <(unit_targets "${CHANGED[@]}")
  for line in "${warns[@]}"; do warn_result unit "$line; run --full"; done
  [[ -n $over ]] && echo "note: $over test files match the changed files (cap $MAX_TEST_FILES); fast mode runs the name-matched ones. $full_hint."
  if (( ${#targets[@]} == 0 && ${#warns[@]} == 0 )); then
    warn_result unit "no test file matches the changed files; run --full"
  fi
  mapfile -t lf < <(last_failed_files)
  if (( ${#lf[@]} > MAX_TEST_FILES )); then
    echo "note: ${#lf[@]} test files failed last run (cap $MAX_TEST_FILES); fast mode drops them. $full_hint."
    lf=()
  fi
  mapfile -t targets < <(printf '%s\n' "${targets[@]}" "${lf[@]}" | sed '/^$/d' | sort -u)
  (( ${#targets[@]} == 0 )) && return
  need_pytest || return
  run_check unit "pytest on ${#targets[@]} test file(s): changed files + last failed (${#lf[@]})" \
    env "${UNIT_ENV[@]}" "$PY" -m pytest -q --tb=short "${targets[@]}"
}

# read_integration_targets: INTEGRATION_TARGETS from the diff; notes (OVER / WARN) are printed.
read_integration_targets() {
  local line
  INTEGRATION_TARGETS=()
  while IFS= read -r line; do
    case $line in
      OVER*) echo "note: ${line#OVER } integration test files match the changed files (cap $MAX_INTEGRATION_FILES); only the changed test files count." ;;
      WARN*) warn_result integration "${line#WARN }" ;;
      *) INTEGRATION_TARGETS+=("$line") ;;
    esac
  done < <(integration_targets "${CHANGED[@]}")
}

# do_integration (hook, fast/full): the changed integration tests must have passed locally on this code
# (scripts/pre-push.sh --integration wrote the stamp). The hook never starts Postgres: a push stays fast.
do_integration() {
  read_integration_targets
  if (( ${#INTEGRATION_TARGETS[@]} == 0 )); then RESULTS+=("SKIP  -     integration (no integration test file matches the diff)"); return; fi
  local key stamp; key=$(integration_key "$HEAD_REF" "${INTEGRATION_TARGETS[@]}"); stamp="$(stamp_dir)/$key"
  if [[ -f $stamp ]]; then
    RESULTS+=("PASS  -     integration (${#INTEGRATION_TARGETS[@]} file(s) passed locally: $(head -n 1 "$stamp"))")
    return
  fi
  if [[ ${AA_PREPUSH_SKIP_INTEGRATION:-0} == 1 ]]; then
    warn_result integration "AA_PREPUSH_SKIP_INTEGRATION=1: ${#INTEGRATION_TARGETS[@]} changed integration test file(s) not run locally; say so in the PR body"
    return
  fi
  fail_check integration "${#INTEGRATION_TARGETS[@]} integration test file(s) the diff touches have not passed locally on this code: ${INTEGRATION_TARGETS[*]}" \
    "run: scripts/pre-push.sh --integration   (throwaway Postgres; or skip once: AA_PREPUSH_SKIP_INTEGRATION=1, and say so in the PR body)"
}

# free_port: a TCP port nothing listens on (never 5432).
free_port() {
  "$PY" -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1]); s.close()'
}

# find_initdb: AA_PREPUSH_INITDB when set (tests), else the newest local initdb (Debian layout first), or nothing.
find_initdb() {
  local c
  [[ -n ${AA_PREPUSH_INITDB:-} ]] && { echo "$AA_PREPUSH_INITDB"; return; }
  for c in $(ls -d /usr/lib/postgresql/*/bin/initdb 2>/dev/null | sort -V -r); do [[ -x $c ]] && { echo "$c"; return; }; done
  command -v initdb 2>/dev/null || true
}

PG_TMP=""
PG_BIN=""
stop_scratch_pg() {
  [[ -n $PG_TMP ]] || return 0
  "$PG_BIN/pg_ctl" -D "$PG_TMP/data" -m fast -w stop >/dev/null 2>&1
  rm -rf "$PG_TMP"
  PG_TMP=""
}

# start_scratch_pg: a throwaway cluster (superuser cistest, database cis_integration_test, role app_user as CI's setup
# step) on a free port; sets PG_PORT. Lesson S246: no "local Postgres has no superuser" excuse. Call it directly, never
# in $(...): PG_TMP / PG_BIN must reach this shell, or stop_scratch_pg cannot stop the cluster (it leaked, S271 l22).
PG_PORT=""
start_scratch_pg() {
  local initdb port; initdb=$(find_initdb)
  [[ -n $initdb ]] || return 1
  PG_BIN=${initdb%/initdb}
  PG_TMP=$(mktemp -d "${TMPDIR:-/tmp}/pre-push-pg.XXXXXX") || return 1
  port=$(free_port) || return 1
  "$initdb" -D "$PG_TMP/data" -U postgres -A trust >"$PG_TMP/initdb.log" 2>&1 || { cat "$PG_TMP/initdb.log" >&2; return 1; }
  "$PG_BIN/pg_ctl" -D "$PG_TMP/data" -l "$PG_TMP/pg.log" -w \
    -o "-p $port -c listen_addresses=127.0.0.1 -c unix_socket_directories='' -c fsync=off -c autovacuum=off -c timezone=UTC" \
    start >/dev/null || { cat "$PG_TMP/pg.log" >&2; return 1; }
  # AA-1425 (lesson S313 "local lane Postgres runs in UTC like CI"): initdb copies the machine's zone (+07 here) into
  # postgresql.conf, so date / now() tests that pass in CI (UTC) failed or passed by luck locally. Refuse otherwise.
  local tz; tz=$("$PG_BIN/psql" -h 127.0.0.1 -p "$port" -U postgres -d postgres -tAc "SHOW timezone" 2>/dev/null)
  if [[ $tz != UTC && $tz != Etc/UTC ]]; then
    echo "!! [integration] the throwaway Postgres runs in timezone '${tz:-unknown}', not UTC like CI" >&2; return 1
  fi
  "$PG_BIN/psql" -q -h 127.0.0.1 -p "$port" -U postgres -d postgres -v ON_ERROR_STOP=1 \
    -c "CREATE USER cistest WITH PASSWORD 'cistest' SUPERUSER" \
    -c "CREATE DATABASE cis_integration_test OWNER cistest" \
    -c "CREATE ROLE app_user LOGIN PASSWORD 'appuser123'" >/dev/null || return 1
  PG_PORT=$port
}

# run_integration (--integration): run INTEGRATION_TARGETS on CIS_TEST_DB_PORT or a throwaway cluster; on a pass with
# a clean tracked tree, write the stamp the hook reads.
run_integration() {
  read_integration_targets
  if (( ${#INTEGRATION_TARGETS[@]} == 0 )); then echo "pre-push --integration: no integration test file matches the diff vs $BASE; nothing to run."; return 0; fi
  if ! "$PY" -c 'import psycopg2, fakeredis, pytest_asyncio' >/dev/null 2>&1; then
    echo "!! [integration] psycopg2 / fakeredis / pytest-asyncio are not installed for $PY"
    echo "   install: \"$PY\" -m $INTEGRATION_INSTALL"
    return 1
  fi
  local port=${CIS_TEST_DB_PORT:-} rc dirty
  if [[ $port == 5432 ]]; then
    echo "!! [integration] CIS_TEST_DB_PORT=5432: the conftest drops and re-creates schemas; use a throwaway cluster (lesson S248)."
    return 1
  fi
  if [[ -z $port ]]; then
    trap stop_scratch_pg EXIT
    start_scratch_pg || {
      echo "!! [integration] no Postgres: set CIS_TEST_DB_PORT to a throwaway cluster, or install PostgreSQL (initdb) locally"
      return 1
    }
    port=$PG_PORT
    echo "throwaway Postgres on 127.0.0.1:$port ($PG_TMP, removed after the run)"
  fi
  echo "==> [integration] pytest on ${#INTEGRATION_TARGETS[@]} file(s): ${INTEGRATION_TARGETS[*]}"
  env -u AWS_PROFILE "${UNIT_ENV[@]}" CIS_TEST_DB_HOST=127.0.0.1 CIS_TEST_DB_PORT="$port" \
    DATABASE_URL="postgresql://cistest:${CIS_TEST_DB_PASS:-cistest}@127.0.0.1:$port/cis_integration_test" REDIS_URL=redis://localhost:6379 \
    AWS_CONFIG_FILE=/dev/null AWS_SHARED_CREDENTIALS_FILE=/dev/null AWS_EC2_METADATA_DISABLED=true \
    "$PY" -m pytest -q --tb=short -p no:cacheprovider "${INTEGRATION_TARGETS[@]}"
  rc=$?
  stop_scratch_pg
  if (( rc != 0 )); then echo "!! [integration] failed (exit $rc): no stamp written"; return "$rc"; fi
  dirty=$(git status --porcelain --untracked-files=no 2>/dev/null)
  if [[ -n $dirty ]]; then
    echo "note: passed, but tracked files are modified: commit them and run --integration again (the stamp names committed code)."
    return 0
  fi
  local key dir; key=$(integration_key "$HEAD_REF" "${INTEGRATION_TARGETS[@]}"); dir=$(stamp_dir)
  mkdir -p "$dir" && printf '%s %s on %s\n%s\n' "$(date -u +%FT%TZ)" "$(git rev-parse --short "$HEAD_REF")" \
    "$("$PY" -c 'import sys; print(sys.version.split()[0])')" "${INTEGRATION_TARGETS[*]}" >"$dir/$key"
  echo "integration: passed; stamp $key written (the pre-push hook accepts this code's changed integration tests)."
}

# do_frontend_kit: the dependency-free kit checks (no node_modules needed): core self-check, no --aa-* definition
# outside core/tokens.css, no inline disable of a kit rule in page code, and the ESLint suppressions file does not
# grow against the diff base (new entries only in files the base did not have) (CI: Frontend Build "Kit core
# self-check" + Frontend Lint "Suppressions do not grow" and "No inline disable of a kit rule").
# ci_node_tests [WORKFLOW...]: the distinct `node --test ...` commands of the workflows (default: ci.yml and
# admin-routes.yml), one per line, `run: ` stripped. Every one runs in frontend/ in CI.
ci_node_tests() {
  local files=("$@")
  (( ${#files[@]} )) || files=(.github/workflows/ci.yml .github/workflows/admin-routes.yml)
  sed -nE 's/^[[:space:]]*(-[[:space:]]+)?(run:[[:space:]]+)?(node --test [^$`;|&]*[^$`;|&[:space:]])[[:space:]]*$/\3/p' "${files[@]}" 2>/dev/null \
    | awk '!seen[$0]++'
}

# do_frontend_node: the CI node test list (ci_node_tests) in frontend/; no command found is a failure (the reader broke).
do_frontend_node() {
  local cmds=()
  mapfile -t cmds < <(ci_node_tests)
  if (( ${#cmds[@]} == 0 )); then
    fail_check frontend_node "no 'node --test' line found in the workflows" "fix ci_node_tests in scripts/pre-push.sh"
    return
  fi
  node_check frontend frontend_node bash -c 'for c in "$@"; do echo "\$ $c"; read -ra argv <<<"$c"; "${argv[@]}" || exit $?; done' _ "${cmds[@]}"
}

do_frontend_kit() {
  if ! command -v node >/dev/null 2>&1; then fail_check frontend_kit "node is not installed" "install Node 22 (CI: setup-node 22)"; return; fi
  local base_file=$LOG_DIR/base-eslint-suppressions.json base_list=$LOG_DIR/base-frontend-files.txt supp=(true)
  if git show "$BASE:frontend/eslint-suppressions.json" >"$base_file" 2>/dev/null \
    && git ls-tree -r --name-only "$BASE" -- frontend/ | sed 's#^frontend/##' >"$base_list"; then
    supp=(node app/_kit/core/check-kit-copy.mjs --suppressions "$base_file" eslint-suppressions.json --base-files "$base_list")
    # AA-1201: like CI, a rule this change switches on (scripts/kit-new-rules.mjs, needs node_modules) may freeze its
    # existing violations once; without node_modules or on its failure every rule must shrink (fails closed, as CI).
    local new_rules=""
    if [[ -d frontend/node_modules/eslint ]]; then
      new_rules=$(cd frontend && node scripts/kit-new-rules.mjs "$BASE" 2>/dev/null) || new_rules=""
    fi
    if [[ -n $new_rules ]]; then supp+=(--new-rules "$new_rules"); fi
  fi
  run_check frontend_kit "kit core self-check + --css + no kit disable + suppressions growth vs $BASE (frontend/)" bash -c '
    cd frontend || exit 2
    node app/_kit/core/check-kit-copy.mjs --self || exit $?
    node app/_kit/core/check-kit-copy.mjs --css . || exit $?
    node app/_kit/core/check-kit-copy.mjs --copy-text . || exit $?
    node app/_kit/core/check-kit-copy.mjs --no-kit-disable app --ignore _kit/core || exit $?
    "$@"' _ "${supp[@]}"
}

# do_frontend_lint: ESLint (kit preset at error + bulk suppressions) on the changed frontend files, or on all of
# frontend/ when the config, the rules or the suppressions changed (frontend_lint_targets). In --full / --ci mode the
# CI command itself: prune, then the committed file must equal the pruned one.
do_frontend_lint() {
  local targets=()
  if [[ $MODE == full ]]; then
    node_check frontend frontend_lint bash -c 'npx eslint --prune-suppressions && git diff --exit-code -- eslint-suppressions.json'
    return
  fi
  mapfile -t targets < <(frontend_lint_targets "${CHANGED[@]}")
  if (( ${#targets[@]} == 0 )); then RESULTS+=("SKIP  -     frontend_lint (no changed file ESLint reads)"); return; fi
  node_check frontend frontend_lint npx eslint --no-warn-ignored -- "${targets[@]}"
}

# do_code_health: AA-1097 complexity + file-size ratchets (.github/scripts/code_health.py) against the diff base, the
# way CI runs them: Python complexity and file size always (Lint job), TypeScript complexity when frontend/ or the
# ratchet files changed, or in full mode (Frontend Lint job; needs frontend/node_modules). A missing ruff or
# node_modules is a visible SKIP outside --ci (CI installs both).
do_code_health() {
  [[ -f .github/scripts/code_health.py ]] || { RESULTS+=("SKIP  -     code_health (no .github/scripts/code_health.py)"); return; }
  local kinds=python,files f allow=(--allow-missing-tools)
  [[ $CI_MODE == 1 ]] && allow=()
  for f in "${CHANGED[@]}"; do
    case $f in frontend/*|.github/code-health*|.github/scripts/code_health*) kinds=python,files,typescript ;; esac
  done
  [[ $MODE == full ]] && kinds=python,files,typescript
  run_check code_health "$PY .github/scripts/code_health.py check --kind $kinds --base $BASE" \
    "$PY" .github/scripts/code_health.py check --kind "$kinds" --base "$BASE" "${allow[@]}"
}

# gitleaks_probe EXE: runs `EXE version`; sets GL_V (the version, no leading v) or, when it does not run or prints no
# version, GL_V="" and GL_WHY (the reason). S294: a mise shim with no global version answers "No version is set for
# shim: gitleaks" (exit 1); it used to be taken as the binary and blocked pushes with "gitleaks unreadable" (S284, S289,
# S293 lessons) although a working v8.30.1 sat in the workspace and in the mise install dir.
GL_V="" GL_WHY=""
gitleaks_probe() {
  local out rc=0 first
  GL_V="" GL_WHY=""
  out=$("$1" version 2>&1 </dev/null) || rc=$?
  first=$({ grep -v '^[[:space:]]*$' <<<"$out" || true; } | head -1 | cut -c1-160)
  if (( rc == 127 )) && [[ ! -e $1 ]]; then GL_WHY="not found"; return 0; fi
  if (( rc != 0 )); then GL_WHY="\`gitleaks version\` exit $rc${first:+ ($first)}"; return 0; fi
  GL_V=$({ grep -oE '[0-9]+\.[0-9]+\.[0-9]+' <<<"$out" || true; } | head -1)
  [[ -z $GL_V ]] && GL_WHY="\`gitleaks version\` printed no version (${first:-empty})"
  return 0
}

# gitleaks_resolve: sets GL_EXE / GL_VERSION (empty: none works) and GL_SKIPPED (each candidate passed over, and why).
# Same order as the root resolver (AA-Ecosys tools/github/gitleaks_resolve.py); a candidate whose `gitleaks version`
# fails is passed over for the next one:
#   1. $AA_GITLEAKS: when it runs it wins as given (do_gitleaks still checks its version against the CI pin);
#   2. the workspace copy <dir>/.tmp-session/gitleaks-8301/gitleaks in a parent directory of this checkout (the repo
#      sits at <workspace>/apps/AA-CIS-App, a lane worktree under <workspace>/.tmp-session/wt/), taken at the pin only;
#   3. the mise install of the pin, <mise data dir>/installs/gitleaks/<pin>/gitleaks ($MISE_DATA_DIR, else
#      $XDG_DATA_HOME/mise, else ~/.local/share/mise), taken at the pin only;
#   4. every `gitleaks` on PATH, in PATH order: the first at the pin, else the first that runs (do_gitleaks then
#      reports the version gap).
GL_EXE="" GL_VERSION="" GL_SKIPPED=""
gitleaks_resolve() {
  local c d data first_exe="" first_v="" seen=$'\n' key pinned=()
  GL_EXE="" GL_VERSION="" GL_SKIPPED=""
  if [[ -n ${AA_GITLEAKS:-} ]]; then
    seen+="$(realpath -q -- "$AA_GITLEAKS" 2>/dev/null || echo "$AA_GITLEAKS")"$'\n'
    gitleaks_probe "$AA_GITLEAKS"
    if [[ -n $GL_V ]]; then GL_EXE=$AA_GITLEAKS GL_VERSION=$GL_V; return 0; fi
    GL_SKIPPED+="${GL_SKIPPED:+; }AA_GITLEAKS=$AA_GITLEAKS: $GL_WHY"
  fi
  d=$(pwd -P)
  while [[ -n $d && $d != / ]]; do
    [[ -f $d/$GITLEAKS_LOCAL ]] && pinned+=("$d/$GITLEAKS_LOCAL")
    d=$(dirname "$d")
  done
  data=${MISE_DATA_DIR:-}
  if [[ -z $data && -n ${XDG_DATA_HOME:-} ]]; then data=$XDG_DATA_HOME/mise; fi
  if [[ -z $data && -n ${HOME:-} ]]; then data=$HOME/.local/share/mise; fi
  c=$data/installs/gitleaks/$GITLEAKS_VERSION/gitleaks
  [[ -n $data && -f $c ]] && pinned+=("$c")
  for c in ${pinned[@]+"${pinned[@]}"}; do
    key=$(realpath -q -- "$c" 2>/dev/null || echo "$c")
    [[ $seen == *$'\n'"$key"$'\n'* ]] && continue
    seen+="$key"$'\n'
    if [[ ! -x $c ]]; then GL_SKIPPED+="${GL_SKIPPED:+; }$c: not executable"; continue; fi
    gitleaks_probe "$c"
    if [[ $GL_V == "$GITLEAKS_VERSION" ]]; then GL_EXE=$c GL_VERSION=$GL_V; return 0; fi
    GL_SKIPPED+="${GL_SKIPPED:+; }$c: ${GL_WHY:-version $GL_V, not the CI pin $GITLEAKS_VERSION}"
  done
  local IFS=:
  for d in ${PATH:-}; do
    c=$d/gitleaks
    [[ -n $d && -f $c && -x $c ]] || continue
    key=$(realpath -q -- "$c" 2>/dev/null || echo "$c")
    [[ $seen == *$'\n'"$key"$'\n'* ]] && continue
    seen+="$key"$'\n'
    gitleaks_probe "$c"
    if [[ -z $GL_V ]]; then GL_SKIPPED+="${GL_SKIPPED:+; }$c: $GL_WHY"; continue; fi
    if [[ $GL_V == "$GITLEAKS_VERSION" ]]; then GL_EXE=$c GL_VERSION=$GL_V; return 0; fi
    if [[ -z $first_exe ]]; then first_exe=$c first_v=$GL_V; fi
  done
  GL_EXE=$first_exe GL_VERSION=$first_v
  return 0
}

# do_gitleaks: scan the pushed commits the way secret-scan.yml does (lessons S250-S266, CIS #1066 / #1109 / #1181: a
# fix-up push to a PR branch was not scanned before it reached GitHub, and each leak cost a squash rewrite).
do_gitleaks() {
  if [[ ${AA_SKIP_GITLEAKS:-} == 1 ]]; then
    warn_result gitleaks "skipped (AA_SKIP_GITLEAKS=1): CI's Secret Scan is the only scan of these commits"; return
  fi
  local exe have rules name hint passed
  hint="install gitleaks v$GITLEAKS_VERSION (github.com/gitleaks/gitleaks/releases, linux_x64 tar.gz checked against the release checksums) on PATH or at <workspace>/$GITLEAKS_LOCAL, or set AA_GITLEAKS; skip once: AA_SKIP_GITLEAKS=1 git push"
  gitleaks_resolve
  exe=$GL_EXE have=$GL_VERSION passed=${GL_SKIPPED:+; passed over: $GL_SKIPPED}
  if [[ -z $exe ]]; then fail_check gitleaks "no working gitleaks binary$passed" "$hint"; return; fi
  if [[ $have != "$GITLEAKS_VERSION" ]]; then
    fail_check gitleaks "gitleaks $have at $exe; CI uses $GITLEAKS_VERSION$passed" "$hint"; return
  fi
  if [[ -n $GL_SKIPPED ]]; then echo "   gitleaks: $exe (passed over: $GL_SKIPPED)"; fi
  # The rules come from the BASE (as CI reads them), so a branch cannot allowlist its own leak.
  rules="$LOG_DIR/gitleaks-rules"; mkdir -p "$rules"
  for name in .gitleaks.toml .gitleaksignore; do
    git show "$BASE:$name" >"$rules/$name" 2>/dev/null || : >"$rules/$name"
  done
  local cfg=(); [[ -s $rules/.gitleaks.toml ]] && cfg=(-c "$rules/.gitleaks.toml")
  run_check gitleaks "gitleaks $GITLEAKS_VERSION on $BASE..$HEAD_REF (rules from $BASE)" \
    "$exe" git . --log-opts="--no-renames $BASE..$HEAD_REF" "${cfg[@]}" -i "$rules/.gitleaksignore" --redact --no-banner
}

main() {
  cd "$(git rev-parse --show-toplevel)" || exit 2
  # S272 incident: git exports GIT_DIR (and friends) to a hook. A test that runs `git init` / `git config` / `git commit`
  # in a temp dir with the inherited env then writes into THIS clone (core.bare=true, user=ci, fake commits, a rewritten
  # origin/main shared by every worktree). Drop them once cwd is the top level, so git finds the repo by itself.
  unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE GIT_COMMON_DIR GIT_OBJECT_DIRECTORY GIT_ALTERNATE_OBJECT_DIRECTORIES \
    GIT_NAMESPACE GIT_PREFIX GIT_CEILING_DIRECTORIES GIT_DISCOVERY_ACROSS_FILESYSTEM
  MODE=fast CI_MODE=0 DRY=0 ONLY="" HEAD_REF=HEAD BASE=${AA_PREPUSH_BASE:-origin/main} RUN_INTEGRATION=0 SELECT_ONLY=0
  [[ ${AA_PREPUSH:-} == full ]] && MODE=full
  while (( $# )); do
    case $1 in
      --full) MODE=full ;;
      --fast) MODE=fast ;;
      --ci) CI_MODE=1; MODE=full ;;
      --self-test) self_test; exit $? ;;
      --integration) RUN_INTEGRATION=1 ;;
      --select-only) SELECT_ONLY=1 ;;
      --dry-run) DRY=1 ;;
      --only|--base|--head)
        if (( $# < 2 )); then echo "pre-push: $1 needs a value (usage: $1 <value>; see --help)" >&2; exit 2; fi
        case $1 in --only) ONLY=",$2,";; --base) BASE=$2;; --head) HEAD_REF=$2;; esac
        shift ;;
      -h|--help) sed -n '2,/^set /{/^#/p}' "$SELF"; exit 0 ;;
      *) echo "pre-push: unknown argument $1 (see --help)" >&2; exit 2 ;;
    esac
    shift
  done
  if [[ $SELECT_ONLY == 1 ]]; then select_only "$BASE" "$HEAD_REF"; exit 0; fi
  PY=$(pick_python)

  CHANGED=()
  if [[ $CI_MODE == 0 ]]; then
    if git rev-parse -q --verify "$BASE^{commit}" >/dev/null && git merge-base "$BASE" "$HEAD_REF" >/dev/null 2>&1; then
      mapfile -d '' -t CHANGED < <(changed_files "$BASE" "$HEAD_REF")
    else
      echo "pre-push: cannot diff $HEAD_REF against $BASE. Run: git fetch origin   (or pass --base <ref>, or --ci for every check)"
      echo "Bypass this hook once with: git push --no-verify"
      exit 2
    fi
  fi
  if [[ $RUN_INTEGRATION == 1 ]]; then
    if [[ $CI_MODE == 1 ]]; then echo "pre-push: --integration reads the diff; it does not combine with --ci" >&2; exit 2; fi
    RESULTS=()
    check_pins || exit 1
    run_integration; exit $?
  fi
  local plan=() id
  mapfile -t plan < <(plan_checks "$MODE" "$CI_MODE" "${CHANGED[@]}")
  # AA-1024 G14: every local push scans its commits (CI runs its own Secret Scan job, so not in --ci).
  [[ $CI_MODE == 0 ]] && plan+=(lean_guard gitleaks)
  if [[ -n $ONLY ]]; then
    local kept=(); for id in "${plan[@]}"; do [[ $ONLY == *",$id,"* ]] && kept+=("$id"); done; plan=("${kept[@]}")
  fi

  local label=$MODE; [[ $CI_MODE == 1 ]] && label+=", --ci"
  echo "pre-push ($label): ${#CHANGED[@]} changed file(s) vs $BASE; python: $PY"
  echo "checks: ${plan[*]}"
  check_versions
  if [[ $CI_MODE == 0 && -n $(git status --porcelain --untracked-files=no 2>/dev/null) ]]; then
    echo "note: the working tree has uncommitted changes; the checks read the working tree, the push sends commits."
  fi
  [[ $DRY == 1 ]] && exit 0
  # Stop before minutes of tests that fail (or pass) only because of a local version drift; CI installs the pins.
  if [[ $CI_MODE == 0 && " ${plan[*]} " =~ \ (unit|integration)\  ]]; then
    check_pins || { echo; echo "Blocked before the checks ran (pins). Bypass the hook once: git push --no-verify"; exit 1; }
  fi
  LOG_DIR=$(mktemp -d "${TMPDIR:-/tmp}/pre-push.XXXXXX") || exit 2

  local existing=() f
  for f in "${CHANGED[@]}"; do [[ -f $f ]] && existing+=("$f"); done

  for id in "${plan[@]}"; do
    case $id in
      resource_ids) run_check "$id" "$PY .github/scripts/check_resource_ids.py" "$PY" .github/scripts/check_resource_ids.py ;;
      text_guard)
        if [[ $CI_MODE == 1 ]]; then
          run_check "$id" "$PY -m services.golden_set.text_guard scan" "$PY" -m services.golden_set.text_guard scan
        else
          run_check "$id" "$PY -m services.golden_set.text_guard scan (markers only without GOLDEN_GUARD_KEY)" \
            env GOLDEN_GUARD_REQUIRE_KEY=false "$PY" -m services.golden_set.text_guard scan
        fi ;;
      quality_lint) run_check "$id" "$PY -m services.quality.lint --report" "$PY" -m services.quality.lint --report ;;
      code_health) do_code_health ;;
      flake8)
        local targets=()
        if [[ $MODE == full ]]; then targets=("${FLAKE8_SCOPE[@]}")
        else mapfile -t targets < <(flake8_targets "${existing[@]}"); fi
        if (( ${#targets[@]} == 0 )); then RESULTS+=("SKIP  -     flake8 (only deleted files in scope)"); continue; fi
        # CI installs flake8 + flake8-bugbear: without the plugin the B checks silently do not run, so it is required.
        local flake=() fver=""
        if fver=$("$PY" -m flake8 --version 2>/dev/null); then flake=("$PY" -m flake8)
        elif command -v flake8 >/dev/null 2>&1 && fver=$(flake8 --version 2>/dev/null); then flake=(flake8)
        fi
        if (( ${#flake[@]} == 0 )); then
          fail_check "$id" "flake8 is not installed" "install: \"$PY\" -m $FLAKE8_INSTALL"; continue
        fi
        if [[ $fver != *flake8-bugbear* ]]; then
          fail_check "$id" "flake8 runs without flake8-bugbear (CI runs the B checks)" "install: \"$PY\" -m $FLAKE8_INSTALL"
          continue
        fi
        run_check "$id" "flake8 ${targets[*]} (CI flags)" "${flake[@]}" "${targets[@]}" "${FLAKE8_ARGS[@]}" ;;
      unit) do_unit ;;
      integration) do_integration ;;
      frontend_kit) do_frontend_kit ;;
      frontend_node) do_frontend_node ;;
      frontend_tsc) node_check frontend "$id" npx tsc --noEmit -p . ;;
      frontend_lint) do_frontend_lint ;;
      lean_guard) run_check "$id" "$PY -B tools/repo/lean_guard.py --base $BASE --head $HEAD_REF (change-guard.yml lean)" \
        "$PY" -B tools/repo/lean_guard.py --base "$BASE" --head "$HEAD_REF" --allow-missing-base ;;
      gitleaks) do_gitleaks ;;
    esac
  done

  echo
  echo "---- pre-push summary ($(elapsed "$TOTAL_START" "$(now)")s) ----"
  printf '  %s\n' "${RESULTS[@]}"
  if (( BLOCKED )); then
    echo
    echo "Push blocked: a check above fails the same way in CI, or a tool CI uses is missing (see the lines under each failure)."
    echo "Fix it, or bypass this hook once with: git push --no-verify"
    exit 1
  fi
  rm -rf "$LOG_DIR"
  echo "All checks passed."
}

main "$@"
