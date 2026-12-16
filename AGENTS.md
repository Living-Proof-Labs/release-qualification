<!-- SPDX-License-Identifier: Apache-2.0 -->

# Release qualification: working agreement

Read and apply
<!-- renovate: guidelines -->
[collaboration-guidelines v10.0.28](https://github.com/Living-Proof-Labs/collaboration-guidelines/blob/v10.0.28/AGENTS.md)
and its relevant procedures at that same tag before changing this repository.
Resolved adoption commit: `8084b8c67004b020e63d3912f620c45c87e88d69`.

## Local scope, additions, and overrides

- **Workflow-only repository (addition).** This repository hosts
  cross-repository qualification workflows, fixtures, and documentation. It
  does not publish a Python package or package distribution.
- **Private artifact-only reporting (addition).** While this repository is
  private, keep repository manuals, preview archives, and trial
  results/reports as GitHub Actions workflow artifacts. Do not enable GitHub
  Pages or public deployments without explicit owner approval.
- **No required exhaustive gate (addition).** Only deterministic checks, manual
  build/verification, and the inexpensive mock smoke check belong in
  `Repository verification gate`. Exhaustive qualification matrices stay
  informational and outside the required gate.
- **Dependency updates (override).** The shared
  [dependency updates policy](https://github.com/Living-Proof-Labs/collaboration-guidelines/blob/v10.0.28/docs/dependency-updates.md)
  automerges Renovate updates. This repository does not: versions are chosen
  deliberately. Renovate may open proposals with automerge off, or a
  contributor proposes by hand, and a person selects the candidate set for
  qualification.
- **Qualified sets (addition).** Tags and release records are immutable; fix
  forward with a new set. Promotion to the customer template remains a separate
  decision by Aaron Roller or his delegate.
- **No upstream copies or template edits (addition).** Use released upstream
  Actions pinned by full commit SHA and release tag; do not copy upstream Action
  code into this repository or alter the customer template repository from here.
- **Ownership and license (addition).** Vera owns this repository. Original
  repository content is licensed under Apache-2.0 (`LICENSE`). Use draft pull
  requests and independent review before merging substantive changes.
