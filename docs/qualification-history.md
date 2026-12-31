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

Every completed [Qualify](https://github.com/Living-Proof-Labs/release-qualification/actions/workflows/qualify.yml)
run on the default branch also publishes its saved cases at
`/reports/<livingproof-version>/` under the site root, for example
`/reports/17.9.33/index.html#run=<id>`. The
[rolling report history](reports/index.html) at `/docs/reports/` remains
available for browsing, and versioned publishing preserves its index.
Qualifying the same version again replaces that version's report.

The [Pages workflow](../.github/workflows/pages.yml) calls the shared
`Living-Proof-Labs/report-action`, with `keep-versions` set to 3. This is the
maximum number of unprotected versions. Protected versions do not count toward
that number. Before every publication,
[`tools/protected_reports.py`](../tools/protected_reports.py) computes the complete
protection list from the reports cited by open verification-report-template
pull requests, the latest tagged template release, stable versioned links in
earlier tagged template releases, and
[`qualification/last-passing.json`](../qualification/last-passing.json).

### Which versions are protected

Every publication recomputes the protection list. It protects:

- qualification reports cited by open pull requests in
  `verification-report-template`, so the evidence for proposed template releases
  remains available during review;
- qualification reports cited by the latest tagged
  `verification-report-template` release, including the release notes, the
  tagged files, and the pull requests included in that release, so the current
  template release keeps its evidence; and
- the version recorded in
  [`qualification/last-passing.json`](../qualification/last-passing.json), the
  most recent baseline in which every combination passed.

This coverage keeps the reports that current and proposed template releases rely
on, together with the last passing baseline. Protecting every version cited by
every historical template release would exceed the site's 950 MB limit, because
a complete qualification report for one version can take about 246 MB even with
compression. Older tagged template releases remain protected only when they
contain explicit links to versioned reports, such as
`/reports/17.9.33/index.html`. Their legacy links to the rolling viewer do not
protect a version. Once a version is no longer protected by any of these
sources, later publications prune it when it falls outside `keep-versions` or
outside the 950 MB size budget. The 950 MB limit does not change: if protected
versions cannot fit, publication fails rather than removing protected evidence
or raising the limit.

The publisher carries earlier versions forward from the previously published
site. If a protected version, such as 17.8.3 on the first publication, is
missing, it first publishes that version from its stored Qualify results
without rerunning verification. If any protected version is still missing, or
its stored results are incomplete, publication fails and the site is not
deployed.

The whole site must stay within 950 MB. Protected versions and the newest
version are retained first; additional unprotected versions are added from
newest to oldest while they fit. Versions pruned for size appear in the log
and the workflow summary. If the protected versions and the newest version
alone do not fit, publication fails. No protected version is removed and the
limit is not raised automatically.

### Links to pruned versions

If you follow a link to a pruned version, such as `/reports/17.9.30/`, the site
still returns HTTP 404. GitHub Pages serves the site-level `404.html` generated
by the reporter, which says that this versioned report is no longer published
and links to the `/reports/` list of currently published versions. This also
applies to links from older template releases. Other missing pages still show the manual's original not-found content.

Large JSON evidence, including trial data, is compressed in versioned reports
and in the rolling viewer. Non-browser consumers must read
`evidence-manifest.json` in the relevant report directory, for example
`/reports/17.9.33/evidence-manifest.json` or
`/docs/reports/evidence-manifest.json`. Each entry gives the original path, the
stored compressed path, encoding, content type, and the sizes and SHA-256
digests of the stored and decoded bytes. A direct request for the original
path of a compressed trial file returns 404. The manifest lists compressed
files only; uncompressed files remain available at their original paths.

GitHub Actions workflow artifacts expire after their retention period. Once
they expire, a version can only be carried forward from the previously
published site. Save any evidence that must outlive these publications
elsewhere.

Pull request previews show a reduced sample of stored cases for each version,
so that open previews do not duplicate the full archive. Release deployments
publish every saved case.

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
