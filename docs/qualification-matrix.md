<!-- SPDX-License-Identifier: Apache-2.0 -->

# Qualification matrix

The matrix lists the robot, simulator and scenario combinations this repository
qualifies together, as one released stack, before that stack reaches the
customer template. It starts small and grows deliberately. Anything not listed
is either named as an exclusion with a reason or not yet considered; the matrix
never implies the full product of every robot, simulator and scenario.

- Matrix: [qualification/matrix.json](../qualification/matrix.json)
- Verifier configs, one per combination: [qualification/configs/](../qualification/configs/mock-mock.json)
- Results: [qualification report history](qualification-history.md), published as the [report history](reports/index.html)
- Workflow: [.github/workflows/qualify.yml](../.github/workflows/qualify.yml)

## Combinations

| Id | Robot | Simulator | Scenario | Why it is in the matrix |
| --- | --- | --- | --- | --- |
| `mock-mock` | mock | mock | none | Inexpensive mock run that proves the Verify, Results and Report path before any real slice. |
| `g1-mujoco-walk-hallway` | unitree-g1 | mujoco | walk-hallway | First real slice. The same trial as the customer template's example config. |
| `go1-mujoco-walk-hallway` | unitree-go1 | mujoco | walk-hallway | Go1 hallway walk from the released image. The same trial as the Go1 repository's verifier config. |
| `t1-mujoco-walk-hallway` | booster-t1 | mujoco | walk-hallway | T1 hallway walk from the released image. The same trial as the T1 repository's verifier config. |

## Observations

Observations run in a separate `observe` job in `.github/workflows/qualify.yml`
with `fail-fast: false`, on baseline runs only (skipped on candidate overlay
pull requests because `observe` checks `needs.plan.outputs.label == 'baseline'`).
They publish their Results, reports and review offers using the exact same
released Actions, saving `qualification-baseline-observation-report-*`,
`qualification-baseline-observation-review-report-*`,
`qualification-baseline-observation-evidence-*`, and (on failure)
`qualification-baseline-observation-failed-*` artifacts. Honest `FAIL` verdicts
are preserved and included in the [report history](qualification-history.md)
for runs on `main` (pull request runs remain workflow artifacts because
`tools/manual/prepare_reports.py` reads default-branch artifacts only). They are
never counted by `tools/qualify.py record` and never enter
`qualification/last-passing.json`.

An observation job runs `tools/qualify.py check-observation` immediately after
`Verify` and **before** `Save results`, `Report`, `Attach review offer`,
`Write evidence`, and `Keep evidence`. Those publication and evidence steps run
only when `check-observation` succeeds, so a schema-valid observation rejected
for bad integrity or mismatched provenance produces no standard Results artifact
and cannot enter public report History. Rejected raw output is kept only under
the non-History `qualification-baseline-observation-failed-*` artifact prefix.

`check-observation` confirms a decodable `run.json`, matching scenario and world
identity (with SHA-256 digests), and complete provenance. For measured runs it
requires passing `livingproof-run-integrity`, a recorded `PASS` or `FAIL` verdict
from at least one other evaluator, and a top-level verdict consistent with the
evaluators. For pre-trial exits it accepts `UNSUPPORTED` only when
`evaluators` is empty (`[]`) and `preconditions` records at least one unmet
required precondition (`met: false`, `required` omitted or `true`).
Trusted measured `FAIL` verdicts and valid pre-trial `UNSUPPORTED` results exit
0 from `Verify`, pass `check-observation`, and publish unchanged while staying
out of `qualification/last-passing.json`. System errors (including runs that
leave no `run_id` or `run_json`, unless cancelled) still run
`check-observation`, which exits 2 and skips all publication and evidence steps
while retaining raw output under the failed artifact prefix; recorded
`INCONCLUSIVE` verdicts, `UNSUPPORTED` runs with evaluators or without an unmet
required precondition, missing/malformed evidence, mismatched provenance, or
integrity failures also fail `check-observation`.

