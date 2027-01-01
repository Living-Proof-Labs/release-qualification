# SPDX-License-Identifier: Apache-2.0
"""Tests for qualifying packaged corner trials on a different world version."""

import copy
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tests"))

import check as repo_check  # noqa: E402
import qualify  # noqa: E402
from test_qualify import PackagedConfigTests  # noqa: E402


class CornerWorldOverrideTests(PackagedConfigTests):
    def combo(self, ident):
        return copy.deepcopy(next(c for c in qualify.load_observations(self.root) if c["id"] == ident))

    def resolve(self, combo):
        scenario = combo["scenario"]
        revision = "0.3.0" if scenario.endswith("left") else "0.2.0"
        packaged = {
            "format": "livingproof-verifier-config/2.0.0",
            "trial": {
                "name": f"go1-mujoco-{scenario}",
                "configuration": "playground",
                "scenario": f"{scenario}@{revision}",
                "world": {"id": "hallway-corner", "version": "0.3.0"},
                "duration_s": 27,
                "command": {"velocity_command": [0.5, 0, 0]},
            },
        }
        resolved = qualify.resolve_config(
            self.root,
            combo,
            entry_points_fn=self._fake_entry_points(
                [self._ep("go1", self._fake_dist("4.7.1", "unitree-go1"))],
                [self._ep(combo["sim"], self._fake_dist("2.11.0"))],
            ),
            load_scenario_fn=lambda _r, _s: copy.deepcopy(packaged),
            dist_version_fn=lambda _p: "1.0.0",
        )
        return resolved, packaged

    def test_go1_gazebo_corners_use_supported_world_in_both_directions(self):
        errors = repo_check._check_entry_list(
            self.root, qualify.load_observations(self.root), "observations", set(), set(),
            evaluator_packages=qualify.load_evaluators(self.root),
        )[0]
        self.assertEqual(errors, [])
        for direction in ("left", "right"):
            with self.subTest(direction=direction):
                combo = self.combo(f"go1-gazebo-walk-corner-{direction}")
                resolved, packaged = self.resolve(combo)
                trial = resolved["trial"]
                self.assertEqual(trial["world"], {"id": "hallway-corner", "version": "0.4.0"})
                for key in ("configuration", "scenario", "duration_s", "command"):
                    self.assertEqual(trial[key], packaged["trial"][key])
                self.assertEqual(trial["name"], combo["id"])
                entries = resolved["catalog"]["scenarios"]
                self.assertEqual(len(entries), 1)
                self.assertTrue(entries[0]["override"])
                path = Path(entries[0]["path"])
                self.assertTrue(path.is_absolute())
                params = json.loads(path.read_text())
                description = json.loads(path.with_name("description.json").read_text())
                for doc in (params, description):
                    self.assertEqual(doc["world"]["id"], "hallway-corner")
                    self.assertEqual(doc["world"]["content_version"], "0.4.0")
                self.assertEqual(
                    f"{params['scenario']['id']}@{params['scenario']['revision']}", trial["scenario"]
                )
                mujoco, _ = self.resolve(self.combo(f"go1-mujoco-walk-corner-{direction}"))
                self.assertEqual(mujoco["trial"]["world"], {"id": "hallway-corner", "version": "0.3.0"})
                self.assertNotIn("catalog", mujoco)

    def test_mismatched_world_override_is_rejected(self):
        combo = self.combo("go1-gazebo-walk-corner-right")
        combo["world_override"]["version"] = "0.5.0"
        with self.assertRaisesRegex(qualify.QualifyError, "must be bound to world"):
            self.resolve(combo)
        errors = repo_check._check_entry_list(
            self.root, [combo], "observations", set(), set(),
            evaluator_packages=qualify.load_evaluators(self.root),
        )[0]
        self.assertTrue(any("must be bound to world" in error for error in errors))

        combo = self.combo("go1-gazebo-walk-corner-right")
        combo["world_override"]["scenario"] = "../outside/parameters.json"
        with self.assertRaisesRegex(qualify.QualifyError, "under qualification/"):
            self.resolve(combo)


def load_tests(loader, tests, pattern):
    return unittest.TestSuite(
        CornerWorldOverrideTests(name)
        for name in (
            "test_go1_gazebo_corners_use_supported_world_in_both_directions",
            "test_mismatched_world_override_is_rejected",
        )
    )
