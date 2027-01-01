<!-- SPDX-License-Identifier: Apache-2.0 -->

# Qualification matrix

The matrix lists the robot, simulator and scenario combinations this repository
qualifies together, as one released stack, before that stack reaches the
customer template. It starts small and grows deliberately. Anything not listed
is either named as an exclusion with a reason or not yet considered; the matrix
never implies the full product of every robot, simulator and scenario.

- Matrix: [qualification/matrix.json](../qualification/matrix.json)
- Verifier configs: [qualification/configs/g1-mujoco-private-catalog.json](../qualification/configs/g1-mujoco-private-catalog.json) for the private catalog; [qualification/configs/mock-mock.json](../qualification/configs/mock-mock.json) for mock; robot scenario slices use `packaged:<robot>/<scenario>` resolved from the installed robot packages inside the pinned runtime image
- Results: [qualification report history](qualification-history.md), published as the [report history](reports/index.html)
- Workflow: [.github/workflows/qualify.yml](../.github/workflows/qualify.yml)

The current stack installs livingproof-worlds 2.7.0 and livingproof-scenario-parameters 5.8.0 (robot-capability-specs v5.8.0) on top of the pinned 17.9.39 images. Gazebo lanes also overlay livingproof-sim-gazebo 2.11.0. Baseline runs install these packages from SHA-256-pinned GitHub release wheels, so they do not wait for the PyPI index; candidate runs continue to use PyPI.

## Combinations

