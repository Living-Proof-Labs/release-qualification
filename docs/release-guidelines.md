<!-- SPDX-License-Identifier: Apache-2.0 -->

# Release guidelines

How Living Proof Labs decides when to run release qualification, what a
qualified release is, and who decides what happens next. These guidelines live
here, not in the [collaboration guidelines](https://github.com/Living-Proof-Labs/collaboration-guidelines/blob/v10.0.28/AGENTS.md), so the
shared baseline stays small. Where this page says nothing, the shared baseline
applies.

Items marked **TODO** are open questions. They are listed again at the end.

## Why this repository exists

Ordinary merges in each repository now do less verification. Component
repositories own their own smoke tests. This repository does the cross-repository
work: it checks that a coherent set of released versions works together across
supported robot, simulator and scenario combinations, before that set reaches the
customer template or a customer.

It follows the shared rule that
[customer acceptance happens where a pin moves to a published tag](https://github.com/Living-Proof-Labs/collaboration-guidelines/blob/v10.0.28/docs/releases.md#integration-through-released-tags).
Qualification here produces the evidence for that step. It does not replace the
adoption pull request in the template.

## When to run a suite

Run a suite on purpose, not on every change.

| Trigger | Suite |
| --- | --- |
| A change to the customer template's pins, or a customer delivery | Full qualification (required) |
| A release candidate of the verifier, the verify or report actions, or the shared image | Full qualification (required) |
| A major version of any pinned component | Full qualification (required) |
| A change to a simulator engine, a robot model or controller, or to ROS or firmware inputs | Slice, then full qualification if the slice passes |
| A deliberately chosen candidate set (see [Choosing versions](#choosing-versions)) | Slice, or full qualification on request |
| One pinned candidate library overlaid on the stable baseline in a pull request | Slice |
| Weekly schedule against the current qualified set, to catch drift | Full qualification (informational) |
| An ordinary merge in any repository | None |

**TODO:** confirm the weekly cadence once a full run's cost and duration are known.

## Suite tiers

1. **Smoke.** Deterministic checks plus one inexpensive mock
   Verify → Results → Report run. Runs on pull requests and in the merge queue.
   This is the only required check on this repository. Its workflow is tracked
   in [#3](https://github.com/Living-Proof-Labs/release-qualification/issues/3).
2. **Slice.** One real supported robot, simulator and scenario combination. A
   quick read on a candidate. Informational.
3. **Full qualification.** Every combination in the checked-in matrix
   (see [#2](https://github.com/Living-Proof-Labs/release-qualification/issues/2)),
   with exclusions stated rather than the full Cartesian product. Informational:
   a red result never blocks unrelated work.
4. **Hardware.** Real robots. Not in scope yet.
   **TODO:** decide whether and when hardware joins qualification, and how its
   evidence is recorded separately from simulation.

**TODO:** choose the first matrix slice. Candidates are Unitree G1, Unitree Go1
and Booster T1 on MuJoCo or Gazebo, only where supported.

## Entry criteria

A run may start when:

- every input is a published tag, with the commit it resolves to and, for
  images, the multi-architecture index digest recorded. The only exception is
  one explicitly pinned candidate overlay, with its exact artifact and digest
  recorded and kept apart from the stable baseline;
- third-party Actions stay on their reviewed full-commit pins, as described in
  [Shared releases](https://github.com/Living-Proof-Labs/collaboration-guidelines/blob/v10.0.28/docs/releases.md);
- the matrix and this repository are at a known commit;
- the current qualified set is identified, so results can be compared.

## Exit criteria

A candidate set is **qualified** when:

- every combination in scope is **passed**, or has a written waiver
  (see [Failures and waivers](#failures-and-waivers));
- no combination is silently **blocked** or **not run**. Those states are never
  counted as a pass;
- the evidence described below is published.

**TODO:** define the pass bar and repeat count, for example how many repeats per
combination and whether any flaky result is tolerated.

## Evidence and reporting

Each combination ends in exactly one of four states: **passed**, **failed**,
**blocked** or **not run**. Blocked and not-run results state why.

Every result records the exact revision it applies to:

- this repository's commit and the matrix revision;
- each component's release tag and the commit it resolves to;
- the image digest and the Action pins;
- for a candidate overlay, the exact artifact and digest.

Save results and reports for every combination, failures included, as workflow
artifacts while the repository is private. A summary table links each
combination to its report. This follows the shared
[definition of done](https://github.com/Living-Proof-Labs/collaboration-guidelines/blob/v10.0.28/docs/independent-review.md#definition-of-done): link
the evidence, state material limits, and do not report an unrun check as a pass.

## Versioning and tags of qualified sets

A qualified set is recorded as a version manifest in this repository: a file
listing every tag, commit and digest, plus the qualification run that
produced it. Mark a qualified set with a release tag in this repository.

- Tags are immutable. Never retag, delete or overwrite a tag or release record,
  as the shared
  [release rules](https://github.com/Living-Proof-Labs/collaboration-guidelines/blob/v10.0.28/AGENTS.md#release-with-consumers-in-mind) require.
- A failed or superseded qualification is fixed forward with a new set and a new
  tag. The old record stays.
- A "last qualified" pointer is a document that names a tag, not a moving tag.
- Release records and notes follow the shared conventions; do not commit
  generated changelogs.

**TODO:** choose the tag naming scheme for qualified sets.
**TODO:** decide how long a qualification stays valid, for example a time window
or until any pin changes.

## Ownership and sign-off

- **Vera** owns this repository, maintains the matrix, decides when to run a
  suite, and qualifies a candidate set.
- **Aaron Roller, or a delegate he names,** approves promotion to the customer
  template. Promotion is a separate decision from qualification.
- Qualification never changes the customer template automatically. Promotion is
  a pull request in the template that moves its pins to a qualified set and runs
  the customer path (a Deep review in the sense of
  [Match verification depth to risk](https://github.com/Living-Proof-Labs/collaboration-guidelines/blob/v10.0.28/docs/independent-review.md#match-verification-depth-to-risk)).
- Whoever is assigned the board item drives each run and reports the result in
  the issue.

## Choosing versions

Candidate sets are chosen by a person, deliberately, not because a version is
available. See [Renovate override](#renovate-override).

1. A person, or Renovate with automerge off, proposes a candidate set.
2. Vera reviews the proposal and picks the candidate set.
3. The candidate set is qualified on demand.
4. If it qualifies, it is recorded as a new qualified set. The template is not
   touched.

## Failures and waivers

- A red result blocks promotion of that set only. It never blocks unrelated work
  in this or any other repository.
- Triage each failure to the component that caused it and open an issue there.
  Fix forward. Stay on the last qualified set meanwhile.
- A repeated flaky result gets its own issue. Do not rerun until green.
- A waiver is written down in this repository and names the combination, the
  reason, a link to the tracking issue, who approved it and an expiry date.
  Expired waivers count as failures.

## Renovate override

The shared [dependency updates policy](https://github.com/Living-Proof-Labs/collaboration-guidelines/blob/v10.0.28/docs/dependency-updates.md)
has Renovate automerge updates after required checks. This repository
**overrides that rule**, because a green update is not a reason to adopt a
version here. See the local [AGENTS.md](../AGENTS.md).

Tracked in [#4](https://github.com/Living-Proof-Labs/release-qualification/issues/4).

## Open questions

- **TODO:** pass bar and repeats per combination.
- **TODO:** the first matrix slice and its stated exclusions.
- **TODO:** how long a qualification stays valid.
- **TODO:** hardware qualification, and how its evidence is recorded.
- **TODO:** weekly cadence and the tag naming scheme for qualified sets.
