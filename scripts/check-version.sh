#!/usr/bin/env bash
# CI check: VERSION is semver, it is the version pyproject.toml reads, and CHANGELOG.md has a section for it
# (or the change is still under Unreleased).
set -euo pipefail
cd "$(dirname "$0")/.."
v="$(tr -d '[:space:]' < VERSION)"
[[ "$v" =~ ^[0-9]+\.[0-9]+\.[0-9]+(-[0-9A-Za-z.]+)?$ ]] || { echo "VERSION '$v' is not semver" >&2; exit 1; }
grep -q '^version = { file = \["VERSION"\] }' pyproject.toml || { echo "pyproject.toml must read VERSION" >&2; exit 1; }
grep -q "^## \[$v\]" CHANGELOG.md || grep -q '^## \[Unreleased\]' CHANGELOG.md \
  || { echo "CHANGELOG.md has neither a [$v] section nor [Unreleased]" >&2; exit 1; }
echo "version $v ok"
