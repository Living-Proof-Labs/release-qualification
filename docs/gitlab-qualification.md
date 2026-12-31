<!-- SPDX-License-Identifier: Apache-2.0 -->

# GitLab path qualification

This page describes the separate qualification path for runs produced on
GitLab CI from released packages and container images. It is kept separate from
the GitHub [qualification matrix](qualification-matrix.md) (including its
directory layout, so edits to the GitLab target never trigger the GitHub
matrix workflow) and stays outside the required `Repository verification gate`.

- Target: [gitlab/template.json](../gitlab/template.json)
- Tool: [tools/qualify_gitlab.py](../tools/qualify_gitlab.py)
- Workflow: [.github/workflows/qualify-gitlab.yml](../.github/workflows/qualify-gitlab.yml)

## What it qualifies

The check reads `index.json`, the selected `runs/<id>/run.json`, and every
declared artifact of that selected run directly from the GitLab template
project's live GitLab Pages site
(`https://verification-report-template-6e3429.gitlab.io`). No run is copied from
GitHub to GitLab or from GitLab to GitHub.

It checks:

1. `index.json` identifies the expected GitLab CI source (`gitlab-ci-artifacts`,
   `living-proof-labs/templates/verification-report-template`, `main`), lists at
   least one run with a matching `count`, valid `more_available`/`limit` metadata,
   safe run IDs, and safe manifest paths.
2. `run.json` matches the selected run ID, `verdict: "PASS"`, and `started_at`
   timestamp from `index.json`.
3. `provenance.verifier_version` and `provenance.commit` (40-character
   lowercase hex) are valid.
4. `provenance.ci_run_url` is a GitLab CI pipeline or job URL on the expected
   host and project path.
5. `provenance.image` includes a valid `version`, a digest-pinned `ref`
   (`IMAGE@sha256:<64 hex>`), and a matching `digest`.
6. `provenance.packages` is non-empty with unique distribution names, valid
   versions, sources (`image` or `installed`), and a `livingproof-verifier`
   version matching `provenance.verifier_version` when listed.
7. `evaluators` is non-empty with unique IDs, valid versions, at least one
   non-advisory/non-instructional `PASS` evaluator, and `null` verdicts for
   `advisory` or `instructional` entries.
8. With `--verify-artifacts`, every declared artifact (excluding `run.json`)
   downloads from the same origin within per-artifact (128 MiB) and aggregate
   (256 MiB) caps and matches its recorded `size_bytes` and SHA-256 digest.
   Compressed evidence (`evidence-manifest.json`) is not decoded yet; if
   evidence compression is enabled on a target site, add decoding support here.

When all checks pass, it writes a `release-qualification-gitlab-record/1` JSON
record linking the GitLab pipeline or job URL and the direct GitLab Pages report
URL (`https://verification-report-template-6e3429.gitlab.io/#run=<id>`).

## Running it

- **Hosted:** run the **Qualify GitLab path** workflow on demand (optionally
  supplying a specific `run-id`). It also runs on pull requests that touch the
  GitLab qualification files or `tools/qualify.py`. It needs only
  `contents: read` and never touches `qualification/last-passing.json` or GitHub
  Pages.
- **Locally:**

```bash
python3 tools/qualify_gitlab.py qualify \
  --config gitlab/template.json \
  --verify-artifacts \
  --out artifacts/gitlab-qualification-record.json
```

- **Unit tests:** `task test` exercises target, index, provenance, digest,
  artifact, redirect, and command-line checks offline with mocked responses.

## Current upstream gap

As of 2026-12-31, live runs produced by
`living-proof-labs/templates/verification-report-template` record
`provenance.image.version` (`17.9.33`) but omit `provenance.image.ref` and
`provenance.image.digest` because `living-proof-labs/verify-component` did not
export `LIVINGPROOF_IMAGE_REF`. Qualification rejects those runs until the
template adopts the fixed `verify-component` release
([verify-component!9](https://gitlab.com/living-proof-labs/verify-component/-/merge_requests/9)).
