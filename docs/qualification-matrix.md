<!-- SPDX-License-Identifier: Apache-2.0 -->

# Qualification matrix

The matrix lists the robot, simulator and scenario combinations this repository
qualifies together, as one released stack, before that stack reaches the
customer template. It starts small and grows deliberately. Anything not listed
is either named as an exclusion with a reason or not yet considered; the matrix
never implies the full product of every robot, simulator and scenario.

- Matrix: [qualification/matrix.json](../qualification/matrix.json)
- Verifier configs, one per combination: [qualification/configs/](../qualification/configs/mock-mock.json)
- Workflow: [.github/workflows/qualify.yml](../.github/workflows/qualify.yml)

## Combinations

| Id | Robot | Simulator | Scenario | Why it is in the matrix |
| --- | --- | --- | --- | --- |
| `mock-mock` | mock | mock | none | Inexpensive mock run that proves the Verify, Results and Report path before any real slice. |
| `g1-mujoco-walk-hallway` | unitree-g1 | mujoco | walk-hallway | First real slice. The same trial as the customer template's example config. |

## Exclusions

| Robot | Simulator | Scenario | Reason |
| --- | --- | --- | --- |
| unitree-g1 | gazebo | any | livingproof-sim-gazebo is not installed in the pinned shared image (livingproof 17.0.21). |
| unitree-go1 | any | any | livingproof-unitree-go1 is not installed in the pinned shared image. |
| booster-t1 | any | any | livingproof-booster-t1 is not installed in the pinned shared image. |
| unitree-g1 | mujoco | any other | Only walk-hallway is in the first slice. Add other scenarios deliberately, one combination at a time. |

A combination listed under Combinations is run even when a wildcard exclusion
would otherwise match it. The check refuses an exclusion that names a listed
combination exactly.

## The stack under qualification

The stack is the customer template's v2.0.0 baseline. The `env` block and
the `uses:` pins in the workflow hold it:

- shared image `ghcr.io/living-proof-labs/livingproof:17.0.21`, pinned by its
  multi-architecture index digest;
- livingproof-verifier 20.8.0, livingproof-evaluator-run 3.1.9 and
  livingproof-evaluator-scenario 2.2.5, installed on top of the image as the
  template does until the image carries world references;
- verify-action v1.7.1, livingproof-results-github-actions v4.6.0 and
  report-action v1.10.0, each pinned by full commit and release tag.

Each combination's config names its robot, simulator, scenario, world and
evaluators by exact version, in the same format as the template's config.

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

1. Add or remove a combination in `qualification/matrix.json` and its config in
   `qualification/configs/`. The config's `trial.name` is the combination
   id, and its robot, simulator and scenario references match the matrix entry.
2. Update the exclusions so nothing is silently left out.
3. Run `task verify`. The check in `tools/check.py` refuses a matrix that
   has no mock combination, no real combination, no stated exclusions, an
   unknown field, or a config that does not match its entry.
4. Open a pull request. The Qualify workflow runs the changed matrix on it.

## Not covered yet

These parts of issue #2 are planned for follow-up pull requests:

- overlaying one explicitly pinned candidate library on the stable baseline in
  a pull request, with its artifact and digest recorded and kept apart from
  the baseline;
- recording the last passing version set and its evidence in this repository.
