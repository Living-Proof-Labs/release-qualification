<!-- SPDX-License-Identifier: Apache-2.0 -->

# Release qualification: local guidance

This repository follows the Living Proof Labs working guidelines at version tag
[`v10.0.28`](https://github.com/Living-Proof-Labs/collaboration-guidelines/blob/v10.0.28/AGENTS.md). Read that pinned file and the procedures it
links at the same tag before relying on them. Update the tag deliberately, in a
pull request.

The release guidelines for this repository are in
[docs/release-guidelines.md](docs/release-guidelines.md). They live here, not in
the collaboration guidelines.

## Local overrides and additions

- **Dependency updates (override).** The shared
  [dependency updates policy](https://github.com/Living-Proof-Labs/collaboration-guidelines/blob/v10.0.28/docs/dependency-updates.md) automerges
  Renovate updates. This repository does not. We choose versions deliberately.
  Renovate may open proposals with automerge off, or a person proposes by hand.
  A person picks the candidate set, which is then qualified on demand. Reason: a
  green update is not evidence that a version belongs in the qualified set.
- **No required exhaustive gate (addition).** Only the fast smoke check is
  required. Slice and full qualification runs are informational and never block
  unrelated work.
- **Qualified sets (addition).** Tags and release records are immutable. Fix
  forward with a new set. Promotion to the customer template is a separate
  decision by Aaron Roller or his delegate.
- **Owner.** Vera owns this repository.
