<!-- SPDX-License-Identifier: Apache-2.0 -->

# Qualification report history

Review the qualifying results here:
**[Qualification report history](reports/index.html)**.

The history page lists the recorded last passing set and the recent
[Qualify](qualification-matrix.md#when-it-runs) results from `main`, with a
link from every run to the assembled report viewer. It is rebuilt each time the
manual is published: on every release, and whenever a Qualify run on `main`
finishes.

## Last passing set

[`qualification/last-passing.json`](../qualification/last-passing.json) is the
permanent record of the most recent baseline run in which every combination
passed. A person records it from the Qualify proposal by pull request, as
[Record the last passing set](qualification-matrix.md#record-the-last-passing-set)
describes. The history page summarizes it: the repository commit and Qualify
run, the runtime image, the verifier version and packages, and each
combination's run and verdict.

## How the history is built

`task manual:build` runs
[`tools/manual/prepare_reports.py`](../tools/manual/prepare_reports.py) before
rendering the manual:

1. `livingproof-results-github-actions list` and `load` fetch the recent
   `livingproof-results-*` artifacts that the Qualify workflow saved on the
   default branch.
2. `livingproof-reporter assemble` turns them into one static report viewer
   under `docs/reports/history/`.
3. The script writes `docs/reports/index.html`, the summary above, and a copy of
   the last passing set. The build passes `docs/reports/` through into the
   published manual unchanged.

In continuous integration the build sets `QUALIFICATION_HISTORY=required`, so a
history that cannot be loaded fails the build rather than publishing a
placeholder. A local build without `GH_TOKEN`, or with
`QUALIFICATION_HISTORY=offline`, writes the summary with a placeholder instead
of the viewer.

Results artifacts expire after their retention period, so the history shows the
runs that are still stored; failed combinations and pull request runs stay in the
[Qualify workflow runs](https://github.com/Living-Proof-Labs/release-qualification/actions/workflows/qualify.yml).

The selection rules this history relies on (every saved default-branch run is
listed, pull request runs are not) are qualified against the released tools in
[Qualify public report History](public-history-qualification.md).
