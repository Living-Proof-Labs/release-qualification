<!-- SPDX-License-Identifier: Apache-2.0 -->

# Qualification report history

Review the qualifying results here:
**[Qualification report history](reports/index.html)**.

The history page is the standalone report viewer for the recent
[Qualify](qualification-matrix.md#when-it-runs) results from `main`, the same
viewer that `verification-report-template` publishes, served directly without a
summary page in front of it. It is rebuilt each time the manual is published: on
every release, and whenever a Qualify run on `main` finishes. Earlier
publications served the viewer under `docs/reports/history/`; that address now
redirects to `docs/reports/index.html` and keeps `#run=` deep links.

## Reports by livingproof version

Each completed [Qualify](https://github.com/Living-Proof-Labs/release-qualification/actions/workflows/qualify.yml)
run on the default branch is also published at
`reports/<livingproof-version>/index.html` under the site root, for example
`reports/17.9.33/index.html#run=<id>`. That index holds every saved case from
that Qualify run. If the same version is qualified again, the newer completed
main run replaces that version's report. The
[rolling report history](reports/index.html) remains available for browsing.

GitHub Pages replaces the whole site on each deployment.
`livingproof-evaluator-mcp.versioned_reports` restores every earlier version
from the previously published site and refuses to deploy if an earlier report
cannot be restored. Large JSON evidence is stored compressed and decompressed by
the browser; the rolling viewer reads identical evidence from the matching
versioned report. Both changes keep the site within the GitHub Pages size limit.

## Last passing set

[`qualification/last-passing.json`](../qualification/last-passing.json) is the
permanent record of the most recent baseline run in which every combination
passed. A person records it from the Qualify proposal by pull request, as
[Record the last passing set](qualification-matrix.md#record-the-last-passing-set)
describes. It stays committed in the repository, including after results
artifacts expire; the report viewer does not repeat it.

## How the history is built

`task manual:build` runs
[`tools/manual/prepare_reports.py`](../tools/manual/prepare_reports.py) before
rendering the manual:

1. `livingproof-results-github-actions list` and `load` fetch the recent
   `livingproof-results-*` artifacts that the Qualify workflow saved on the
   default branch.
2. The recent selection stays at its configured limit (50 by default). A
   retained accepted review outside that window restores only its exact,
   verified original Qualify Results; these reviewed runs are additional
   entries in the viewer, so existing direct and interactive report links work.
   A missing or expired original is reported as unavailable during the build,
   not replaced with a different run.
3. `livingproof-evaluator-mcp`'s `review_history` overlays accepted review
   revisions and assembles them with `livingproof-reporter` into one static
   report viewer.
4. The script places that viewer directly at `docs/reports/`, so
   `docs/reports/index.html` is the viewer, adds redirects under
   `docs/reports/history/` for the former address, and copies the last passing
   set beside it as `docs/reports/last-passing.json`. The build passes
   `docs/reports/` through into the published manual unchanged, outside the
   manual's own layout.

In continuous integration the build sets `QUALIFICATION_HISTORY=required`, so a
history that cannot be loaded fails the build rather than publishing a
placeholder. A local build without `GH_TOKEN`, or with
`QUALIFICATION_HISTORY=offline`, writes a short
placeholder instead of the viewer.

Results artifacts expire after their retention period, so the history shows the
runs that are still stored; failed combinations and pull request runs stay in the
[Qualify workflow runs](https://github.com/Living-Proof-Labs/release-qualification/actions/workflows/qualify.yml).

The selection rules this history relies on (every saved default-branch run is
listed, pull request runs are not) are qualified against the released tools in
[Qualify public report History](public-history-qualification.md).
