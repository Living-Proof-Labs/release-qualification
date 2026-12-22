<!-- SPDX-License-Identifier: Apache-2.0 -->

# Qualify public report History

This page describes a qualification of how the released Results tools choose
which runs appear in a published report History. It qualifies the customer
template's `verify-and-report.yml` selection; it does not run the real
template workflow, change the template, or publish anything.

The published history of this repository's own Qualify runs, at
[Qualification report history](qualification-history.md), is built by
[`tools/manual/prepare_reports.py`](../tools/manual/prepare_reports.py) with
the same loader and the same rules, so this check also guards what that page
shows.

## Workflow History selection

Report History loads recent saved Results from the default branch of the
verification workflow. A push or dispatch that saves Results is eligible
whether or not it publishes Pages: the publish input controls deployment, not
membership. Pull request runs stay out by default.

[`tools/workflow_history.py`](../tools/workflow_history.py) exercises the
released Results GitHub Actions loader (`livingproof-results-github-actions`
`4.8.2`, with `livingproof-results` `4.10.5` and `livingproof-reporter`
`5.15.0`) with the workflow filename and Results prefix that Report Action
infers for the template, `verify-and-report.yml` and
`livingproof-results-`. All fixtures use the standard artifact names. Two main
mock runs (A and D) model publish opt-in, C models a main save without
publication, and B models a pull request targeting main. History contains
exactly A, C and D, and their original evidence and manifests match byte for
byte. An explicit limit of 20 shows several history entries; a control with the
default limit of one shows only one. A separate control shows that the pull
request becomes eligible only with PR opt-in.

The GitHub metadata and archives are synthetic, so the check needs no network
or token. To inject them it imports
`livingproof_results_github_actions.adapter.load_workflow_artifact`, an
internal function that is not a public interface. The script is pinned to
`4.8.2` and fails loudly before it runs if the installed version or the
function's signature differs. Change the pin and review the hook together.

## Exact-ID selection

A separate Results primitive: when a caller loads an explicit list of artifact
IDs, it receives only the selected snapshots and rejects a mismatched manifest
hash. The workflow saves the four fixtures as real Actions artifacts, then one
command, `python tools/public_history.py qualify-exact`, does the rest: it
assembles only the two approved runs by artifact ID, run UUID and manifest
SHA-256, runs a negative control with a wrong hash that must be rejected without
writing output, and asserts that the bundle's index, evidence and archive
listing hold the approved runs and none of the unapproved run or its evidence.
The workflow holds no test logic of its own. This does not define History
membership and does not require a publication-only artifact prefix.

## Running it

- **Hosted:** the `Qualify public History selection` workflow runs on pull
  requests that change these files, in the merge queue, and on demand. It is
  informational and outside the required gate. It uses no Pages permission and
  deploys nothing; the retained artifact is the synthetic bundle only.
- **Locally:** `task public-history:qualify` runs the selection check with the
  pinned released packages and no network. The exact-ID check needs real
  Actions artifacts, so only the hosted workflow runs it.
- **Unit tests:** `task test` covers the input validation, identity checks,
  failure paths and the loud drift failure of the internal hook, with the
  external calls mocked, in an environment without the released packages.
