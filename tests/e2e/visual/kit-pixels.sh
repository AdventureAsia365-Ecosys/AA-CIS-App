#!/usr/bin/env bash
# AA-1229 (root ADR 0016 decision 9) — check or update the kit gallery pixel baselines
# (tests/e2e/visual/kit-pixels.spec.ts, PNGs in tests/e2e/visual/kit-baselines/). The ONE way to run them, locally and
# in CI (.github/workflows/visual.yml job `pr`): the page is served and captured inside the pinned
# mcr.microsoft.com/playwright image whose version is the repo root's @playwright/test pin, so the fonts, Chromium and
# anti-aliasing are the same on a laptop and on the runner. Workflow: docs/context/kit-pixel-baselines.md.
#
# Usage (from the repo root; also `npm run kit:pixels` / `npm run kit:pixels:update`):
#   tests/e2e/visual/kit-pixels.sh             check: build the frontend (gallery on) and compare every capture, never
#                                              writing a baseline (--update-snapshots=none); a mismatch, a missing or a
#                                              stale baseline is red, and the planted self-test must be caught
#   tests/e2e/visual/kit-pixels.sh --update    update: write the baselines that changed or are missing and delete the
#                                              stale ones (--update-snapshots=changed); commit the PNGs it lists
#   --no-build                                 reuse frontend/.next (CI: the visual job has just built it)
#
# Needs: docker, `npm install` at the repo root (the Playwright pin), `npm ci` in frontend/. Diffs of a failed check
# (expected / actual / diff PNGs) land in tests/e2e/results/kit-pixels/; the self-tests' planted diffs (expected, not a
# regression) in tests/e2e/results/kit-pixels-selftest/.
#
# The build ignores frontend/.env*.local (moved aside for the build, put back on exit) and sets no NEXT_PUBLIC_*
# value, so a local update renders the same gallery as CI whatever the developer's machine has configured.
set -euo pipefail

MODE=check
BUILD=yes
for arg in "$@"; do
  case "$arg" in
    --update) MODE=update ;;
    --no-build) BUILD=no ;;
    -h|--help) sed -n '2,22p' "$0"; exit 0 ;;
    *) echo "kit-pixels: unknown argument $arg (see --help)" >&2; exit 2 ;;
  esac
done

ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)
cd "$ROOT"

PIN=$(node -p "require('./package.json').devDependencies['@playwright/test']")
case "$PIN" in
  [0-9]*.[0-9]*.[0-9]*) ;;
  *) echo "kit-pixels: @playwright/test must be pinned to an exact version in package.json (got $PIN)" >&2; exit 2 ;;
esac
HAVE=$(node -p "require('./node_modules/@playwright/test/package.json').version" 2>/dev/null || echo none)
if [ "$HAVE" != "$PIN" ]; then
  echo "kit-pixels: node_modules has @playwright/test $HAVE, the pin is $PIN: run npm install at the repo root" >&2
  exit 2
fi
[ -d frontend/node_modules ] || { echo "kit-pixels: run npm ci in frontend/ first" >&2; exit 2; }
command -v docker > /dev/null || { echo "kit-pixels: docker is required (the pinned Playwright image)" >&2; exit 2; }
IMAGE="mcr.microsoft.com/playwright:v${PIN}-noble"

if [ "$BUILD" = yes ]; then
  echo "kit-pixels: next build (KIT_GALLERY=1, without frontend/.env*.local)"
  # A developer's local env files must not reach the build (they can carry NEXT_PUBLIC_* values the CI build lacks).
  aside=()
  restore() { for f in "${aside[@]+"${aside[@]}"}"; do mv -f "$f.kit-pixels-aside" "$f"; done; }
  trap restore EXIT
  for f in frontend/.env.local frontend/.env.production.local frontend/.env.development.local; do
    if [ -f "$f" ]; then mv "$f" "$f.kit-pixels-aside"; aside+=("$f"); fi
  done
  unset_public=()
  while IFS= read -r name; do unset_public+=(-u "$name"); done < <(compgen -e | grep '^NEXT_PUBLIC_' || true)
  (cd frontend && env "${unset_public[@]}" \
    KIT_GALLERY=1 NEXT_TELEMETRY_DISABLED=1 NODE_OPTIONS=--max-old-space-size=2048 npm run build)
  restore
  aside=()
  trap - EXIT
fi
[ -f frontend/.next/BUILD_ID ] || { echo "kit-pixels: no frontend build (drop --no-build)" >&2; exit 2; }

if [ "$MODE" = update ]; then UPDATE=changed; else UPDATE=none; fi
rm -rf tests/e2e/results/kit-pixels tests/e2e/results/kit-pixels-selftest
echo "kit-pixels: $MODE in $IMAGE"

# The server runs inside the container too (its own loopback, port 3002), so no host networking is needed. The
# container runs as the caller's uid, so the PNGs it writes belong to the caller.
status=0
docker run --rm --init --ipc=host \
  --user "$(id -u):$(id -g)" \
  -e HOME=/tmp -e CI="${CI:-}" -e KIT_GALLERY=1 -e KIT_PIXELS=1 -e NEXT_TELEMETRY_DISABLED=1 \
  -e BASE_URL=http://127.0.0.1:3002 -e UPDATE="$UPDATE" \
  -v "$ROOT:/work" -w /work \
  "$IMAGE" bash -c '
    set -euo pipefail
    (cd frontend && exec node node_modules/next/dist/bin/next start -p 3002 -H 127.0.0.1 > /tmp/next.log 2>&1) &
    for _ in $(seq 1 60); do
      if node -e "fetch(\"http://127.0.0.1:3002/kit-gallery\").then(r => process.exit(r.ok ? 0 : 1), () => process.exit(1))"; then
        ready=1; break
      fi
      sleep 1
    done
    if [ -z "${ready:-}" ]; then cat /tmp/next.log; echo "kit-pixels: next start did not answer /kit-gallery" >&2; exit 1; fi
    node node_modules/@playwright/test/cli.js test -c playwright.config.ts --project=kit-pixels \
      --project=kit-pixels-selftest --update-snapshots="$UPDATE" --reporter=list
  ' || status=$?

if [ "$MODE" = update ]; then
  echo "kit-pixels: baselines written; review and commit:"
  git status --short -- tests/e2e/visual/kit-baselines/
fi
exit $status
