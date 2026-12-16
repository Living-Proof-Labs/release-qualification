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
gh api repos/Living-Proof-Labs/living-proof-labs.github.io/contents/brand/docs/brand.css?ref=v2.4.2 \
  --jq .content | base64 -d > artifacts/manual/brand.css
task manual:build
task manual:verify
```

The `Tasks` reference page is generated from `Taskfile.yml` at manual build
time; edit `Taskfile.yml` or the source Markdown files rather than editing
generated HTML.

While this repository is private, keep manuals and trial reports as GitHub
Actions workflow artifacts and do not enable GitHub Pages without owner
approval.

Use [issues](https://github.com/Living-Proof-Labs/release-qualification/issues)
for questions and bug reports. Do not place sensitive security reports or
credentials in public issues.

Original repository content is licensed under Apache-2.0.