| Id | Robot | Simulator | Scenario | Why it is in the matrix |
| --- | --- | --- | --- | --- |
| `mock-mock` | mock | mock | none | Inexpensive mock run that proves the Verify, Results and Report path before any real slice. |
| `g1-mujoco-walk-hallway` | unitree-g1 | mujoco | walk-hallway | First real slice. The same trial as the customer template's example config. |
| `go1-mujoco-walk-hallway` | unitree-go1 | mujoco | walk-hallway | Go1 hallway walk from the released image. The same trial as the Go1 repository's verifier config. |
| `t1-mujoco-walk-hallway` | booster-t1 | mujoco | walk-hallway | T1 hallway walk from the released image. The same trial as the T1 repository's verifier config. |
| `g1-mujoco-private-catalog` | unitree-g1 | mujoco | private-walk-hallway | Private scenario and world files under `qualification/catalog/private-hallway/`, passed to the verifier by absolute path. Evidence requires the recorded copies and hashes to match those files and the scenario evaluator to pass ([livingproof-verifier#176](https://github.com/Living-Proof-Labs/livingproof-verifier/issues/176)). |

## Observations

Observations run in separate `observe` (MuJoCo on `RUNTIME`) and
`observe-gazebo` (Gazebo on `GAZEBO_RUNTIME` with `GAZEBO_SIM_PACKAGE`) jobs in
`.github/workflows/qualify.yml` with `fail-fast: false`, on baseline runs only
(skipped on candidate overlay pull requests because both jobs check
`needs.plan.outputs.label == 'baseline'`). They publish their Results, reports
and review offers using the exact same released Actions, saving
`qualification-baseline-observation-report-*`,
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
| `g1-gazebo-walk-hallway` | unitree-g1 | gazebo | walk-hallway | Gazebo hallway walk observation on `hallway-open` 0.2.0 ([livingproof-sim-gazebo#193](https://github.com/Living-Proof-Labs/livingproof-sim-gazebo/issues/193)). |
| `go1-gazebo-walk-hallway` | unitree-go1 | gazebo | walk-hallway | Gazebo hallway walk observation on `hallway-open` 0.2.0 ([livingproof-sim-gazebo#193](https://github.com/Living-Proof-Labs/livingproof-sim-gazebo/issues/193)). |
| `t1-gazebo-walk-hallway` | booster-t1 | gazebo | walk-hallway | Gazebo hallway walk observation on `hallway-open` 0.2.0 ([livingproof-sim-gazebo#193](https://github.com/Living-Proof-Labs/livingproof-sim-gazebo/issues/193)). |
| `g1-gazebo-walk-corner-left` | unitree-g1 | gazebo | walk-corner-left | Gazebo corner observation on `hallway-corner` 0.3.0 ([livingproof-sim-gazebo#193](https://github.com/Living-Proof-Labs/livingproof-sim-gazebo/issues/193)). |
| `g1-gazebo-walk-corner-right` | unitree-g1 | gazebo | walk-corner-right | Gazebo corner observation on `hallway-corner` 0.3.0 ([livingproof-sim-gazebo#193](https://github.com/Living-Proof-Labs/livingproof-sim-gazebo/issues/193)). |
| `go1-gazebo-walk-corner-left` | unitree-go1 | gazebo | walk-corner-left | Gazebo corner observation on `hallway-corner` 0.4.0, with the floor extending 1 m past the `finish-line` ([livingproof-worlds#141](https://github.com/Living-Proof-Labs/livingproof-worlds/issues/141)). |
| `go1-gazebo-walk-corner-right` | unitree-go1 | gazebo | walk-corner-right | Gazebo corner observation on `hallway-corner` 0.4.0, with the floor extending 1 m past the `finish-line` ([livingproof-worlds#141](https://github.com/Living-Proof-Labs/livingproof-worlds/issues/141)). |
| `t1-gazebo-walk-corner-left` | booster-t1 | gazebo | walk-corner-left | Gazebo corner observation on `hallway-corner` 0.3.0 ([livingproof-sim-gazebo#193](https://github.com/Living-Proof-Labs/livingproof-sim-gazebo/issues/193)). |
| `t1-gazebo-walk-corner-right` | booster-t1 | gazebo | walk-corner-right | Gazebo corner observation on `hallway-corner` 0.3.0 ([livingproof-sim-gazebo#193](https://github.com/Living-Proof-Labs/livingproof-sim-gazebo/issues/193)). |
| `g1-gazebo-walk-hallway-turn-return` | unitree-g1 | gazebo | walk-hallway-turn-return | Gazebo straight-hallway turnaround-and-return observation on `hallway-open` 0.2.0 ([livingproof-sim-gazebo#193](https://github.com/Living-Proof-Labs/livingproof-sim-gazebo/issues/193)). |
| `go1-gazebo-walk-hallway-turn-return` | unitree-go1 | gazebo | walk-hallway-turn-return | Gazebo straight-hallway turnaround-and-return observation on `hallway-open` 0.2.0 ([livingproof-sim-gazebo#193](https://github.com/Living-Proof-Labs/livingproof-sim-gazebo/issues/193)). |
| `t1-gazebo-walk-hallway-turn-return` | booster-t1 | gazebo | walk-hallway-turn-return | Gazebo straight-hallway turnaround-and-return observation on `hallway-open` 0.2.0 ([livingproof-sim-gazebo#193](https://github.com/Living-Proof-Labs/livingproof-sim-gazebo/issues/193)). |
| `g1-gazebo-walk-hallway-backward-return` | unitree-g1 | gazebo | walk-hallway-backward-return | Gazebo straight-hallway backward-return observation on `hallway-open` 0.2.0 ([livingproof-sim-gazebo#193](https://github.com/Living-Proof-Labs/livingproof-sim-gazebo/issues/193)). Omits `command` per spec; robot adapter does not yet declare backward-return support. |
| `go1-gazebo-walk-hallway-backward-return` | unitree-go1 | gazebo | walk-hallway-backward-return | Gazebo straight-hallway backward-return observation on `hallway-open` 0.2.0 ([livingproof-sim-gazebo#193](https://github.com/Living-Proof-Labs/livingproof-sim-gazebo/issues/193)). Omits `command` per spec; robot adapter does not yet declare backward-return support. |
| `t1-gazebo-walk-hallway-backward-return` | booster-t1 | gazebo | walk-hallway-backward-return | Gazebo straight-hallway backward-return observation on `hallway-open` 0.2.0 ([livingproof-sim-gazebo#193](https://github.com/Living-Proof-Labs/livingproof-sim-gazebo/issues/193)). Omits `command` per spec; robot adapter does not yet declare backward-return support. |
| `g1-gazebo-walk-corner-turn-return` | unitree-g1 | gazebo | walk-corner-turn-return | Gazebo corner-hallway turnaround-and-return observation on `hallway-corner` 0.3.0 ([livingproof-sim-gazebo#193](https://github.com/Living-Proof-Labs/livingproof-sim-gazebo/issues/193)). Omits `command` per spec; robot adapter does not yet declare `walk-corner-turn-return` support. |
| `go1-gazebo-walk-corner-turn-return` | unitree-go1 | gazebo | walk-corner-turn-return | Gazebo corner-hallway turnaround-and-return observation on `hallway-corner` 0.3.0 ([livingproof-sim-gazebo#193](https://github.com/Living-Proof-Labs/livingproof-sim-gazebo/issues/193)). Omits `command` per spec; robot adapter does not yet declare `walk-corner-turn-return` support. |
| `t1-gazebo-walk-corner-turn-return` | booster-t1 | gazebo | walk-corner-turn-return | Gazebo corner-hallway turnaround-and-return observation on `hallway-corner` 0.3.0 ([livingproof-sim-gazebo#193](https://github.com/Living-Proof-Labs/livingproof-sim-gazebo/issues/193)). Omits `command` per spec; robot adapter does not yet declare `walk-corner-turn-return` support. |
| `g1-gazebo-walk-corner-backward-return` | unitree-g1 | gazebo | walk-corner-backward-return | Gazebo corner-hallway backward-return observation on `hallway-corner` 0.3.0 ([livingproof-sim-gazebo#193](https://github.com/Living-Proof-Labs/livingproof-sim-gazebo/issues/193)). Omits `command` per spec; robot adapter does not yet declare `walk-corner-backward-return` support. |
| `go1-gazebo-walk-corner-backward-return` | unitree-go1 | gazebo | walk-corner-backward-return | Gazebo corner-hallway backward-return observation on `hallway-corner` 0.3.0 ([livingproof-sim-gazebo#193](https://github.com/Living-Proof-Labs/livingproof-sim-gazebo/issues/193)). Omits `command` per spec; robot adapter does not yet declare `walk-corner-backward-return` support. |
| `t1-gazebo-walk-corner-backward-return` | booster-t1 | gazebo | walk-corner-backward-return | Gazebo corner-hallway backward-return observation on `hallway-corner` 0.3.0 ([livingproof-sim-gazebo#193](https://github.com/Living-Proof-Labs/livingproof-sim-gazebo/issues/193)). Omits `command` per spec; robot adapter does not yet declare `walk-corner-backward-return` support. |

## Exclusions

| Robot | Simulator | Scenario | Reason |
| --- | --- | --- | --- |
| unitree-g1 | gazebo | any | Gazebo is not in the passing baseline matrix; the 7 packaged hallway and corner scenarios run in the `observe-gazebo` lane on `livingproof-gazebo` 17.8.5 with `livingproof-sim-gazebo` 2.6.3. |
| unitree-g1 | mujoco | any other | Only walk-hallway is in the passing baseline matrix; walk-corner-left, walk-corner-right, walk-hallway-turn-return, walk-hallway-backward-return, walk-corner-turn-return, and walk-corner-backward-return run in the observations lane. |
| unitree-go1 | mujoco | any other | Only walk-hallway is in the passing baseline matrix; walk-corner-left, walk-corner-right, walk-hallway-turn-return, walk-hallway-backward-return, walk-corner-turn-return, and walk-corner-backward-return run in the observations lane. |
| booster-t1 | mujoco | any other | Only walk-hallway is in the passing baseline matrix; walk-corner-left, walk-corner-right, walk-hallway-turn-return, walk-hallway-backward-return, walk-corner-turn-return, and walk-corner-backward-return run in the observations lane. |
| unitree-go1 | gazebo | any | Gazebo is not in the passing baseline matrix; the 7 packaged hallway and corner scenarios run in the `observe-gazebo` lane on `livingproof-gazebo` 17.8.5 with `livingproof-sim-gazebo` 2.6.3. |
| booster-t1 | gazebo | any | Gazebo is not in the passing baseline matrix; the 7 packaged hallway and corner scenarios run in the `observe-gazebo` lane on `livingproof-gazebo` 17.8.5 with `livingproof-sim-gazebo` 2.6.3. |

A combination listed under Combinations or Observations is run even when a
wildcard exclusion would otherwise match it. The check refuses an exclusion that
names a listed combination or observation exactly.

## The stack under qualification

The MuJoCo baseline and observation stack stays on the released `livingproof`
17.8.4 image (keeping MuJoCo as the suggested path and leaving
`qualification/last-passing.json` unchanged). That image ships
`livingproof-robot` 4.1.1 alongside `livingproof-unitree-g1` 5.2.1,
`livingproof-unitree-go1` 4.2.0, and `livingproof-booster-t1` 4.2.0 (all
exposing packaged scenario configs under `livingproof.robot_scenarios`),
includes `livingproof-scenario-parameters` 5.4.2 for offline round-trip
scenario resolution without `--specs-root`, and locks `livingproof-verifier`
20.15.0, `livingproof-evaluator-scenario` 2.5.3, `livingproof-results` 4.9.1,
`livingproof-reporter` 5.12.1 and `livingproof-evaluator-mcp` 2.11.2. The `env`
block and the `uses:` pins in the workflow hold it:

- shared image `ghcr.io/living-proof-labs/livingproof:17.8.4`, pinned by its
  multi-architecture index digest. It carries the verifier and every robot,
  simulator and evaluator the matrix uses, so no baseline combination has
  package overrides. The verifier version a run used is read from its `run.json`
  and recorded;
- Gazebo observation lanes run in the dedicated `observe-gazebo` job on
  `ghcr.io/living-proof-labs/livingproof-gazebo:17.8.5` (pinned by its
  multi-architecture index digest; `17.8.4` did not publish a Gazebo image),
  with the released `livingproof-sim-gazebo` `2.6.3` wheel (`v2.6.3`, verified
  against its pinned SHA-256 and release `SHA256SUMS`) overlaid through
  `Living-Proof-Labs/livingproof/.github/actions/system-test` `v17.8.5`.
  `prepare-image` enables `include-system-site-packages = true` in
  `/opt/livingproof/pyvenv.cfg` so `gz.math7` and `gz.sim8` load without
  shadowing `/opt/livingproof`'s `protobuf`, and persists `LIVINGPROOF_IMAGE_REF`
  so `run.json` records the pinned Gazebo base image digest while
  `provenance.simulator.name` records `gazebo`. `Verify` runs through
  the generated `PATH` wrapper with trial media enabled (matching `verify-action`'s
  default so Gazebo reports include WebM video replays); `Report` and
  `Attach review offer` assemble artifacts on `RUNTIME` (`livingproof:17.8.4`),
  and results publish to the qualification report history alongside MuJoCo;
- the mock combination keeps `qualification/configs/mock-mock.json`, pinned to
  the versions the image locks: `livingproof-robot` 4.1.1, `livingproof-sim`
  5.1.20 and `livingproof-evaluator` 4.4.9. The verifier refuses a config whose
  version differs from the installed package;
- the packaged robot scenario entries (21 MuJoCo baseline and observation slices
  plus 21 Gazebo observations across G1, Go1, and Booster T1 for the 7 hallway
  and corner scenarios) use `packaged:<robot>/<scenario>` instead of checked-in
  copies under `qualification/configs/`. Before `Verify`, `tools/qualify.py
  resolve-config` runs inside the relevant runtime image (after installing any
  candidate `packages` overlay via `livingproof install` for MuJoCo), loads the
  scenario JSON via `livingproof_robot.load_scenario_config`, and fills exact
  installed versions for `trial.robot`, `trial.sim`, and the top-level
  `evaluators` packages (`livingproof-evaluator-run` and
  `livingproof-evaluator-scenario`; 3.1.28 and 2.5.3 in `livingproof` 17.8.4,
  3.1.29 and 2.5.4 in `livingproof-gazebo` 17.8.5, which also ships
  `livingproof-unitree-go1` 4.3.0 instead of 4.2.0). For non-MuJoCo entries
  whose packaged config bakes `<prefix>-mujoco-<scenario>` into `trial.name`,
  `resolve-config` relabels only that exact matching slice to
  `<prefix>-<sim>-<scenario>` while still rejecting any other mismatch. Native
  packaged-config resolution inside `livingproof-verifier` is tracked in
  [livingproof-verifier#154](https://github.com/Living-Proof-Labs/livingproof-verifier/issues/154);
- verify-action v1.8.0, livingproof-results-github-actions v4.7.1 (which locks
  `livingproof-results` 4.9.1 so `UNSUPPORTED` verdicts and `preconditions`
  validate), report-action v1.10.1 and attach-review-offer v2.11.0, each pinned
  by full commit and release tag.

Each packaged G1, Go1, and T1 scenario config defines the robot repository's
trial parameters (`configuration`, `scenario`, `world`, and where specified
`name`, `duration_s`, and `command`). The G1 `walk-hallway` config omits
`trial.name`, so its run is recorded under the name the verifier derives,
`walk-hallway-playground-unitree-g1-mujoco`. The `walk-hallway-turn-return`,
`walk-hallway-backward-return`, `walk-corner-turn-return`, and
`walk-corner-backward-return` observation configs set `duration_s` 54 and omit
`command` per their scenario specifications, and none of the three robot
adapters yet drive backward return or declare `walk-hallway-turn-return`,
`walk-hallway-backward-return`, `walk-corner-turn-return`, or
`walk-corner-backward-return` support in their robot manifest.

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
   under `observations`, in `qualification/matrix.json`. Use
   `packaged:<robot>/<scenario>` when the robot package ships that scenario
   config under `livingproof.robot_scenarios` (listing shared evaluator package
   names without versions in top-level `evaluators`), or add a config file under
   `qualification/configs/` for entries without a packaged config (such as
   `mock-mock`). A config's `trial.name`, if it sets one, is the entry id; it
   may leave the name out so the verifier derives it. Its robot, simulator and
   scenario references match the matrix entry.
2. Update the exclusions so nothing is silently left out.
3. Run `task verify`. The check in `tools/check.py` refuses a matrix that has
   no mock combination, no real combination, no stated exclusions, an unknown
   field, a duplicate id across `combinations` and `observations`, an exact
   exclusion matching a combination or observation, a file or `packaged:` config
   ref that does not match its entry, missing top-level `evaluators` when
   `packaged:` refs are used, or missing `resolve-config` /
   `observe` / `observe-gazebo` / `check-observation` wiring in `.github/workflows/qualify.yml`.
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