| Id | Robot | Simulator | Scenario | Why it is in observations |
| --- | --- | --- | --- | --- |
| `g1-mujoco-walk-corner-left` | unitree-g1 | mujoco | walk-corner-left | Corner observation on `hallway-corner` 0.3.0 ([livingproof-verifier#148](https://github.com/Living-Proof-Labs/livingproof-verifier/issues/148)). |
| `g1-mujoco-walk-corner-right` | unitree-g1 | mujoco | walk-corner-right | Corner observation on `hallway-corner` 0.3.0 ([livingproof-verifier#148](https://github.com/Living-Proof-Labs/livingproof-verifier/issues/148)). |
| `go1-mujoco-walk-corner-left` | unitree-go1 | mujoco | walk-corner-left | Corner observation on `hallway-corner` 0.3.0 ([livingproof-verifier#148](https://github.com/Living-Proof-Labs/livingproof-verifier/issues/148)). |
| `go1-mujoco-walk-corner-right` | unitree-go1 | mujoco | walk-corner-right | Corner observation on `hallway-corner` 0.3.0 ([livingproof-verifier#148](https://github.com/Living-Proof-Labs/livingproof-verifier/issues/148)). |
| `t1-mujoco-walk-corner-left` | booster-t1 | mujoco | walk-corner-left | Corner observation on `hallway-corner` 0.3.0 ([livingproof-verifier#148](https://github.com/Living-Proof-Labs/livingproof-verifier/issues/148)). |
| `t1-mujoco-walk-corner-right` | booster-t1 | mujoco | walk-corner-right | Corner observation on `hallway-corner` 0.3.0 ([livingproof-verifier#148](https://github.com/Living-Proof-Labs/livingproof-verifier/issues/148)). |
| `g1-mujoco-walk-hallway-turn-return` | unitree-g1 | mujoco | walk-hallway-turn-return | Straight-hallway turnaround-and-return observation on `hallway-open` 0.2.0 with `command` omitted and `duration_s` 54 ([robot-capability-specs#64](https://github.com/Living-Proof-Labs/robot-capability-specs/issues/64)). |
| `go1-mujoco-walk-hallway-turn-return` | unitree-go1 | mujoco | walk-hallway-turn-return | Straight-hallway turnaround-and-return observation on `hallway-open` 0.2.0 with `command` omitted and `duration_s` 54 ([robot-capability-specs#64](https://github.com/Living-Proof-Labs/robot-capability-specs/issues/64)). |
| `t1-mujoco-walk-hallway-turn-return` | booster-t1 | mujoco | walk-hallway-turn-return | Straight-hallway turnaround-and-return observation on `hallway-open` 0.2.0 with `command` omitted and `duration_s` 54 ([robot-capability-specs#64](https://github.com/Living-Proof-Labs/robot-capability-specs/issues/64)). |
| `g1-mujoco-walk-hallway-backward-return` | unitree-g1 | mujoco | walk-hallway-backward-return | Straight-hallway backward-return observation on `hallway-open` 0.2.0 ([robot-capability-specs#65](https://github.com/Living-Proof-Labs/robot-capability-specs/issues/65)). Omits `command` per spec; the robot adapter does not yet declare backward-return support. |
| `go1-mujoco-walk-hallway-backward-return` | unitree-go1 | mujoco | walk-hallway-backward-return | Straight-hallway backward-return observation on `hallway-open` 0.2.0 ([robot-capability-specs#65](https://github.com/Living-Proof-Labs/robot-capability-specs/issues/65)). Omits `command` per spec; the robot adapter does not yet declare backward-return support. |
| `t1-mujoco-walk-hallway-backward-return` | booster-t1 | mujoco | walk-hallway-backward-return | Straight-hallway backward-return observation on `hallway-open` 0.2.0 ([robot-capability-specs#65](https://github.com/Living-Proof-Labs/robot-capability-specs/issues/65)). Omits `command` per spec; the robot adapter does not yet declare backward-return support. |
| `g1-mujoco-walk-corner-turn-return` | unitree-g1 | mujoco | walk-corner-turn-return | Corner-hallway turnaround-and-return observation on `hallway-corner` 0.3.0 ([robot-capability-specs#66](https://github.com/Living-Proof-Labs/robot-capability-specs/issues/66)). Omits `command` per spec; the robot adapter does not yet declare `walk-corner-turn-return` support. |
| `go1-mujoco-walk-corner-turn-return` | unitree-go1 | mujoco | walk-corner-turn-return | Corner-hallway turnaround-and-return observation on `hallway-corner` 0.3.0 ([robot-capability-specs#66](https://github.com/Living-Proof-Labs/robot-capability-specs/issues/66)). Omits `command` per spec; the robot adapter does not yet declare `walk-corner-turn-return` support. |
| `t1-mujoco-walk-corner-turn-return` | booster-t1 | mujoco | walk-corner-turn-return | Corner-hallway turnaround-and-return observation on `hallway-corner` 0.3.0 ([robot-capability-specs#66](https://github.com/Living-Proof-Labs/robot-capability-specs/issues/66)). Omits `command` per spec; the robot adapter does not yet declare `walk-corner-turn-return` support. |
| `g1-mujoco-walk-corner-backward-return` | unitree-g1 | mujoco | walk-corner-backward-return | Corner-hallway backward-return observation on `hallway-corner` 0.3.0 ([robot-capability-specs#67](https://github.com/Living-Proof-Labs/robot-capability-specs/issues/67)). Omits `command` per spec; the robot adapter does not yet declare `walk-corner-backward-return` support. |
| `go1-mujoco-walk-corner-backward-return` | unitree-go1 | mujoco | walk-corner-backward-return | Corner-hallway backward-return observation on `hallway-corner` 0.3.0 ([robot-capability-specs#67](https://github.com/Living-Proof-Labs/robot-capability-specs/issues/67)). Omits `command` per spec; the robot adapter does not yet declare `walk-corner-backward-return` support. |
| `t1-mujoco-walk-corner-backward-return` | booster-t1 | mujoco | walk-corner-backward-return | Corner-hallway backward-return observation on `hallway-corner` 0.3.0 ([robot-capability-specs#67](https://github.com/Living-Proof-Labs/robot-capability-specs/issues/67)). Omits `command` per spec; the robot adapter does not yet declare `walk-corner-backward-return` support. |

## Exclusions

| Robot | Simulator | Scenario | Reason |
| --- | --- | --- | --- |
| unitree-g1 | gazebo | any | livingproof-sim-gazebo is not installed in the pinned shared image (livingproof 17.8.3). |
| unitree-g1 | mujoco | any other | Only walk-hallway is in the passing baseline matrix; walk-corner-left, walk-corner-right, walk-hallway-turn-return, walk-hallway-backward-return, walk-corner-turn-return, and walk-corner-backward-return run in the observations lane. |
| unitree-go1 | mujoco | any other | Only walk-hallway is in the passing baseline matrix; walk-corner-left, walk-corner-right, walk-hallway-turn-return, walk-hallway-backward-return, walk-corner-turn-return, and walk-corner-backward-return run in the observations lane. |
| booster-t1 | mujoco | any other | Only walk-hallway is in the passing baseline matrix; walk-corner-left, walk-corner-right, walk-hallway-turn-return, walk-hallway-backward-return, walk-corner-turn-return, and walk-corner-backward-return run in the observations lane. |
| unitree-go1 | gazebo | any | livingproof-sim-gazebo is not installed in the pinned shared image (livingproof 17.8.3). |
| booster-t1 | gazebo | any | livingproof-sim-gazebo is not installed in the pinned shared image (livingproof 17.8.3). |

A combination listed under Combinations or Observations is run even when a
wildcard exclusion would otherwise match it. The check refuses an exclusion that
names a listed combination or observation exactly.

## The stack under qualification

The stack is the released livingproof 17.8.3 image, which ships the Go1 and
Booster T1 robots alongside G1, explicitly includes
`livingproof-scenario-parameters` 5.4.1 (upgraded from 5.0.0) for offline
round-trip scenario resolution without `--specs-root`, and locks
`livingproof-verifier` 20.14.2, `livingproof-evaluator-scenario` 2.5.3,
`livingproof-results` 4.8.1, `livingproof-reporter` 5.11.1 and
`livingproof-evaluator-mcp` 2.11.1. The `env` block and the `uses:` pins in the
workflow hold it:

- shared image `ghcr.io/living-proof-labs/livingproof:17.8.3`, pinned by its
  multi-architecture index digest. It carries the verifier and every robot,
  simulator and evaluator the configs name, so no combination has package
  overrides. The verifier version a run used is read from its `run.json` and
  recorded;
- the versions the configs name are the ones the image locks: livingproof-unitree-g1
  5.0.18, livingproof-unitree-go1 4.0.27, livingproof-booster-t1 4.0.22,
  livingproof-sim-mujoco 9.3.14, livingproof-evaluator-run 3.1.27 and
  livingproof-evaluator-scenario 2.5.3, and for the mock run livingproof-robot
  4.0.17, livingproof-sim 5.1.19 and livingproof-evaluator 4.4.8. The verifier
  refuses a config whose version differs from the installed package;
- verify-action v1.8.0, livingproof-results-github-actions v4.6.4,
  report-action v1.10.1 and attach-review-offer v2.11.0, each pinned by full
  commit and release tag.

Each combination's config names its robot, simulator, scenario, world and
evaluators by exact version, in the same format as the template's config. The G1
config is the same trial as the template's `.github/livingproof/verify.json` and sets
no `trial.name`, so its run is recorded under the name the verifier derives,
`walk-hallway-playground-unitree-g1-mujoco`. It is no longer byte for byte the
template's file: livingproof 17.8.3 ships newer G1, MuJoCo and evaluator versions
than the template's config names, and the verifier refuses a version mismatch.
The Go1
and T1 configs also set the trial the robot repositories' own verifier configs run:
the `playground` configuration, `duration_s` 27 and a forward
`velocity_command` of 0.5 m/s. The `walk-hallway-turn-return`, `walk-hallway-backward-return`,
`walk-corner-turn-return`, and `walk-corner-backward-return` observation
configs set `duration_s` 54 and omit `command` per their scenario
specifications, and none of the three robot adapters yet drive backward return
or declare `walk-hallway-turn-return`, `walk-hallway-backward-return`,
`walk-corner-turn-return`, or `walk-corner-backward-return` support in their
robot manifest.

## When it runs

- **On demand:** Actions, then **Qualify**, then **Run workflow**.
- **On an intentional batch update:** a pull request that changes the
  workflow or anything under `qualification/`, which is where the stack and the
  matrix live.

It does not run on ordinary changes, in the merge queue or on push to `main`.
It is not part of the Repository verification gate, and a red run never blocks
unrelated work.

## What each combination records

Each combination is its own job, and every job runs to the end
(`fail-fast: false`). The checkout, Verify, Save results and Report steps are the
customer template v2.0.0 steps, with the same Action pins, inputs and order. Only
the config path changes, and Report gets an `artifact-name`, which report-action
asks for when several matrix jobs run in one workflow run. A job:

1. runs the verifier through verify-action against the combination's config;
2. saves the results with livingproof-results-github-actions;
3. assembles the report with report-action, as the
   `qualification-report-<id>-<run>-<attempt>` artifact;
4. writes the provenance to the job summary: robot, simulator and scenario,
   verdict, run id, repository commit, links to the config and to the workflow
   (and so to every Action pin) at that commit, the image digest, the verifier
   and package versions, and the results artifact name;
5. fails unless the verdict is PASS.

The run itself records the image digest, the commit and the workflow run in its
provenance. When the verifier exits with an error, verify-action sets no
outputs, so there is nothing to save as results; the job keeps whatever the
verifier wrote as the `qualification-failed-<id>-<run>-<attempt>` artifact,
and the summary says no run was recorded. A blocked or failed combination is
never reported as a pass.

## Change the matrix

1. Add or remove a baseline combination under `combinations`, or an observation
   under `observations`, in `qualification/matrix.json` and its config in
   `qualification/configs/`. A config's `trial.name`, if it sets one, is the
   entry id; it may leave the name out, as the customer template does, so the
   verifier derives it. Its robot, simulator and scenario references match the
   matrix entry.
2. Update the exclusions so nothing is silently left out.
3. Run `task verify`. The check in `tools/check.py` refuses a matrix that has
   no mock combination, no real combination, no stated exclusions, an unknown
   field, a duplicate id across `combinations` and `observations`, an exact
   exclusion matching a combination or observation, a config that does not match
   its entry, or missing `observe`/`check-observation` wiring when observations
   are listed.
4. Open a pull request. The Qualify workflow runs the changed matrix on it.

## Overlay one candidate library

A pull request can qualify one candidate library on top of the stable baseline
by adding `qualification/candidate.json`:

```json
{
  "format": "release-qualification-candidate/1",
  "package": "livingproof-evaluator-scenario",
  "version": "2.2.6",
  "wheel": {
    "filename": "livingproof_evaluator_scenario-2.2.6-py3-none-any.whl",
    "sha256": "496fc32cf36b23685329605e88188092e9b8457fecb3d7ff2ff252ed5b9eb812"
  },
  "reason": "Why this candidate is being qualified."
}
```

- **Exactly one library.** The file is one object naming one package and one
  exact version. A list, a `packages` field, a range, a `v` prefix, a URL or
  a path is refused.
- **Exact artifact.** `wheel` names the wheel file and the SHA-256 PyPI lists for
  it. Before anything runs, `tools/qualify.py plan` reads the release from PyPI and
  refuses the run if the file is missing or yanked, or if its digest differs.
  `livingproof install` then installs that release, and it checks every downloaded
  wheel against PyPI's SHA-256 itself.
- **Same image, isolated from the baseline.** The candidate is installed with
  verify-action's `verifier-version` input (for `livingproof-verifier`) or its
  `packages` input, replacing the baseline spec for that package or adding it.
  `livingproof install` refuses a plan that would change any other installed
  package, so nothing else moves. The baseline stack in the workflow is not
  edited.
- **Pull requests only.** `tools/qualify.py plan` refuses a candidate on any event
  other than `pull_request`, and `task check` fails in the merge queue and on push
  to `main` while the file exists. Remove it before merging, so `main` is always
  the baseline.
- **Labelled everywhere.** Job names, the report, evidence and failed-run
  artifacts say `candidate` instead of `baseline`, and the job summary names the
  candidate spec and wheel digest. A candidate run never proposes a last
  passing set.

## Record the last passing set

When every combination of a baseline run passes, the **Propose the last passing
set** job runs `tools/qualify.py record` over the per-combination evidence and
uploads the `qualification-last-passing-<run>-<attempt>` artifact. The job summary
shows the same JSON. It records:

- the repository commit and the workflow run id and URL;
- the image reference and its index digest;
- the verifier version the runs report, and any package specs installed on top
  of the image (none for the baseline);
- every Action pin in the workflow, as action, commit and release tag;
- each combination with its run id, verdict, verifier version, config SHA-256,
  simulator version and evaluator versions.

The tool refuses to assemble a set from a candidate run, from a run where any
combination is missing or not PASS, or where a run's commit, workflow run or
image digest differs from the one being recorded.

To record it, a person copies the proposal into
`qualification/last-passing.json` in a pull request. `task check` validates that file
whenever it exists. Nothing is committed automatically, the customer template is
never changed, and a red run records nothing and blocks nothing; the previous
last passing set stays in place.

The recorded set and the recent Qualify results on `main` are published in the
[qualification report history](qualification-history.md). How the released tools
select those runs is qualified separately in
[Qualify public report History](public-history-qualification.md).

## Known gaps upstream

- **The overlay only uses released PyPI wheels.** It passes `verifier-version`
  and `packages` (`NAME=VERSION` specs) to `livingproof install`. verify-action
  v1.8.0 now also has `artifacts` and `checksums` inputs for installing verified
  local wheels, so a wheel built in CI could be qualified without publishing it.
  The overlay doesn't use them yet; that is a follow-up.
- **The run does not record installed wheel digests.** verify-action doesn't
  keep `livingproof install` output, and `run.json` records the verifier version
  but not the digest of each installed wheel. The candidate's digest is checked
  against PyPI before the run, and PyPI's digest is what `livingproof install`
  enforces, but the run itself carries no proof of the installed bytes.
