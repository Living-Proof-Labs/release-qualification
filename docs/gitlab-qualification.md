<!-- SPDX-License-Identifier: Apache-2.0 -->

# GitLab path qualification

This page describes the separate qualification path for runs produced on
GitLab CI from released packages and container images. It is kept separate from
the GitHub [qualification matrix](qualification-matrix.md) and stays outside the
required `Repository verification gate`.

- Target: [qualification/gitlab-template.json](../qualification/gitlab-template.json)
- Tool: [tools/qualify_gitlab.py](../tools/qualify_gitlab.py)
- Workflow: [.github/workflows/qualify-gitlab.yml](../.github/workflows/qualify-gitlab.yml)

## What it qualifies

The check reads `index.json`, the selected `runs/<id>/run.json`, and every
declared run artifact directly from the GitLab template project's live GitLab
Pages site (`https://verification-report-template-6e3429.gitlab.io`). No run is
copied from GitHub to GitLab or from GitLab to GitHub.

It enforces the same contract as GitHub qualification:

1. `index.json` identifies the expected GitLab CI source (`gitlab-ci-artifacts`,
   `living-proof-labs/templates/verification-report-template`, `main`) and lists
   at least one run with a matching `count` and safe manifest path.
2. `run.json` matches the selected run ID and records `verdict: "PASS"`.
3. `provenance.verifier_version` and `provenance.commit` (40-character
   lowercase hex) are valid.
4. `provenance.ci_run_url` is a GitLab CI pipeline or job URL on the expected
   host and project path.
5. `provenance.image` includes a digest-pinned `ref` (`IMAGE@sha256:<64 hex>`)
   and a matching `digest` (plus a valid `version` when present).
6. `provenance.packages` is non-empty and records valid distribution names,
   versions, and sources (`image` or `installed`).
7. `evaluators` is non-empty with unique IDs, valid versions, and `PASS` verdicts
   (or `null` when `participation` is `advisory`).
8. With `--verify-artifacts`, every declared artifact downloads from the same
   origin and matches its recorded `size_bytes` and SHA-256 digest.

When all checks pass, it writes a `release-qualification-gitlab-record/1` JSON
record linking the GitLab pipeline or job URL and the direct GitLab Pages report
URL (`https://verification-report-template-6e3429.gitlab.io/#run=<id>`).

## Running it

- **Hosted:** run the **Qualify GitLab path** workflow on demand (optionally
  supplying a specific `run-id`). It also runs on pull requests that touch the
  GitLab qualification files. It needs only `contents: read` and never touches
  `qualification/last-passing.json` or GitHub Pages.
- **Locally:**

```bash
python3 tools/qualify_gitlab.py qualify \
  --config qualification/gitlab-template.json \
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
