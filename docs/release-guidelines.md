<!-- SPDX-License-Identifier: Apache-2.0 -->

# Release guidelines

How Living Proof Labs decides when to run release qualification, what a
qualified release is, and who decides what happens next. These guidelines live
here, not in the [collaboration guidelines](https://github.com/Living-Proof-Labs/collaboration-guidelines/blob/v10.0.28/AGENTS.md), so the shared
baseline stays small. Where this page says nothing, the shared baseline
applies.

This page is the policy. The [qualification matrix](qualification-matrix.md)
describes how the workflow carries it out, and the
[qualification report history](qualification-history.md) shows the results.
Items marked **TODO** are open questions, listed again at the end.

## Why this repository exists

Ordinary merges in each repository do less verification. Component repositories
own their own smoke tests. This repository does the cross-repository work: it
checks that a coherent set of released versions works together across supported
robot, simulator and scenario combinations, before that set reaches the
customer template or a customer.

It follows the shared rule that
[customer acceptance happens where a pin moves to a published tag](https://github.com/Living-Proof-Labs/collaboration-guidelines/blob/v10.0.28/docs/releases.md#integration-through-released-tags).
Qualification here produces the evidence for that step. It does not replace the
adoption pull request in the template.

## When to run a suite

Run a suite on purpose, not on every change. The
[Qualify workflow](../.github/workflows/qualify.yml) runs on demand and on pull
requests that change the workflow or anything under `qualification/`. It never
runs on ordinary changes, in the merge queue or on push to `main`.

| Trigger | Suite |
| --- | --- |
| A change to the customer template's pins, or a customer delivery | Qualify the stack (required before promotion) |
| A release candidate of the verifier, the verify or report actions, or the shared image | Qualify the stack (required before promotion) |
| A major version of any pinned component | Qualify the stack (required before promotion) |
| A change to a simulator engine, a robot model or controller, or to ROS or firmware inputs | Qualify the stack, and add or adjust the matrix combination it affects |
| A deliberately chosen candidate set (see [Choosing versions](#choosing-versions)) | Qualify, as a pull request that changes the stack |
| One candidate library overlaid on the stable baseline | Qualify, as a pull request with `qualification/candidate.json` |
| An ordinary merge in any repository | None |

**TODO:** a scheduled run against the current qualified set, to catch drift.
There is none today. Decide the cadence once a run's cost and duration are
known.

## Suite tiers

1. **Smoke.** Deterministic checks plus one inexpensive mock
   Verify → Results → Report run (the `Repository verification gate`). Runs on
   pull requests and in the merge queue. This is the only required check on
   this repository.
2. **Qualify.** Every combination in the checked-in
   [qualification matrix](qualification-matrix.md), with exclusions stated
   rather than the full Cartesian product. Informational: a red result never
   blocks unrelated work. The matrix starts small (a mock combination and one
   real Unitree G1 on MuJoCo walk-hallway combination) and grows deliberately,
   one combination at a time.
3. **Hardware.** Real robots. Not in scope yet.
   **TODO:** decide whether and when hardware joins qualification, and how its
   evidence is recorded separately from simulation.

## Entry criteria

A run may start when:

- every input is a published tag, with the commit it resolves to and, for
  images, the multi-architecture index digest recorded. `task check` refuses an
  Action not pinned by full commit and release tag, and an image not pinned by
  digest. The only exception is one explicitly pinned candidate overlay, with its
  exact artifact and digest recorded and kept apart from the stable baseline
  (pull requests only; never on `main`);
- the matrix and this repository are at a known commit;
- the current qualified set is identified, so results can be compared.

## Exit criteria

A candidate set is **qualified** when a baseline run of the whole matrix has
every combination **passed**, or covered by a written waiver (see
[Failures and waivers](#failures-and-waivers)), and its evidence is recorded.

- A combination that failed, could not run, or did not run is stated as such
  and is never counted as a pass.
- A candidate overlay run never qualifies a set.

**TODO:** define the pass bar and repeat count. Today each combination runs
once and must pass. Decide how many repeats are needed and whether any flaky
result is tolerated.

## Evidence and reporting

Every result records the exact revision it applies to:

- this repository's commit and the matrix revision;
- the image digest, the verifier version the run reports, and the Action pins;
- each combination's run id, verdict and config hash;
- for a candidate overlay, the exact artifact and digest.

Each combination keeps its report as a workflow artifact, failures included. The
published [qualification report history](qualification-history.md) shows the
runs that are still stored, because artifacts expire. This follows the shared
[definition of done](https://github.com/Living-Proof-Labs/collaboration-guidelines/blob/v10.0.28/docs/independent-review.md#definition-of-done): link
the evidence, state material limits, and do not report an unrun check as a pass.

## Versioning and records of qualified sets

A qualified set is recorded in [`qualification/last-passing.json`](../qualification/last-passing.json):
the repository commit, the Qualify run, the image digest, the verifier version
the run reports, every Action pin, and each combination's result. The Qualify
workflow proposes it when a baseline run passes. A person commits it in a pull
request, and `task check` validates it. Nothing is committed automatically.

- Tags and release records are immutable. Never retag, delete or overwrite a
  tag or release record, as the shared
  [release rules](https://github.com/Living-Proof-Labs/collaboration-guidelines/blob/v10.0.28/AGENTS.md#release-with-consumers-in-mind) require.
- A failed or superseded qualification is fixed forward with a new set. The
  old record stays in git history.
- The "last passing" record is a document in the repository, not a moving tag.
- Repository releases are cut by semantic release on `main` and version this
  repository and its manual. Release records and notes follow the shared
  conventions; do not commit generated changelogs.

**TODO:** decide whether a qualified set also gets its own tag, and the naming
scheme if so.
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
- Changes to the matrix, the workflows and these guidelines are substantive:
  they go through a pull request with independent review before merging.
- Whoever is assigned the board item drives each run and reports the result in
  the issue.

## Choosing versions

Candidate sets are chosen by a person, deliberately, not because a version is
available. See [Renovate override](#renovate-override).

1. A person, or Renovate with automerge off, proposes a candidate set.
2. Vera reviews the proposal and picks the candidate set.
3. The candidate set is qualified on demand.
4. If it qualifies, it is recorded as a new last passing set. The template is
   not touched.

## Failures and waivers

- A red result blocks promotion of that set only. It never blocks unrelated work
  in this or any other repository.
- Triage each failure to the component that caused it and open an issue there.
  Fix forward. Stay on the last qualified set meanwhile.
- A repeated flaky result gets its own issue. Do not rerun until green.
- A waiver is written down in this repository and names the combination, the
  reason, a link to the tracking issue, who approved it and an expiry date.
  Expired waivers count as failures. There are no waivers today.

## Renovate override

The shared [dependency updates policy](https://github.com/Living-Proof-Labs/collaboration-guidelines/blob/v10.0.28/docs/dependency-updates.md)
has Renovate automerge updates after required checks. This repository
**overrides that rule**, because a green update is not a reason to adopt a
version here. See the local [AGENTS.md](../AGENTS.md).

Tracked in [#4](https://github.com/Living-Proof-Labs/release-qualification/issues/4).

## Open questions

- **TODO:** pass bar and repeats per combination.
- **TODO:** how long a qualification stays valid.
- **TODO:** hardware qualification, and how its evidence is recorded.
- **TODO:** a scheduled drift run, and whether a qualified set gets its own tag.
