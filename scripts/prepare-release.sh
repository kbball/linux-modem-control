#!/usr/bin/env bash
# make release-prep VERSION=X.Y.Z: set VERSION, and cut CHANGELOG's Unreleased section into a dated version section.
# Merge the result, then push the tag vX.Y.Z.
set -euo pipefail
cd "$(dirname "$0")/.."
v="${1:-}"
[[ "$v" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || { echo "usage: $0 X.Y.Z" >&2; exit 2; }
[[ "$(git branch --show-current)" != main ]] || { echo "do this on a branch, not main" >&2; exit 1; }
grep -q '^## \[Unreleased\]' CHANGELOG.md || { echo "CHANGELOG.md has no Unreleased section" >&2; exit 1; }
printf '%s\n' "$v" > VERSION
python3 - "$v" <<'PY'
import datetime, re, sys
v = sys.argv[1]
s = open("CHANGELOG.md").read()
s = s.replace("## [Unreleased]\n", f"## [Unreleased]\n\n## [{v}] - {datetime.date.today()}\n", 1)
open("CHANGELOG.md", "w").write(s)
PY
scripts/check-version.sh
echo "Prepared $v. Review CHANGELOG.md, commit, open a PR, and after merging push the tag v$v."
