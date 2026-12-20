<!-- SPDX-License-Identifier: Apache-2.0 -->

# Release qualification

End-to-end release qualification for Living Proof Labs across supported robot,
simulator, and scenario combinations.

Start with the [repository manual entry page](docs/index.md), the
[contribution guide](docs/contribute.md) and the
[release guidelines](docs/release-guidelines.md). The manual and the
[qualification report history](docs/qualification-history.md) are published at
[docs.livingprooflabs.com/release-qualification](https://docs.livingprooflabs.com/release-qualification/).

## Scope

- Workflow-only repository: no Python package, wheel, or PyPI publication.
- Consumes released Living Proof Labs Actions and container images pinned by
  commit SHA and multi-architecture index digest; keeps no custom copies of
  upstream Actions and makes no customer template edits.
- Keeps the required merge-queue gate limited to fast deterministic checks,
  manual verification, and one inexpensive mock `Verify → Results → Report`
  smoke run.

## Short local path

Use either the repository [development container](.devcontainer/devcontainer.json)
(based on `ghcr.io/living-proof-labs/livingproof:17.0.20-development`) or a Linux
host with Python 3.12, `uv`, and Task `3.54.0` installed.

Run the deterministic checks and unit tests:

```sh
task setup
task verify
```

`task verify` runs `task check` ([`tools/check.py`](tools/check.py)) and
`task test` ([`tools/run_tests.py`](tools/run_tests.py)), emitting JUnit XML to
`artifacts/tests.xml`.

Build and verify the repository manual locally using
[`brand/docs/brand.css`](https://github.com/Living-Proof-Labs/living-proof-labs.github.io/blob/v2.4.3/brand/docs/brand.css)
from `living-proof-labs.github.io` `v2.4.3`:

```sh
task manual:setup
mkdir -p artifacts/manual
gh api repos/Living-Proof-Labs/living-proof-labs.github.io/contents/brand/docs/brand.css?ref=v2.4.3 \
  --jq .content | base64 -d > artifacts/manual/brand.css
task manual:build
task manual:verify
```

## Short continuous integration path

[`.github/workflows/verify.yml`](.github/workflows/verify.yml) runs on pull
requests, `merge_group` and `workflow_dispatch`, and on every push to `main`
through [`.github/workflows/release.yml`](.github/workflows/release.yml). Its jobs
skip when a pull request closes; that run only lets the preview drop:

1. **`check`:** Runs `task setup`, `task check`, and `task test`, publishes
   individual JUnit cases to the Actions job summary and GitHub Checks via
   `dorny/test-reporter`, and uploads `artifacts/tests.xml` as a 14-day artifact.
2. **`smoke`:** Runs one mock `Verify → Results → Report` pipeline against
   [`fixtures/smoke-mock-config.json`](fixtures/smoke-mock-config.json) inside
   `ghcr.io/living-proof-labs/livingproof:17.0.20@sha256:57776df63d5dcadf39345d3fe7e6f6cb55b52fb5f2fd8761f7c24daeb90ff6b5`
   using `Living-Proof-Labs/verify-action`,
   `Living-Proof-Labs/livingproof-results-github-actions`, and
   `Living-Proof-Labs/report-action`. Confirms verdict `PASS`, provenance,
   staged Results artifact, byte-identical `run.json` preservation, and assembled
   HTML report (`index.html`, `index.json`, `runs/<id>/run.json`), keeping both
   Results and Report as workflow artifacts.
3. **`manual`:** Calls [`.github/workflows/manual.yml`](.github/workflows/manual.yml),
   which invokes `Living-Proof-Labs/living-proof-labs.github.io/.github/actions/build-manual`
   in `preview` mode (including the live report history), publishes manual check
   counts to the Actions summary and GitHub Checks, and retains the manual and
   `pr-preview-site` as 14-day workflow artifacts.
4. **`release-candidate`:** Computes candidate version metadata on pull
   requests targeting `main`.
5. **`verification-gate` (`Repository verification gate`):** Enforces complete
   success across all pre-merge jobs (allowing `release-candidate` to skip only
   on `push`, `workflow_dispatch`, and `merge_group`).

## Qualification matrix

[`.github/workflows/qualify.yml`](.github/workflows/qualify.yml) runs the
checked-in [qualification matrix](docs/qualification-matrix.md) on demand
(`workflow_dispatch`) and on pull requests that change the workflow or
`qualification/`. It runs Verify → Results → Report once per combination,
keeps each report as a workflow artifact, and records provenance in the job
summary. A pull request can overlay one candidate library, and a green baseline
run proposes the last passing set. It is informational and stays outside the
required gate.

## Published manual and pull request previews

- [`.github/workflows/release.yml`](.github/workflows/release.yml) runs on every
  push to `main`: it calls Verify, cuts a semantic release when the commits call
  for one, then publishes the latest release's manual.
- [`.github/workflows/manual-previews.yml`](.github/workflows/manual-previews.yml)
  republishes after each pull request Verify run (adding or dropping that pull
  request's preview under `pr/<number>/`) and after each Qualify run on `main`
  (refreshing the report history without a new release).
- Both call [`.github/workflows/pages.yml`](.github/workflows/pages.yml), the one
  deployer. It rebuilds the manual from the latest release tag with the
  `living-proof-labs.github.io` `build-manual` action in release mode, adds the
  open pull request previews with `publish-pr-previews`, and deploys inside the
  `repository-manual-pages` lock to the `github-pages` environment, which is
  limited to `main`. It never builds the main site from a branch.

## Repository layout

| Path | Purpose |
| --- | --- |
| [`AGENTS.md`](AGENTS.md) | Working agreement pinned to `collaboration-guidelines` `v10.0.28` |
| [`docs/release-guidelines.md`](docs/release-guidelines.md) | When to qualify, what a qualified set is, and who decides |
| [`Taskfile.yml`](Taskfile.yml) | Standard contributor and continuous integration Task entrypoints |
| [`.devcontainer/devcontainer.json`](.devcontainer/devcontainer.json) | Development container pinned to the multi-architecture `livingproof` development image |
| [`.github/workflows/verify.yml`](.github/workflows/verify.yml) | Required deterministic checks, mock smoke test, manual check, and verification gate |
| [`.github/workflows/manual.yml`](.github/workflows/manual.yml) | Reusable repository manual preview build and verification workflow |
| [`.github/workflows/qualify.yml`](.github/workflows/qualify.yml) | On-demand qualification matrix workflow (informational) |
| [`.github/workflows/qualify-public-history.yml`](.github/workflows/qualify-public-history.yml) | Qualifies report History run selection for the customer template (informational) |
| [`.github/workflows/release.yml`](.github/workflows/release.yml) | Verify, semantic release and manual publication on `main` |
| [`.github/workflows/manual-previews.yml`](.github/workflows/manual-previews.yml) | Republishes the manual for pull request previews and after Qualify on `main` |
| [`.github/workflows/pages.yml`](.github/workflows/pages.yml) | The single GitHub Pages deployer: latest release manual plus open previews |
| [`qualification/matrix.json`](qualification/matrix.json) | Explicit robot × simulator × scenario combinations and stated exclusions |
| [`qualification/configs/`](qualification/configs/mock-mock.json) | Mock verifier config (robot scenario configs are resolved from installed packages via `packaged:<robot>/<scenario>`) |
| [`fixtures/smoke-mock-config.json`](fixtures/smoke-mock-config.json) | Mock verifier configuration for the `Verify → Results → Report` smoke check |
| [`tools/qualify.py`](tools/qualify.py) | Plans Qualify runs, overlays one candidate library, writes evidence and assembles the last passing set |
| [`tools/check.py`](tools/check.py) | Fast deterministic repository, pin, Pages deployment, and workflow checks |
| [`tools/run_tests.py`](tools/run_tests.py) | Python standard-library `unittest` runner with JUnit XML output |
| [`tests/test_repository_scaffold.py`](tests/test_repository_scaffold.py) | Automated tests for repository checks, pins, and verification-gate contracts |
| [`tests/test_qualification_matrix.py`](tests/test_qualification_matrix.py) | Automated tests for the qualification matrix check |
| [`tests/test_qualify.py`](tests/test_qualify.py) | Automated tests for the candidate overlay, evidence and last passing set |
| [`tools/manual/prepare_reports.py`](tools/manual/prepare_reports.py) | Loads Qualify results and assembles the published report history |
| [`tests/test_prepare_reports.py`](tests/test_prepare_reports.py) | Automated tests for the report history preparation |
| [`tools/public_history.py`](tools/public_history.py), [`tools/workflow_history.py`](tools/workflow_history.py) | Synthetic fixtures and the History selection qualification, documented in [Qualify public report History](docs/public-history-qualification.md) |
| [`tests/test_public_history.py`](tests/test_public_history.py) | Automated tests for the History qualification helpers |
| [`tests/test_manual_build.py`](tests/test_manual_build.py) | Automated tests for the manual's static passthrough |
| [`tools/manual/build.py`](tools/manual/build.py) | Zensical manual builder, hash-locked requirements, and manual verification tests |

Original content in this repository is licensed under the
[Apache License 2.0](LICENSE).
