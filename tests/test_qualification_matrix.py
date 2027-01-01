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

    def _write_file_combo_config(self, combo_index: int = 1, doc: dict | None = None) -> tuple[Path, dict]:
        matrix = self._matrix()
        combo = matrix["combinations"][combo_index]
        rel = f"qualification/configs/{combo['id']}.json"
        path = self.root / rel
        if doc is None:
            doc = {
                "format": "livingproof-verifier-config/2.0.0",
                "trial": {
                    "robot": f"{combo['robot']}@5.2.1",
                    "sim": f"{combo['sim']}@9.3.14",
                    "configuration": "playground",
                    "scenario": f"{combo['scenario']}@0.2.0",
                    "world": {"id": "hallway-open", "version": "0.2.0"},
                },
                "evaluators": [
                    {"package": "livingproof-evaluator-run", "version": "3.1.28"},
                    {"package": "livingproof-evaluator-scenario", "version": "2.5.3"},
                ],
            }
        path.write_text(json.dumps(doc), encoding="utf-8")
        combo["config"] = rel
        self._write_matrix(matrix)
        return path, doc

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
            ["mock-mock", "g1-mujoco-walk-hallway", "go1-mujoco-walk-hallway", "t1-mujoco-walk-hallway",
             "g1-mujoco-private-catalog"],
        )

    def test_mock_config_matches_image_versions(self) -> None:
        config = json.loads((ROOT / "qualification/configs/mock-mock.json").read_text(encoding="utf-8"))
        self.assertEqual(
            config,
            {
                "format": "livingproof-verifier-config/2.0.0",
                "trial": {
                    "name": "mock-mock",
                    "robot": "mock@4.1.16",
                    "sim": "mock@5.1.40",
                },
                "evaluators": [
                    {
                        "package": "livingproof-evaluator",
                        "version": "4.5.16",
                        "id": "mock-evaluator-pass",
                    }
                ],
            },
        )

    def test_checked_in_configs_and_packaged_robot_slices(self) -> None:
        config_files = sorted(p.name for p in (ROOT / "qualification/configs").iterdir())
        self.assertEqual(config_files, ["g1-mujoco-private-catalog.json", "mock-mock.json"])
        matrix = json.loads((ROOT / MATRIX).read_text(encoding="utf-8"))
        self.assertEqual(
            matrix["evaluators"],
            ["livingproof-evaluator-run", "livingproof-evaluator-scenario", "livingproof-evaluator-health"],
        )
        self.assertFalse(
            [e for e in matrix["exclusions"] if e["robot"] in ("unitree-go1", "booster-t1") and e["sim"] == "*"],
            "Go1 and T1 are in the released image; no exclusion may drop them wholesale.",
        )
        for combo in matrix["combinations"]:
            self.assertNotIn("packages", combo)
            if combo["robot"] == "mock":
                self.assertEqual(combo["config"], "qualification/configs/mock-mock.json")
            elif combo["id"] == "g1-mujoco-private-catalog":
                self.assertEqual(combo["config"], "qualification/configs/g1-mujoco-private-catalog.json")
            else:
                self.assertEqual(combo["config"], f"packaged:{combo['robot']}/{combo['scenario']}")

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
                "g1-mujoco-walk-hallway-coaming-step-over",
                "go1-mujoco-walk-hallway-coaming-step-over",
                "t1-mujoco-walk-hallway-coaming-step-over",
                "g1-mujoco-walk-hallway-threshold-5cm",
                "go1-mujoco-walk-hallway-threshold-5cm",
                "t1-mujoco-walk-hallway-threshold-5cm",
                "g1-mujoco-walk-hallway-threshold-15cm",
                "go1-mujoco-walk-hallway-threshold-15cm",
                "t1-mujoco-walk-hallway-threshold-15cm",
                "g1-mujoco-walk-hallway-doorway-90cm",
                "go1-mujoco-walk-hallway-doorway-90cm",
                "t1-mujoco-walk-hallway-doorway-90cm",
                "g1-mujoco-walk-hallway-doorway-80cm",
                "go1-mujoco-walk-hallway-doorway-80cm",
                "t1-mujoco-walk-hallway-doorway-80cm",
                "g1-mujoco-walk-hallway-watertight-doorway",
                "go1-mujoco-walk-hallway-watertight-doorway",
                "t1-mujoco-walk-hallway-watertight-doorway",
                "g1-mujoco-climb-stairs-straight",
                "go1-mujoco-climb-stairs-straight",
                "t1-mujoco-climb-stairs-straight",
                "g1-mujoco-descend-stairs-straight",
                "go1-mujoco-descend-stairs-straight",
                "t1-mujoco-descend-stairs-straight",
                "g1-mujoco-walk-ramp-ada-incline",
                "go1-mujoco-walk-ramp-ada-incline",
                "t1-mujoco-walk-ramp-ada-incline",
                "g1-mujoco-walk-ramp-ada-decline",
                "go1-mujoco-walk-ramp-ada-decline",
                "t1-mujoco-walk-ramp-ada-decline",
                "g1-mujoco-walk-ramp-industrial-incline",
                "go1-mujoco-walk-ramp-industrial-incline",
                "t1-mujoco-walk-ramp-industrial-incline",
                "g1-mujoco-hold-ramp-industrial-slope",
                "go1-mujoco-hold-ramp-industrial-slope",
                "t1-mujoco-hold-ramp-industrial-slope",
                "g1-mujoco-walk-floor-uneven",
                "go1-mujoco-walk-floor-uneven",
                "t1-mujoco-walk-floor-uneven",
                "g1-gazebo-walk-hallway",
                "go1-gazebo-walk-hallway",
                "t1-gazebo-walk-hallway",
                "g1-gazebo-walk-corner-left",
                "g1-gazebo-walk-corner-right",
                "go1-gazebo-walk-corner-left",
                "go1-gazebo-walk-corner-right",
                "t1-gazebo-walk-corner-left",
                "t1-gazebo-walk-corner-right",
                "g1-gazebo-walk-hallway-turn-return",
                "go1-gazebo-walk-hallway-turn-return",
                "t1-gazebo-walk-hallway-turn-return",
                "g1-gazebo-walk-hallway-backward-return",
                "go1-gazebo-walk-hallway-backward-return",
                "t1-gazebo-walk-hallway-backward-return",
                "g1-gazebo-walk-corner-turn-return",
                "go1-gazebo-walk-corner-turn-return",
                "t1-gazebo-walk-corner-turn-return",
                "g1-gazebo-walk-corner-backward-return",
                "go1-gazebo-walk-corner-backward-return",
                "t1-gazebo-walk-corner-backward-return",
                "g1-gazebo-walk-hallway-coaming-step-over",
                "go1-gazebo-walk-hallway-coaming-step-over",
                "t1-gazebo-walk-hallway-coaming-step-over",
                "g1-gazebo-walk-hallway-threshold-5cm",
                "go1-gazebo-walk-hallway-threshold-5cm",
                "t1-gazebo-walk-hallway-threshold-5cm",
                "g1-gazebo-walk-hallway-threshold-15cm",
                "go1-gazebo-walk-hallway-threshold-15cm",
                "t1-gazebo-walk-hallway-threshold-15cm",
                "g1-gazebo-walk-hallway-doorway-90cm",
                "go1-gazebo-walk-hallway-doorway-90cm",
                "t1-gazebo-walk-hallway-doorway-90cm",
                "g1-gazebo-walk-hallway-doorway-80cm",
                "go1-gazebo-walk-hallway-doorway-80cm",
                "t1-gazebo-walk-hallway-doorway-80cm",
                "g1-gazebo-walk-hallway-watertight-doorway",
                "go1-gazebo-walk-hallway-watertight-doorway",
                "t1-gazebo-walk-hallway-watertight-doorway",
                "g1-gazebo-climb-stairs-straight",
                "go1-gazebo-climb-stairs-straight",
                "t1-gazebo-climb-stairs-straight",
                "g1-gazebo-descend-stairs-straight",
                "go1-gazebo-descend-stairs-straight",
                "t1-gazebo-descend-stairs-straight",
                "g1-gazebo-walk-ramp-ada-incline",
                "go1-gazebo-walk-ramp-ada-incline",
                "t1-gazebo-walk-ramp-ada-incline",
                "g1-gazebo-walk-ramp-ada-decline",
                "go1-gazebo-walk-ramp-ada-decline",
                "t1-gazebo-walk-ramp-ada-decline",
                "g1-gazebo-walk-ramp-industrial-incline",
                "go1-gazebo-walk-ramp-industrial-incline",
                "t1-gazebo-walk-ramp-industrial-incline",
                "g1-gazebo-hold-ramp-industrial-slope",
                "go1-gazebo-hold-ramp-industrial-slope",
                "t1-gazebo-hold-ramp-industrial-slope",
                "g1-gazebo-walk-floor-uneven",
                "go1-gazebo-walk-floor-uneven",
                "t1-gazebo-walk-floor-uneven",
            ],
        )
        for obs in observations:
            self.assertEqual(obs["config"], f"packaged:{obs['robot']}/{obs['scenario']}")

    def test_rejects_invalid_packaged_refs_and_missing_evaluators(self) -> None:
        for label, mutate, expected in (
            (
                "malformed ref",
                lambda m: m["combinations"][1].__setitem__("config", "packaged:unitree-g1/"),
                "must use the form 'packaged:<robot>/<scenario>'",
            ),
            (
                "robot mismatch",
                lambda m: m["combinations"][1].__setitem__("config", "packaged:unitree-go1/walk-hallway"),
                "names robot 'unitree-go1', expected 'unitree-g1'",
            ),
            (
                "scenario mismatch",
                lambda m: m["combinations"][1].__setitem__("config", "packaged:unitree-g1/walk-corner-left"),
                "names scenario 'walk-corner-left', expected non-'none' scenario 'walk-hallway'",
            ),
            (
                "scenario none",
                lambda m: m["combinations"][0].__setitem__("config", "packaged:mock/none"),
                "expected non-'none' scenario 'none'",
            ),
            (
                "missing evaluators",
                lambda m: m.pop("evaluators"),
                "must declare a non-empty top-level 'evaluators' list",
            ),
            (
                "empty evaluators",
                lambda m: m.__setitem__("evaluators", []),
                "must be a non-empty list of distribution names",
            ),
            (
                "duplicate evaluator",
                lambda m: m.__setitem__("evaluators", ["livingproof-evaluator-run", "livingproof_evaluator_run"]),
                "repeats package",
            ),
            (
                "versioned evaluator",
                lambda m: m.__setitem__("evaluators", ["livingproof-evaluator-run==3.1.28"]),
                "must be valid distribution names",
            ),
        ):
            with self.subTest(label=label):
                matrix = self._matrix()
                mutate(matrix)
                self._write_matrix(matrix)
                self._assert_error(expected)

    def test_rejects_qualify_workflow_missing_packaged_resolution_wiring(self) -> None:
        workflow = self.root / ".github/workflows/qualify.yml"
        original = workflow.read_text(encoding="utf-8")
        marker = "\n  observe:\n"
        prep_marker = "\n  prepare-gazebo-wheel:\n"
        gz_marker = "\n  observe-gazebo:\n"
        head, observe = original.split(marker, 1)
        observe_body, after_observe = observe.split(prep_marker, 1)
        prep_body, after_prep = after_observe.split(gz_marker, 1)
        gazebo_body, tail = after_prep.split("\n  record:\n", 1)
        for label, mutated, expected in (
            (
                "qualify resolve-config",
                head.replace("resolve-config", "true") + marker + observe_body + prep_marker + prep_body + gz_marker + gazebo_body + "\n  record:\n" + tail,
                "qualify job must call 'tools/qualify.py resolve-config'",
            ),
            (
                "qualify config output",
                head.replace("config: ${{ steps.config.outputs.path }}", "config: ${{ matrix.config }}")
                + marker + observe_body + prep_marker + prep_body + gz_marker + gazebo_body + "\n  record:\n" + tail,
                "qualify job must pass 'config: ${{ steps.config.outputs.path }}'",
            ),
            (
                "observe resolve-config",
                head + marker + observe_body.replace("resolve-config", "true") + prep_marker + prep_body + gz_marker + gazebo_body + "\n  record:\n" + tail,
                "observe job must call 'tools/qualify.py resolve-config'",
            ),
            (
                "observe config output",
                head + marker + observe_body.replace("config: ${{ steps.config.outputs.path }}", "config: ${{ matrix.config }}")
                + prep_marker + prep_body + gz_marker + gazebo_body + "\n  record:\n" + tail,
                "observe job must pass 'config: ${{ steps.config.outputs.path }}'",
            ),
            (
                "observe --config-file",
                head + marker + observe_body.replace("--config-file", "--unused") + prep_marker + prep_body + gz_marker + gazebo_body + "\n  record:\n" + tail,
                "observe job must pass '--config-file' to check-observation",
            ),
            (
                "observe-gazebo resolve-config",
                head + marker + observe_body + prep_marker + prep_body + gz_marker + gazebo_body.replace("resolve-config", "true") + "\n  record:\n" + tail,
                "observe-gazebo job must call 'tools/qualify.py resolve-config'",
            ),
            (
                "observe-gazebo --config-file",
                head + marker + observe_body + prep_marker + prep_body + gz_marker + gazebo_body.replace("--config-file", "--unused") + "\n  record:\n" + tail,
                "observe-gazebo job must pass '--config-file' to check-observation",
            ),
            (
                "observe-gazebo wheel sha256",
                head + marker + observe_body + prep_marker + prep_body + gz_marker + gazebo_body.replace("GAZEBO_SIM_WHEEL_SHA256", "UNUSED") + "\n  record:\n" + tail,
                "must verify the released Gazebo wheel against GAZEBO_SIM_WHEEL_SHA256",
            ),
            (
                "observe-gazebo system-site-packages",
                head + marker + observe_body + prep_marker + prep_body + gz_marker + gazebo_body.replace("include-system-site-packages = true", "include-system-site-packages = false") + "\n  record:\n" + tail,
                "must enable include-system-site-packages",
            ),
            (
                "observe-gazebo image ref env",
                head + marker + observe_body + prep_marker + prep_body + gz_marker + gazebo_body.replace("LIVINGPROOF_IMAGE_REF=${{ env.GAZEBO_RUNTIME }}", "UNUSED=1") + "\n  record:\n" + tail,
                "must persist LIVINGPROOF_IMAGE_REF for provenance",
            ),
            (
                "missing observe-gazebo job",
                head + marker + observe_body + prep_marker + prep_body + "\n  record:\n" + tail,
                "must define an observe-gazebo job when Gazebo observations are listed",
            ),
        ):
            with self.subTest(label=label):
                workflow.write_text(mutated, encoding="utf-8")
                self._assert_error(expected)
        # Missing id: config and Resolve verifier config moved after Verify must also fail.
        with self.subTest(label="qualify missing id config"):
            workflow.write_text(original.replace("        id: config\n", "", 1), encoding="utf-8")
            self._assert_error("step 'Resolve verifier config' must set id: config")
        with self.subTest(label="qualify comment spoof"):
            spoofed = head.replace(
                "exec python /work/tools/qualify.py --root /work resolve-config --combination \"$LIVINGPROOF_QUALIFY_COMBINATION\" --out -",
                "true",
            ).replace(
                "                /work/tools/qualify.py --root /work resolve-config",
                "                # /work/tools/qualify.py --root /work resolve-config",
            )
            workflow.write_text(spoofed + marker + observe_body + prep_marker + prep_body + gz_marker + gazebo_body + "\n  record:\n" + tail, encoding="utf-8")
            self._assert_error("qualify job must call 'tools/qualify.py resolve-config'")
        with self.subTest(label="qualify resolve after verify"):
            res_hdr = "      - name: Resolve verifier config\n"
            ver_hdr = "      - name: Verify\n"
            pre, after_res = head.split(res_hdr, 1)
            res_body, after_ver_split = after_res.split(ver_hdr, 1)
            save_hdr = "      - name: Save results\n"
            ver_body, post = after_ver_split.split(save_hdr, 1)
            reordered = pre + ver_hdr + ver_body + res_hdr + res_body + save_hdr + post
            workflow.write_text(reordered + marker + observe_body + prep_marker + prep_body + gz_marker + gazebo_body + "\n  record:\n" + tail, encoding="utf-8")
            self._assert_error("must run 'Resolve verifier config' before 'Verify'")
        workflow.write_text(original, encoding="utf-8")

    def test_rejects_per_job_api_downloads_in_qualify_and_smoke(self) -> None:
        workflow = self.root / ".github/workflows/qualify.yml"
        verify_workflow = self.root / ".github/workflows/verify.yml"
        original_qualify = workflow.read_text(encoding="utf-8")
        original_verify = verify_workflow.read_text(encoding="utf-8")
        marker = "\n  observe:\n"
        prep_marker = "\n  prepare-gazebo-wheel:\n"
        gz_marker = "\n  observe-gazebo:\n"
        head, observe = original_qualify.split(marker, 1)
        observe_body, after_observe = observe.split(prep_marker, 1)
        prep_body, after_prep = after_observe.split(gz_marker, 1)
        gazebo_body, tail = after_prep.split("\n  record:\n", 1)

        def _assemble(h: str = head, o: str = observe_body, p: str = prep_body, g: str = gazebo_body, include_prep: bool = True) -> str:
            if include_prep:
                return h + marker + o + prep_marker + p + gz_marker + g + "\n  record:\n" + tail
            return h + marker + o + gz_marker + g + "\n  record:\n" + tail

        local_results_line = "          results-dir: ${{ steps.results.outputs.stage-dir }}"
        api_target_line = "          target: ${{ github.repository }}#${{ steps.results.outputs.artifact-id }}"

        for label, mutated, expected in (
            (
                "qualify report uses target",
                _assemble(h=head.replace(local_results_line, api_target_line, 1)),
                "qualify step 'Report' must use results-dir instead of target",
            ),
            (
                "qualify report uses quoted target alongside results-dir",
                _assemble(h=head.replace(local_results_line, local_results_line + "\n          'target': foo#1", 1)),
                "qualify step 'Report' must use results-dir instead of target",
            ),
            (
                "qualify report uses wrong results-dir",
                _assemble(h=head.replace(local_results_line, "          results-dir: ${{ runner.temp }}/livingproof-results", 1)),
                "qualify step 'Report' must pass 'results-dir: ${{ steps.results.outputs.stage-dir }}'",
            ),
            (
                "qualify report comment spoof",
                _assemble(h=head.replace(local_results_line, "          # results-dir: ${{ steps.results.outputs.stage-dir }}", 1)),
                "qualify step 'Report' must pass 'results-dir: ${{ steps.results.outputs.stage-dir }}'",
            ),
            (
                "qualify duplicate report step",
                _assemble(
                    h=head.replace(
                        "      - name: Report\n",
                        "      - name: Report\n        with:\n          target: foo#1\n      - name: Report\n",
                        1,
                    )
                ),
                "qualify job repeats step name 'Report'",
            ),
            (
                "qualify save results missing id results",
                _assemble(h=head.replace("      - name: Save results\n        id: results\n", "      - name: Save results\n", 1)),
                "qualify step 'Save results' must set id: results",
            ),
            (
                "observe report uses target",
                _assemble(o=observe_body.replace(local_results_line, api_target_line, 1)),
                "observe step 'Report' must use results-dir instead of target",
            ),
            (
                "observe-gazebo report uses target",
                _assemble(g=gazebo_body.replace(local_results_line, api_target_line, 1)),
                "observe-gazebo step 'Report' must use results-dir instead of target",
            ),
            (
                "missing prepare-gazebo-wheel job",
                _assemble(include_prep=False),
                "must define a prepare-gazebo-wheel job",
            ),
            (
                "prepare-gazebo-wheel missing needs plan",
                _assemble(p=prep_body.replace("    needs: plan\n", "", 1)),
                "prepare-gazebo-wheel job must declare needs: plan",
            ),
            (
                "prepare-gazebo-wheel missing baseline guard",
                _assemble(p=prep_body.replace("needs.plan.outputs.label == 'baseline'", "true", 1)),
                "prepare-gazebo-wheel job must run only on baseline runs with Gazebo observations",
            ),
            (
                "prepare-gazebo-wheel missing gazebo-observations guard",
                _assemble(p=prep_body.replace("needs.plan.outputs.gazebo-observations != '[]'", "true", 1)),
                "prepare-gazebo-wheel job must run only on baseline runs with Gazebo observations",
            ),
            (
                "prepare-gazebo-wheel uses OR in if guard",
                _assemble(p=prep_body.replace("&&", "||", 1)),
                "prepare-gazebo-wheel job must not use '||' or 'always()' in its if guard",
            ),
            (
                "prepare-gazebo-wheel uses always() in if guard",
                _assemble(p=prep_body.replace("    if: ${{ ", "    if: ${{ always() && ", 1)),
                "prepare-gazebo-wheel job must not use '||' or 'always()' in its if guard",
            ),
            (
                "prepare-gazebo-wheel missing job output",
                _assemble(p=prep_body.replace("      artifact-name: ${{ steps.wheel.outputs.artifact-name }}\n", "", 1)),
                "must expose outputs.artifact-name from steps.wheel.outputs.artifact-name",
            ),
            (
                "prepare-gazebo-wheel missing gh release download",
                _assemble(p=prep_body.replace("gh release download", "true", 1)),
                "must download the released Gazebo wheel once with gh release download",
            ),
            (
                "prepare-gazebo-wheel missing sha256",
                _assemble(p=prep_body.replace("GAZEBO_SIM_WHEEL_SHA256", "UNUSED")),
                "prepare-gazebo-wheel job must verify the released Gazebo wheel against GAZEBO_SIM_WHEEL_SHA256",
            ),
            (
                "prepare-gazebo-wheel missing upload-artifact",
                _assemble(p=prep_body.replace("actions/upload-artifact@", "actions/unused@")),
                "prepare-gazebo-wheel job must share the verified wheel via actions/upload-artifact",
            ),
            (
                "prepare-gazebo-wheel wrong upload artifact name",
                _assemble(
                    p=prep_body.replace(
                        "          name: ${{ steps.wheel.outputs.artifact-name }}",
                        "          name: other-wheel",
                        1,
                    )
                ),
                "must upload the wheel under steps.wheel.outputs.artifact-name",
            ),
            (
                "observe-gazebo missing prepare-gazebo-wheel dependency",
                _assemble(g=gazebo_body.replace("needs: [plan, prepare-gazebo-wheel]", "needs: plan", 1)),
                "observe-gazebo job must declare needs: [plan, prepare-gazebo-wheel]",
            ),
            (
                "observe-gazebo calls gh release download",
                _assemble(g=gazebo_body.replace("Download prepared livingproof-sim-gazebo wheel", "Download prepared\n        run: gh release download")),
                "instead of calling gh release download per matrix job",
            ),
            (
                "observe-gazebo calls gh release download with extra spaces",
                _assemble(g=gazebo_body.replace("Download prepared livingproof-sim-gazebo wheel", "Download prepared\n        run: gh  release  download")),
                "instead of calling gh release download per matrix job",
            ),
            (
                "observe-gazebo missing download-artifact",
                _assemble(g=gazebo_body.replace("actions/download-artifact@", "actions/unused@")),
                "must download the shared Gazebo wheel via actions/download-artifact",
            ),
            (
                "observe-gazebo wrong download artifact name",
                _assemble(
                    g=gazebo_body.replace(
                        "name: ${{ needs.prepare-gazebo-wheel.outputs.artifact-name }}",
                        "name: qualification-gazebo-wheel-${{ github.run_id }}-${{ github.run_attempt }}",
                        1,
                    )
                ),
                "must download needs.prepare-gazebo-wheel.outputs.artifact-name",
            ),
            (
                "observe-gazebo verifies before downloading",
                _assemble(
                    g=gazebo_body.split("      - name: Download prepared livingproof-sim-gazebo wheel\n", 1)[0]
                    + "      - name: Verify prepared livingproof-sim-gazebo wheel\n"
                    + gazebo_body.split("      - name: Verify prepared livingproof-sim-gazebo wheel\n", 1)[1].split("      - name: Pull the selected livingproof-gazebo image\n", 1)[0]
                    + "      - name: Download prepared livingproof-sim-gazebo wheel\n"
                    + gazebo_body.split("      - name: Download prepared livingproof-sim-gazebo wheel\n", 1)[1].split("      - name: Verify prepared livingproof-sim-gazebo wheel\n", 1)[0]
                    + "      - name: Pull the selected livingproof-gazebo image\n"
                    + gazebo_body.split("      - name: Pull the selected livingproof-gazebo image\n", 1)[1]
                ),
                "observe-gazebo job must download the prepared wheel before verifying it",
            ),
        ):
            with self.subTest(label=label):
                workflow.write_text(mutated, encoding="utf-8")
                self._assert_error(expected)

        with self.subTest(label="commented gh release download in observe-gazebo is allowed"):
            workflow.write_text(
                _assemble(g=gazebo_body + "      # gh release download is only in prepare-gazebo-wheel\n"),
                encoding="utf-8",
            )
            self.assertEqual(repo_check.check_matrix(self.root), [])

        with self.subTest(label="commented target in qualify report is allowed"):
            workflow.write_text(
                _assemble(h=head.replace(local_results_line, "          # target: old#1\n" + local_results_line, 1)),
                encoding="utf-8",
            )
            self.assertEqual(repo_check.check_matrix(self.root), [])
        workflow.write_text(original_qualify, encoding="utf-8")

        for label, mutated, expected in (
            (
                "verify smoke report uses target",
                original_verify.replace(local_results_line, api_target_line, 1),
                "smoke step 'Assemble and upload smoke report' must use results-dir instead of target",
            ),
            (
                "verify smoke missing report step",
                original_verify.replace("      - name: Assemble and upload smoke report\n", "      - name: Other step\n", 1),
                "smoke job is missing step 'Assemble and upload smoke report'",
            ),
            (
                "verify smoke missing results-dir",
                original_verify.replace(local_results_line + "\n", "", 1),
                "smoke step 'Assemble and upload smoke report' must pass 'results-dir: ${{ steps.results.outputs.stage-dir }}'",
            ),
            (
                "verify smoke missing id results",
                original_verify.replace("      - name: Save verification results artifact\n        id: results\n", "      - name: Save verification results artifact\n", 1),
                "smoke step 'Save verification results artifact' must set id: results",
            ),
        ):
            with self.subTest(label=label):
                verify_workflow.write_text(mutated, encoding="utf-8")
                self._assert_error(expected)
        verify_workflow.write_text(original_verify, encoding="utf-8")

    def test_invalid_top_level_evaluators_does_not_cascade_to_every_entry(self) -> None:
        matrix = self._matrix()
        matrix["evaluators"] = []
        self._write_matrix(matrix)
        errors = repo_check.check_matrix(self.root)
        self.assertEqual(len(errors), 1, errors)
        self.assertIn("must be a non-empty list of distribution names", errors[0])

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
        (self.root / "qualification/configs/mock-mock.json").unlink()
        self._assert_error("must be an existing file under qualification/configs/")

    def test_rejects_config_robot_that_does_not_match_matrix(self) -> None:
        path, config = self._write_file_combo_config()
        config["trial"]["robot"] = "unitree-go1@1.0.0"
        path.write_text(json.dumps(config), encoding="utf-8")
        self._assert_error("trial.robot must be 'unitree-g1@<version>'")

    def test_rejects_config_reference_without_version(self) -> None:
        path, config = self._write_file_combo_config()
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

    def test_accepts_file_based_real_combo_config(self) -> None:
        self._write_file_combo_config()
        self.assertEqual(repo_check.check_matrix(self.root), [])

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
