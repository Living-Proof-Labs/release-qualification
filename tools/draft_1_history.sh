#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Draft 1 qualification lane (#42): load the template-style report history, the
# livingproof-results-* saves of .github/workflows/verify-and-report.yml on the
# default branch, with the Results tools installed in the released RUNTIME image.
# Usage: tools/draft_1_history.sh load <output-dir>
# Exits non-zero when the history cannot be loaded or holds no runs.
set -euo pipefail

if [[ "${1:-}" != load || -z "${2:-}" ]]; then
  echo "usage: $0 load <output-dir>" >&2
  exit 2
fi
out="$2"
: "${RUNTIME:?RUNTIME must name the digest-pinned released image}"
: "${GITHUB_REPOSITORY:?}"

rm -rf "$out"
docker run --rm --user "$(id -u):$(id -g)" --entrypoint "" \
  -e HOME=/tmp -e GH_TOKEN \
  -v "$RUNNER_TEMP:$RUNNER_TEMP" \
  "$RUNTIME" \
  livingproof-results-github-actions load "$GITHUB_REPOSITORY" \
  --workflow verify-and-report.yml --prefix livingproof-results- --limit 20 \
  --output "$out"

if [[ ! -f "$out/index.json" ]]; then
  echo "The Draft 1 history load wrote no index.json." >&2
  exit 1
fi
count=$(python3 -c 'import json,sys; print(len(json.load(open(sys.argv[1]))["runs"]))' "$out/index.json")
if [[ "$count" == 0 ]]; then
  echo "The Draft 1 history holds no saved runs." >&2
  exit 1
fi
echo "Loaded $count Draft 1 history run(s)."
