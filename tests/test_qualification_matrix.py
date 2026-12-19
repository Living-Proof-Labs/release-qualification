# SPDX-License-Identifier: Apache-2.0
"""Tests for the qualification matrix check in tools/check.py."""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import check as repo_check  # noqa: E402

MATRIX = "qualification/matrix.json"


class QualificationMatrixTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name) / "repo"
        shutil.copytree(
            ROOT,
            self.root,
            ignore=shutil.ignore_patterns(".git", ".venv", ".venv-docs", "artifacts", "__pycache__"),
        )

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _matrix(self) -> dict:
        return json.loads((self.root / MATRIX).read_text(encoding="utf-8"))

    def _write_matrix(self, matrix: dict) -> None:
        (self.root / MATRIX).write_text(json.dumps(matrix, indent=2) + "\n", encoding="utf-8")

    def _config(self, combo_id: str) -> tuple[Path, dict]:
        path = self.root / f"qualification/configs/{combo_id}.json"
        return path, json.loads(path.read_text(encoding="utf-8"))

    def _assert_error(self, fragment: str) -> None:
        errors = repo_check.check_matrix(self.root)
        self.assertTrue(any(fragment in err for err in errors), errors)

    def test_checked_in_matrix_passes(self) -> None:
        self.assertEqual(repo_check.check_matrix(ROOT), [])

    def test_checked_in_matrix_has_mock_and_the_hallway_slices(self) -> None:
        matrix = json.loads((ROOT / MATRIX).read_text(encoding="utf-8"))
        ids = [combo["id"] for combo in matrix["combinations"]]
        self.assertEqual(
            ids,
            ["mock-mock", "g1-mujoco-walk-hallway", "go1-mujoco-walk-hallway", "t1-mujoco-walk-hallway"],
        )

    def test_mock_config_matches_image_versions(self) -> None:
        config = json.loads((ROOT / "qualification/configs/mock-mock.json").read_text(encoding="utf-8"))
        self.assertEqual(
            config,
            {
                "format": "livingproof-verifier-config/2.0.0",
                "trial": {
                    "name": "mock-mock",
                    "robot": "mock@4.0.17",
                    "sim": "mock@5.1.19",
                },
                "evaluators": [
                    {
                        "package": "livingproof-evaluator",
                        "version": "4.4.8",
                        "id": "mock-evaluator-pass",
                    }
                ],
            },
        )

    def test_go1_and_t1_run_from_the_image_with_the_robot_repositories_trial(self) -> None:
        matrix = json.loads((ROOT / MATRIX).read_text(encoding="utf-8"))
        self.assertFalse(
            [e for e in matrix["exclusions"] if e["robot"] in ("unitree-go1", "booster-t1") and e["sim"] == "*"],
            "Go1 and T1 are in the released image; no exclusion may drop them wholesale.",
        )
        for combo in matrix["combinations"]:
            self.assertNotIn("packages", combo)
        g1 = json.loads((ROOT / "qualification/configs/g1-mujoco-walk-hallway.json").read_text(encoding="utf-8"))
        for combo_id, robot in (("go1-mujoco-walk-hallway", "unitree-go1@4.0.27"),
                                ("t1-mujoco-walk-hallway", "booster-t1@4.0.20")):
            config = json.loads((ROOT / f"qualification/configs/{combo_id}.json").read_text(encoding="utf-8"))
            trial = config["trial"]
            self.assertEqual(trial["robot"], robot)
            self.assertEqual(trial["configuration"], "playground")
            self.assertEqual(trial["scenario"], "walk-hallway@0.2.0")
            self.assertEqual(trial["world"], {"id": "hallway-open", "version": "0.2.0"})
            self.assertEqual(trial["duration_s"], 27)
            self.assertEqual(trial["command"], {"velocity_command": [0.5, 0, 0]})
            # Same image, so the same simulator and evaluator versions as the G1 slice.
            self.assertEqual(trial["sim"], g1["trial"]["sim"])
            self.assertEqual(config["evaluators"], g1["evaluators"])

    def test_checked_in_observations_have_corner_and_round_trip_runs(self) -> None:
        matrix = json.loads((ROOT / MATRIX).read_text(encoding="utf-8"))
        observations = matrix["observations"]
        self.assertEqual(
            [obs["id"] for obs in observations],
            [
                "g1-mujoco-walk-corner-left",
                "g1-mujoco-walk-corner-right",
                "go1-mujoco-walk-corner-left",
                "go1-mujoco-walk-corner-right",
                "t1-mujoco-walk-corner-left",
                "t1-mujoco-walk-corner-right",
                "g1-mujoco-walk-hallway-turn-return",
                "go1-mujoco-walk-hallway-turn-return",
                "t1-mujoco-walk-hallway-turn-return",
                "g1-mujoco-walk-hallway-backward-return",
                "go1-mujoco-walk-hallway-backward-return",
                "t1-mujoco-walk-hallway-backward-return",
                "g1-mujoco-walk-corner-turn-return",
                "go1-mujoco-walk-corner-turn-return",
                "t1-mujoco-walk-corner-turn-return",
                "g1-mujoco-walk-corner-backward-return",
                "go1-mujoco-walk-corner-backward-return",
                "t1-mujoco-walk-corner-backward-return",
            ],
        )
        g1 = json.loads((ROOT / "qualification/configs/g1-mujoco-walk-hallway.json").read_text(encoding="utf-8"))
        expected_robots = {
            "unitree-g1": "unitree-g1@5.0.17",
            "unitree-go1": "unitree-go1@4.0.27",
            "booster-t1": "booster-t1@4.0.20",
        }
        expected_scenarios = {
            "walk-corner-left": ("walk-corner-left@0.3.0", {"id": "hallway-corner", "version": "0.3.0"}, 27, {"velocity_command": [0.5, 0, 0]}),
            "walk-corner-right": ("walk-corner-right@0.2.0", {"id": "hallway-corner", "version": "0.3.0"}, 27, {"velocity_command": [0.5, 0, 0]}),
            "walk-hallway-turn-return": ("walk-hallway-turn-return@0.1.0", {"id": "hallway-open", "version": "0.2.0"}, 54, None),
            "walk-hallway-backward-return": ("walk-hallway-backward-return@0.1.0", {"id": "hallway-open", "version": "0.2.0"}, 54, None),
            "walk-corner-turn-return": ("walk-corner-turn-return@0.1.0", {"id": "hallway-corner", "version": "0.3.0"}, 54, None),
            "walk-corner-backward-return": ("walk-corner-backward-return@0.1.0", {"id": "hallway-corner", "version": "0.3.0"}, 54, None),
        }
        for obs in observations:
            config = json.loads((ROOT / obs["config"]).read_text(encoding="utf-8"))
            trial = config["trial"]
            scen_ref, world_ref, duration_s, command = expected_scenarios[obs["scenario"]]
            self.assertEqual(trial["name"], obs["id"])
            self.assertEqual(trial["robot"], expected_robots[obs["robot"]])
            self.assertEqual(trial["sim"], g1["trial"]["sim"])
            self.assertEqual(trial["configuration"], "playground")
            self.assertEqual(trial["scenario"], scen_ref)
            self.assertEqual(trial["world"], world_ref)
            self.assertEqual(trial["duration_s"], duration_s)
            if command is None:
                self.assertNotIn("command", trial)
            else:
                self.assertEqual(trial["command"], command)
            self.assertEqual(config["evaluators"], g1["evaluators"])

    def test_rejects_duplicate_id_across_combinations_and_observations(self) -> None:
        matrix = self._matrix()
        matrix["observations"][0]["id"] = matrix["combinations"][0]["id"]
        self._write_matrix(matrix)
        self._assert_error("repeats observation id 'mock-mock'")

    def test_rejects_duplicate_id_within_observations(self) -> None:
        matrix = self._matrix()
        matrix["observations"][1]["id"] = matrix["observations"][0]["id"]
        self._write_matrix(matrix)
        self._assert_error(f"repeats observation id '{matrix['observations'][0]['id']}'")

    def test_mock_in_observations_does_not_satisfy_baseline_mock_requirement(self) -> None:
        matrix = self._matrix()
        mock_combo = [c for c in matrix["combinations"] if c["robot"] == "mock"][0]
        matrix["combinations"] = [c for c in matrix["combinations"] if c["robot"] != "mock"]
        matrix["observations"].append(mock_combo)
        self._write_matrix(matrix)
        self._assert_error("must keep one inexpensive mock combination")

    def test_rejects_exclusion_of_an_observation(self) -> None:
        matrix = self._matrix()
        obs = matrix["observations"][0]
        matrix["exclusions"].append(
            {"robot": obs["robot"], "sim": obs["sim"], "scenario": obs["scenario"], "reason": "conflict"}
        )
        self._write_matrix(matrix)
        self._assert_error("excludes a combination the matrix runs")

    def test_rejects_non_list_observations(self) -> None:
        matrix = self._matrix()
        matrix["observations"] = {}
        self._write_matrix(matrix)
        self._assert_error("'observations' must be a list")

    def test_rejects_missing_matrix(self) -> None:
        (self.root / MATRIX).unlink()
        self._assert_error("Missing qualification/matrix.json")

    def test_rejects_wrong_format(self) -> None:
        matrix = self._matrix()
        matrix["format"] = "release-qualification-matrix/0"
        self._write_matrix(matrix)
        self._assert_error("must be an object with format")

    def test_rejects_duplicate_combination_id(self) -> None:
        matrix = self._matrix()
        matrix["combinations"].append(dict(matrix["combinations"][0]))
        self._write_matrix(matrix)
        self._assert_error("repeats combination id 'mock-mock'")

    def test_rejects_unknown_combination_field(self) -> None:
        matrix = self._matrix()
        matrix["combinations"][0]["packages"] = "livingproof-verifier=1.0.0"
        self._write_matrix(matrix)
        self._assert_error("unknown field(s) ['packages']")

    def test_rejects_missing_config_file(self) -> None:
        (self.root / "qualification/configs/g1-mujoco-walk-hallway.json").unlink()
        self._assert_error("must be an existing file under qualification/configs/")

    def test_rejects_config_robot_that_does_not_match_matrix(self) -> None:
        path, config = self._config("g1-mujoco-walk-hallway")
        config["trial"]["robot"] = "unitree-go1@1.0.0"
        path.write_text(json.dumps(config), encoding="utf-8")
        self._assert_error("trial.robot must be 'unitree-g1@<version>'")

    def test_rejects_config_reference_without_version(self) -> None:
        path, config = self._config("g1-mujoco-walk-hallway")
        config["trial"]["sim"] = "mujoco"
        path.write_text(json.dumps(config), encoding="utf-8")
        self._assert_error("trial.sim must be 'mujoco@<version>'")

    def test_rejects_config_scenario_that_does_not_match_matrix(self) -> None:
        path, config = self._config("mock-mock")
        config["trial"]["scenario"] = "walk-hallway@0.2.0"
        path.write_text(json.dumps(config), encoding="utf-8")
        self._assert_error("but qualification/matrix.json combinations[0] says 'none'")

    def test_rejects_trial_name_that_differs_from_id(self) -> None:
        path, config = self._config("mock-mock")
        config["trial"]["name"] = "mock"
        path.write_text(json.dumps(config), encoding="utf-8")
        self._assert_error("trial.name must equal the combination id 'mock-mock'")

    def test_accepts_a_config_that_leaves_the_trial_name_out(self) -> None:
        path, config = self._config("mock-mock")
        del config["trial"]["name"]
        path.write_text(json.dumps(config), encoding="utf-8")
        self.assertEqual(repo_check.check_matrix(self.root), [])

    def test_g1_config_is_the_customer_template_config_without_a_trial_name(self) -> None:
        # The G1 slice runs the same trial as verification-report-template's verify.json
        # (verification-report-template#46), which leaves the trial name to the verifier.
        # livingproof 17.8.0 ships newer G1, MuJoCo and evaluator versions than the
        # template's config names, so only those exact versions differ from it.
        config = json.loads((ROOT / "qualification/configs/g1-mujoco-walk-hallway.json").read_text(encoding="utf-8"))
        self.assertNotIn("name", config["trial"])
        self.assertEqual(
            config,
            {
                "format": "livingproof-verifier-config/2.0.0",
                "trial": {
                    "robot": "unitree-g1@5.0.17",
                    "sim": "mujoco@9.3.14",
                    "configuration": "playground",
                    "scenario": "walk-hallway@0.2.0",
                    "world": {"id": "hallway-open", "version": "0.2.0"},
                },
                "evaluators": [
                    {"package": "livingproof-evaluator-run", "version": "3.1.26"},
                    {"package": "livingproof-evaluator-scenario", "version": "2.5.3"},
                ],
            },
        )

    def test_rejects_evaluator_without_exact_version(self) -> None:
        path, config = self._config("mock-mock")
        del config["evaluators"][0]["version"]
        path.write_text(json.dumps(config), encoding="utf-8")
        self._assert_error("must name each evaluator by package and exact version")

    def test_requires_a_mock_combination(self) -> None:
        matrix = self._matrix()
        matrix["combinations"] = [c for c in matrix["combinations"] if c["robot"] != "mock"]
        self._write_matrix(matrix)
        self._assert_error("must keep one inexpensive mock combination")

    def test_requires_a_real_combination(self) -> None:
        matrix = self._matrix()
        matrix["combinations"] = [c for c in matrix["combinations"] if c["robot"] == "mock"]
        self._write_matrix(matrix)
        self._assert_error("must include at least one real robot and simulator combination")

    def test_requires_stated_exclusions(self) -> None:
        matrix = self._matrix()
        matrix["exclusions"] = []
        self._write_matrix(matrix)
        self._assert_error("must state its exclusions")

    def test_rejects_exclusion_without_reason(self) -> None:
        matrix = self._matrix()
        matrix["exclusions"][0]["reason"] = " "
        self._write_matrix(matrix)
        self._assert_error("exclusions[0] must set non-empty")

    def test_rejects_exclusion_of_a_combination_the_matrix_runs(self) -> None:
        matrix = self._matrix()
        matrix["exclusions"].append(
            {"robot": "unitree-g1", "sim": "mujoco", "scenario": "walk-hallway", "reason": "conflict"}
        )
        self._write_matrix(matrix)
        self._assert_error("excludes a combination the matrix runs")

    def test_rejects_qualify_workflow_on_every_push_or_in_merge_queue(self) -> None:
        workflow = self.root / ".github/workflows/qualify.yml"
        original = workflow.read_text(encoding="utf-8")
        for trigger in ("merge_group:", "push:", "schedule:"):
            with self.subTest(trigger=trigger):
                workflow.write_text(original.replace("  workflow_dispatch:\n", f"  workflow_dispatch:\n  {trigger}\n"), encoding="utf-8")
                self._assert_error(f"must not trigger on {trigger.rstrip(':')}")
        workflow.write_text(original, encoding="utf-8")

    def test_rejects_qualify_workflow_without_on_demand_trigger(self) -> None:
        workflow = self.root / ".github/workflows/qualify.yml"
        workflow.write_text(workflow.read_text(encoding="utf-8").replace("workflow_dispatch:", "workflow_call:"), encoding="utf-8")
        self._assert_error("must run on demand (workflow_dispatch)")

    def _set_workflow_on(self, replacement: str) -> None:
        workflow = self.root / ".github/workflows/qualify.yml"
        text = workflow.read_text(encoding="utf-8")
        start = text.index("\non:") + 1
        end = text.index("\npermissions:")
        workflow.write_text(text[:start] + replacement + text[end:], encoding="utf-8")

    def test_checked_in_triggers_parse_as_dispatch_and_filtered_pull_request(self) -> None:
        text = (ROOT / ".github/workflows/qualify.yml").read_text(encoding="utf-8")
        triggers, problem = repo_check.workflow_triggers(text)
        self.assertIsNone(problem)
        self.assertEqual(
            triggers,
            {
                "workflow_dispatch": None,
                "pull_request": [".github/workflows/qualify.yml", "qualification/**"],
            },
        )

    def test_rejects_flow_list_with_push(self) -> None:
        self._set_workflow_on("on: [push, workflow_dispatch]\n")
        self._assert_error("must not trigger on push")
        self._assert_error("must run on pull_request")

    def test_rejects_scalar_trigger(self) -> None:
        self._set_workflow_on("on: push\n")
        self._assert_error("must not trigger on push")
        self._assert_error("must run on demand (workflow_dispatch)")

    def test_rejects_other_events_in_a_block_mapping(self) -> None:
        for event in ("schedule", "merge_group", "pull_request_target", "push", "workflow_run", "release"):
            with self.subTest(event=event):
                self._set_workflow_on(
                    "on:\n  workflow_dispatch:\n  pull_request:\n    paths:\n"
                    "      - .github/workflows/qualify.yml\n      - qualification/**\n"
                    f"  {event}:\n    branches: [main]\n"
                )
                self._assert_error(f"must not trigger on {event}")

    def test_rejects_pull_request_without_paths_filter(self) -> None:
        self._set_workflow_on("on:\n  workflow_dispatch:\n  pull_request:\n")
        self._assert_error("pull_request must have a paths filter")
        self._set_workflow_on("on:\n  workflow_dispatch:\n  pull_request:\n    types: [opened]\n")
        self._assert_error("pull_request must have a paths filter")
        self._set_workflow_on("on:\n  workflow_dispatch:\n  pull_request: {}\n")
        self._assert_error("pull_request must have a paths filter")

    def test_rejects_paths_that_miss_the_workflow_or_the_matrix(self) -> None:
        self._set_workflow_on(
            "on:\n  workflow_dispatch:\n  pull_request:\n    paths:\n      - qualification/**\n"
        )
        self._assert_error("must cover '.github/workflows/qualify.yml'")
        self._set_workflow_on(
            "on:\n  workflow_dispatch:\n  pull_request:\n    paths:\n      - .github/workflows/qualify.yml\n"
        )
        self._assert_error("must cover 'qualification/'")

    def test_accepts_flow_list_paths(self) -> None:
        self._set_workflow_on(
            "on:\n  workflow_dispatch:\n  pull_request:\n"
            "    paths: ['.github/workflows/qualify.yml', 'qualification/**']\n"
        )
        errors = repo_check.check_matrix(self.root)
        self.assertEqual([e for e in errors if "qualify.yml" in e and "trigger" in e.lower()], [])

    def test_rejects_flow_mapping_and_missing_on_block(self) -> None:
        self._set_workflow_on("on: {workflow_dispatch: {}, push: {}}\n")
        self._assert_error("flow mapping")
        self._set_workflow_on("triggers:\n  workflow_dispatch:\n")
        self._assert_error("has no top-level on: block")

    def test_comments_do_not_hide_or_add_triggers(self) -> None:
        self._set_workflow_on(
            "on:\n  workflow_dispatch:\n  # push:\n  pull_request:  # paths below\n    paths:\n"
            "      - .github/workflows/qualify.yml\n      - qualification/**\n"
        )
        self.assertEqual([e for e in repo_check.check_matrix(self.root) if "trigger" in e.lower()], [])

    def test_rejects_qualify_workflow_with_fail_fast(self) -> None:
        workflow = self.root / ".github/workflows/qualify.yml"
        workflow.write_text(workflow.read_text(encoding="utf-8").replace("fail-fast: false", "fail-fast: true"), encoding="utf-8")
        self._assert_error("must set fail-fast: false")

    def test_rejects_matrix_in_required_gate(self) -> None:
        verify = self.root / ".github/workflows/verify.yml"
        verify.write_text(verify.read_text(encoding="utf-8") + "\n# uses: ./.github/workflows/qualify.yml\n", encoding="utf-8")
        self._assert_error("must not call qualify.yml")

    def test_check_repository_includes_matrix_errors(self) -> None:
        (self.root / MATRIX).unlink()
        errors = repo_check.check_repository(self.root)
        self.assertTrue(any("Missing qualification/matrix.json" in err for err in errors), errors)


if __name__ == "__main__":
    unittest.main()
