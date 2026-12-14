#!/usr/bin/env bash
# Push e2e/demo-service to an (empty) GitHub repo you created for E2E testing.
#   e2e/push_demo_repo.sh https://github.com/<you>/sre-agent-demo-service.git
# Re-running force-resets main back to the buggy version, so every E2E run
# starts from the same state.
set -euo pipefail
url="${1:?usage: $0 <https clone url of an empty test repo>}"
here="$(cd "$(dirname "$0")" && pwd)"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT

cp -R "$here/demo-service/." "$tmp/"
find "$tmp" -name __pycache__ -prune -exec rm -rf {} +
cd "$tmp"
git init -q -b main
git add -A
git -c user.name="sre-e2e" -c user.email="sre-e2e@example.invalid" commit -qm "demo-service baseline (log rotation bug)"
git push -q --force "$url" main
echo "Pushed demo-service baseline to $url (main)"
