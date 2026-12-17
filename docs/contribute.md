<!-- SPDX-License-Identifier: Apache-2.0 -->

# Contribute

Read the [repository overview](../README.md) and the pinned
[collaboration guidelines](https://github.com/Living-Proof-Labs/collaboration-guidelines/blob/v10.0.28/AGENTS.md)
(`v10.0.28`) before making changes. Keep substantive work in a draft pull
request and request an independent review before merging.

## Local checks

```sh
task setup
task verify
task manual:setup
mkdir -p artifacts/manual
gh api repos/Living-Proof-Labs/living-proof-labs.github.io/contents/brand/docs/brand.css?ref=v2.4.3 \
  --jq .content | base64 -d > artifacts/manual/brand.css
task manual:build
task manual:verify
```

`task manual:build` first prepares the
[qualification report history](qualification-history.md) under `docs/reports/`.
With `GH_TOKEN` set it loads the live Qualify results; without one it writes a
placeholder, so the build still works offline.

`task public-history:qualify` runs the report History selection check against the
released Results tools; see [Qualify public report History](public-history-qualification.md).

The `Tasks` reference page is generated from `Taskfile.yml` at manual build
time; edit `Taskfile.yml` or the source Markdown files rather than editing
generated HTML.

Each pull request's manual preview is published under
`https://docs.livingprooflabs.com/release-qualification/pr/<number>/` and removed
when the pull request closes. The main site is only ever the latest release's
manual; never deploy a branch or pull request over it.

Use [issues](https://github.com/Living-Proof-Labs/release-qualification/issues)
for questions and bug reports. Do not place sensitive security reports or
credentials in public issues.

Original repository content is licensed under Apache-2.0.
