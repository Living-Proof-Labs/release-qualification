<!-- SPDX-License-Identifier: Apache-2.0 -->

# Release qualification: working agreement

Read and apply
<!-- renovate: guidelines -->
[collaboration-guidelines v10.0.28](https://github.com/Living-Proof-Labs/collaboration-guidelines/blob/v10.0.28/AGENTS.md)
and its relevant procedures at that same tag before changing this repository.
Resolved adoption commit: `8084b8c67004b020e63d3912f620c45c87e88d69`.

## Local scope and additions

- **Workflow-only repository.** This repository hosts cross-repository
  qualification workflows, fixtures, and documentation. It does not publish a
  Python package or package distribution.
- **Private artifact-only reporting.** While this repository is private, keep
  repository manuals, preview archives, and trial results/reports as GitHub
  Actions workflow artifacts. Do not enable GitHub Pages or public deployments
  without explicit owner approval.
- **Required verification gate scope.** Only deterministic checks, manual
  build/verification, and the inexpensive mock smoke check belong in
  `Repository verification gate`. Exhaustive qualification matrices stay
  informational and outside the required gate.
- **No upstream copies or template edits.** Use released upstream Actions
  pinned by full commit SHA and release tag; do not copy upstream Action code
  into this repository or alter the customer template repository from here.
- **Original content license.** Original repository files and prose are
  licensed under Apache-2.0 (`LICENSE`). Use draft pull requests and independent
  review before merging substantive changes.
