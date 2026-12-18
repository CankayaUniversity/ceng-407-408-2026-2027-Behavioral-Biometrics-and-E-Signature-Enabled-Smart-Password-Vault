#!/bin/bash
# Run from a logged-in macOS desktop with Keychain access.
set -euo pipefail
cd "$(dirname "$0")/.."
[[ "$(uname -s)" == Darwin ]] || { echo "APP-07 requires macOS." >&2; exit 1; }

report="$PWD/docs/results/demo-rehearsal.md"
work=$(mktemp -d "${TMPDIR:-/tmp}/heisenberg-demo.XXXXXXXX")
trap 'rm -rf "$work"' EXIT
kit=apps/desktop/ui/app-ui-kit
revision=$(git rev-parse HEAD)
git clone --quiet --no-hardlinks "$PWD" "$work/source"
# Exercise the working tree candidate before commit.
git diff --no-ext-diff --binary HEAD -- "$kit" > "$work/desktop.patch"
demo_test=tests/integration/test_desktop_demo.py
cp "$demo_test" "$work/source/$demo_test"
cd "$work/source"
[[ "$(git rev-parse HEAD)" == "$revision" ]]
if [[ -s "$work/desktop.patch" ]]; then
  git apply "$work/desktop.patch"
fi
digest=$(shasum -a 256 "$work/desktop.patch" | cut -d ' ' -f 1)
printf '\n### %s UTC · macOS %s (%s)\n\n' "$(date -u '+%Y-%m-%d %H:%M:%S')" "$(sw_vers -productVersion)" "$(uname -m)" >> "$report"
printf 'Base `%s` · tracked UI patch SHA-256 `%s` · %s · Node %s · npm %s\n\n' \
  "$revision" "$digest" "$(python3 -V)" "$(node -v)" "$(npm -v)" >> "$report"

step() {
  local name=$1
  shift
  echo "APP-07 — $name"
  if "$@"; then
    printf -- '- %s — PASS\n' "$name" >> "$report"
  else
    printf -- '- %s — FAILED. Acceptance incomplete. Start a new pair after recovery.\n' "$name" >> "$report"
    exit 1
  fi
}

unset PYTHONPATH PYTHONHOME HEISENBERG_AUTOFILL_DIRECTORY ELECTRON_RUN_AS_NODE
export HEISENBERG_TEST_AUTOFILL=0 AI07_POLICY_MODE=legacy
export HEISENBERG_LOCAL_BACKEND_PORT=${HEISENBERG_LOCAL_BACKEND_PORT:-18047}
step "Fresh virtual environment" python3 -m venv .venv
export HEISENBERG_PYTHON="$PWD/.venv/bin/python"
step "Python dependencies" "$HEISENBERG_PYTHON" -m pip install -r requirements.txt
step "Desktop service continuity" "$HEISENBERG_PYTHON" -m pytest -q "$demo_test"
cd "$kit"
step "Locked npm install" npm ci --no-audit --no-fund
step "Electron executable" node -e 'require("node:fs").accessSync(require("electron"), require("node:fs").constants.X_OK)'
step "Web build" npm run build --workspace=web
step "Device regression tests" npm run test:device-pairing
for run in 1 2; do
  step "Electron walk $run (restart, account, vault, risk, reauth, sign-out)" node tests/vault.smoke.mjs --demo
done
printf '\n**PASS — two consecutive isolated Electron walks.**\n' >> "$report"
echo "APP-07 passed twice. See $report"
