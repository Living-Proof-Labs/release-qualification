# SPDX-License-Identifier: Apache-2.0
"""Tests for tools/qualify.py: candidate overlay, evidence and the last passing set."""

from __future__ import annotations

import contextlib
import io
import hashlib
import json
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import check as repo_check  # noqa: E402
import qualify  # noqa: E402

WHEEL = "livingproof_evaluator_scenario-2.2.6-py3-none-any.whl"
DIGEST = "496fc32cf36b23685329605e88188092e9b8457fecb3d7ff2ff252ed5b9eb812"
BASE_VERIFIER = "20.8.0"
BASE_PACKAGES = "livingproof-evaluator-run=3.1.14 livingproof-evaluator-scenario=2.2.7"
RUNTIME = "ghcr.io/living-proof-labs/livingproof:17.1.1@sha256:" + "7" * 64
COMMIT = "a" * 40
RUN_URL = "https://github.com/Living-Proof-Labs/release-qualification/actions/runs/123"


def candidate_doc(**changes: object) -> dict:
    doc = {
        "format": qualify.CANDIDATE_FORMAT,
        "package": "livingproof-evaluator-scenario",
        "version": "2.2.6",
        "wheel": {"filename": WHEEL, "sha256": DIGEST},
        "reason": "Fix for the start-place check.",
    }
    doc.update(changes)
    return doc


def pypi_release(filename: str = WHEEL, digest: str = DIGEST, yanked: bool = False) -> bytes:
    return json.dumps({"urls": [
        {"filename": filename, "digests": {"sha256": digest}, "yanked": yanked},
        {"filename": "livingproof_evaluator_scenario-2.2.6.tar.gz", "digests": {"sha256": "1" * 64}},
    ]}).encode()


def run_json(combo_id: str, verdict: str = "PASS", commit: str = COMMIT, digest: str = "sha256:" + "7" * 64,
             url: str = RUN_URL) -> dict:
    return {
        "id": f"run-{combo_id}",
        "verdict": verdict,
        "provenance": {
            "verifier_version": BASE_VERIFIER,
            "config_sha256": "c" * 64,
            "commit": commit,
            "ci_run_url": url,
            "image": {"ref": f"ghcr.io/living-proof-labs/livingproof:17.1.1@{digest}", "digest": digest},
            "simulator": {"name": "mock", "version": "5.1.11"},
        },
        "evaluators": [{"id": "mock-evaluator-pass", "version": "0.0.0", "verdict": verdict, "title": "x"}],
    }


class RepositoryCopy(unittest.TestCase):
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

    def write_candidate(self, doc: object) -> None:
        (self.root / qualify.CANDIDATE_PATH).write_text(json.dumps(doc), encoding="utf-8")

    def combinations(self) -> list[dict]:
        return qualify.load_combinations(self.root)

    def obs_config_file(self) -> Path:
        path = self.root / "resolved-obs-config.json"
        path.write_text(
            json.dumps(
                {
                    "format": "livingproof-verifier-config/2.0.0",
                    "trial": {
                        "name": "g1-mujoco-walk-corner-left",
                        "robot": "unitree-g1@5.2.1",
                        "sim": "mujoco@9.3.14",
                        "configuration": "playground",
                        "scenario": "walk-corner-left@0.3.0",
                        "world": {"id": "hallway-corner", "version": "0.3.0"},
                        "duration_s": 27,
                        "command": {"velocity_command": [0.5, 0, 0]},
                    },
                    "evaluators": [
                        {"package": "livingproof-evaluator-run", "version": "3.1.28"},
                        {"package": "livingproof-evaluator-scenario", "version": "2.5.3"},
                {"package": "livingproof-evaluator-health", "version": "2.1.3"},
                    ],
                }
            ),
            encoding="utf-8",
        )
        return path


class CandidateValidationTests(unittest.TestCase):
    def test_valid_candidate(self) -> None:
        self.assertEqual(qualify.validate_candidate(candidate_doc()), [])

    def test_rejects_more_than_one_candidate(self) -> None:
        for doc in ([candidate_doc(), candidate_doc()], candidate_doc(packages=["a=1"])):
            with self.subTest(doc=type(doc).__name__):
                errors = qualify.validate_candidate(doc)
                self.assertTrue(any("exactly one candidate" in e for e in errors), errors)

    def test_rejects_ranges_prefixes_and_urls(self) -> None:
        for version in (">=2.2.6", "v2.2.6", "2.*", ""):
            with self.subTest(version=version):
                errors = qualify.validate_candidate(candidate_doc(version=version))
                self.assertTrue(any("one exact released version" in e for e in errors), errors)
        errors = qualify.validate_candidate(candidate_doc(package="git+https://example.com/x"))
        self.assertTrue(any("distribution name" in e for e in errors), errors)

    def test_rejects_wheel_for_another_package_or_version(self) -> None:
        errors = qualify.validate_candidate(candidate_doc(version="2.2.7"))
        self.assertTrue(any("is not livingproof-evaluator-scenario 2.2.7" in e for e in errors), errors)

    def test_rejects_bad_digest_missing_reason_and_unknown_field(self) -> None:
        errors = qualify.validate_candidate(
            candidate_doc(wheel={"filename": WHEEL, "sha256": "ABC"}, reason=" ", extra=1)
        )
        joined = " ".join(errors)
        self.assertIn("wheel.sha256", joined)
        self.assertIn("reason must say why", joined)
        self.assertIn("unknown field(s) ['extra']", joined)

    def test_rejects_sdist_as_wheel(self) -> None:
        errors = qualify.validate_candidate(
            candidate_doc(wheel={"filename": "livingproof_evaluator_scenario-2.2.6.tar.gz", "sha256": DIGEST})
        )
        self.assertTrue(any("must be a wheel file name" in e for e in errors), errors)


class OverlayTests(unittest.TestCase):
    def test_baseline_is_unchanged(self) -> None:
        self.assertEqual(
            qualify.overlay(BASE_VERIFIER, BASE_PACKAGES, None),
            (BASE_VERIFIER, BASE_PACKAGES.split()),
        )

    def test_candidate_replaces_a_baseline_package(self) -> None:
        version, specs = qualify.overlay(BASE_VERIFIER, BASE_PACKAGES, candidate_doc())
        self.assertEqual(version, BASE_VERIFIER)
        self.assertEqual(specs, ["livingproof-evaluator-run=3.1.14", "livingproof-evaluator-scenario=2.2.6"])

    def test_candidate_is_appended_when_not_in_the_baseline(self) -> None:
        doc = candidate_doc(package="livingproof-sim-mujoco", version="9.3.8",
                            wheel={"filename": "livingproof_sim_mujoco-9.3.8-py3-none-any.whl", "sha256": DIGEST})
        _, specs = qualify.overlay(BASE_VERIFIER, BASE_PACKAGES, doc)
        self.assertEqual(specs[-1], "livingproof-sim-mujoco=9.3.8")
        self.assertEqual(len(specs), 3)

    def test_verifier_candidate_sets_the_verifier_version(self) -> None:
        doc = candidate_doc(package="livingproof_verifier", version="20.9.0",
                            wheel={"filename": "livingproof_verifier-20.9.0-py3-none-any.whl", "sha256": DIGEST})
        self.assertEqual(qualify.overlay(BASE_VERIFIER, BASE_PACKAGES, doc), ("20.9.0", BASE_PACKAGES.split()))

    def test_rejects_candidate_equal_to_baseline(self) -> None:
        doc = candidate_doc(version="2.2.7", wheel={"filename": WHEEL.replace("2.2.6", "2.2.7"), "sha256": DIGEST})
        with self.assertRaisesRegex(qualify.QualifyError, "already in the baseline packages"):
            qualify.overlay(BASE_VERIFIER, BASE_PACKAGES, doc)

    def test_rejects_bad_or_duplicate_baseline_specs(self) -> None:
        for packages in ("livingproof-evaluator-run>=3.1.14", "a=1 A=2", "livingproof-evaluator-run==3.1.14"):
            with self.subTest(packages=packages), self.assertRaises(qualify.QualifyError):
                qualify.overlay(BASE_VERIFIER, packages, None)


class PypiVerificationTests(unittest.TestCase):
    def test_accepts_matching_wheel(self) -> None:
        qualify.verify_candidate_on_pypi(candidate_doc(), lambda url: pypi_release())

    def test_reads_the_exact_release_url(self) -> None:
        seen: list[str] = []
        qualify.verify_candidate_on_pypi(candidate_doc(), lambda url: seen.append(url) or pypi_release())
        self.assertEqual(seen, ["https://pypi.org/pypi/livingproof-evaluator-scenario/2.2.6/json"])

    def test_rejects_digest_mismatch(self) -> None:
        with self.assertRaisesRegex(qualify.QualifyError, "PyPI lists sha256"):
            qualify.verify_candidate_on_pypi(candidate_doc(), lambda url: pypi_release(digest="0" * 64))

    def test_rejects_missing_wheel_and_yanked_wheel(self) -> None:
        with self.assertRaisesRegex(qualify.QualifyError, "has no file"):
            qualify.verify_candidate_on_pypi(candidate_doc(), lambda url: pypi_release(filename="other.whl"))
        with self.assertRaisesRegex(qualify.QualifyError, "yanked"):
            qualify.verify_candidate_on_pypi(candidate_doc(), lambda url: pypi_release(yanked=True))

    def test_unpublished_candidate_explains_the_gap(self) -> None:
        def fail(url: str) -> bytes:
            raise OSError("HTTP Error 404")

        with self.assertRaisesRegex(qualify.QualifyError, "only installs released PyPI wheels"):
            qualify.verify_candidate_on_pypi(candidate_doc(), fail)


class PlanTests(RepositoryCopy):
    def test_baseline_plan(self) -> None:
        outputs = qualify.plan(self.root, "workflow_dispatch", BASE_VERIFIER, BASE_PACKAGES,
                               fetch=lambda url: self.fail("baseline must not call PyPI"))
        expected_default, expected_gazebo = qualify.split_observations(qualify.load_observations(self.root))
        self.assertEqual(outputs["label"], "baseline")
        self.assertEqual(outputs["candidate"], "")
        self.assertEqual(outputs["candidate-wheel"], "")
        self.assertEqual(outputs["packages"], BASE_PACKAGES)
        self.assertEqual(json.loads(outputs["combinations"]), self.combinations())
        self.assertEqual(json.loads(outputs["observations"]), expected_default)
        self.assertEqual(json.loads(outputs["gazebo-observations"]), expected_gazebo)
        self.assertEqual(len(expected_default), 57)
        self.assertEqual(len(expected_gazebo), 60)
        self.assertTrue(all(o["sim"] != "gazebo" for o in expected_default))
        self.assertTrue(all(o["sim"] == "gazebo" for o in expected_gazebo))
        self.assertNotIn("\n", outputs["combinations"])
        self.assertNotIn("\n", outputs["observations"])
        self.assertNotIn("\n", outputs["gazebo-observations"])

    def test_candidate_plan_on_pull_request(self) -> None:
        self.write_candidate(candidate_doc())
        outputs = qualify.plan(self.root, "pull_request", BASE_VERIFIER, BASE_PACKAGES, fetch=lambda url: pypi_release())
        self.assertEqual(outputs["label"], "candidate")
        self.assertEqual(outputs["candidate"], "livingproof-evaluator-scenario=2.2.6")
        self.assertEqual(outputs["candidate-wheel"], f"{WHEEL}@sha256:{DIGEST}")
        self.assertEqual(outputs["packages"], "livingproof-evaluator-run=3.1.14 livingproof-evaluator-scenario=2.2.6")

    def test_candidate_refused_outside_a_pull_request(self) -> None:
        self.write_candidate(candidate_doc())
        for event in ("workflow_dispatch", "push", "merge_group", ""):
            with self.subTest(event=event), self.assertRaisesRegex(qualify.QualifyError, "only on a pull request"):
                qualify.plan(self.root, event, BASE_VERIFIER, BASE_PACKAGES, fetch=lambda url: pypi_release())

    def test_invalid_candidate_refused(self) -> None:
        self.write_candidate([candidate_doc(), candidate_doc()])
        with self.assertRaisesRegex(qualify.QualifyError, "exactly one candidate"):
            qualify.plan(self.root, "pull_request", BASE_VERIFIER, BASE_PACKAGES, fetch=lambda url: pypi_release())

    def test_cli_prints_github_outputs_and_fails_clearly(self) -> None:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = qualify.main(["--root", str(self.root), "plan", "--event", "workflow_dispatch",
                                 "--verifier-version", BASE_VERIFIER, "--packages", BASE_PACKAGES])
        self.assertEqual(code, 0)
        keys = [line.split("=", 1)[0] for line in out.getvalue().splitlines()]
        self.assertEqual(
            keys,
            [
                "combinations",
                "observations",
                "gazebo-observations",
                "label",
                "candidate",
                "candidate-wheel",
                "verifier-version",
                "packages",
            ],
        )
        self.write_candidate(candidate_doc())
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            code = qualify.main(["--root", str(self.root), "plan", "--event", "push"])
        self.assertEqual(code, 2)
        self.assertIn("qualify plan:", err.getvalue())


class CheckCandidateTests(RepositoryCopy):
    def test_no_candidate_is_fine(self) -> None:
        self.assertEqual(repo_check.check_candidate(self.root, "merge_group"), [])

    def test_valid_candidate_passes_on_pull_request(self) -> None:
        self.write_candidate(candidate_doc())
        self.assertEqual(repo_check.check_candidate(self.root, "pull_request"), [])
        self.assertEqual(repo_check.check_repository(self.root, "pull_request"), [])

    def test_candidate_never_lands_on_main(self) -> None:
        self.write_candidate(candidate_doc())
        for event in ("merge_group", "push"):
            with self.subTest(event=event):
                errors = repo_check.check_repository(self.root, event)
                self.assertTrue(any("remove the file before merging" in e for e in errors), errors)

    def test_invalid_candidate_fails_check(self) -> None:
        self.write_candidate(candidate_doc(version="v2.2.6"))
        errors = repo_check.check_candidate(self.root, "pull_request")
        self.assertTrue(errors)
        (self.root / qualify.CANDIDATE_PATH).write_text("{", encoding="utf-8")
        self.assertTrue(any("not valid JSON" in e for e in repo_check.check_candidate(self.root, None)))


class EvidenceAndRecordTests(RepositoryCopy):
    WORKFLOW = (
        "      - uses: actions/checkout@" + "1" * 40 + " # v4.4.0\n"
        "      - uses: actions/checkout@" + "1" * 40 + " # v4.4.0\n"
        "        uses: Living-Proof-Labs/verify-action@" + "2" * 40 + " # v1.8.0\n"
        "      - uses: ./local\n"
    )

    def evidence(self, label: str = "baseline", candidate: str = "", **run_changes: object) -> list[dict]:
        items = []
        for combo in self.combinations():
            run = run_json(combo["id"], **run_changes)
            items.append(qualify.build_evidence(run, combo, label, candidate, "", BASE_VERIFIER, BASE_PACKAGES))
        return items

    def record(self, evidence: list[dict]) -> dict:
        return qualify.build_record(self.root, evidence, self.WORKFLOW, RUNTIME, COMMIT, "123", RUN_URL)

    def test_evidence_captures_provenance(self) -> None:
        combo = self.combinations()[0]
        item = qualify.build_evidence(run_json(combo["id"]), combo, "baseline", "", "", BASE_VERIFIER, BASE_PACKAGES)
        self.assertEqual(item["combination"]["id"], combo["id"])
        self.assertEqual(item["run"]["image"]["digest"], "sha256:" + "7" * 64)
        self.assertEqual(item["run"]["evaluators"], [{"id": "mock-evaluator-pass", "version": "0.0.0", "verdict": "PASS"}])
        self.assertIsNone(item["candidate"])
        self.assertEqual(item["requested"]["packages"], BASE_PACKAGES.split())

    def test_evidence_refuses_incomplete_run_and_bad_label(self) -> None:
        combo = self.combinations()[0]
        run = run_json(combo["id"])
        del run["provenance"]["image"]
        with self.assertRaisesRegex(qualify.QualifyError, "run.json has no provenance.image.ref"):
            qualify.build_evidence(run, combo, "baseline", "", "", BASE_VERIFIER, BASE_PACKAGES)
        with self.assertRaisesRegex(qualify.QualifyError, "candidate label needs"):
            qualify.build_evidence(run_json(combo["id"]), combo, "candidate", "", "", BASE_VERIFIER, BASE_PACKAGES)
        with self.assertRaisesRegex(qualify.QualifyError, "baseline label must not"):
            qualify.build_evidence(run_json(combo["id"]), combo, "baseline", "x=1", "", BASE_VERIFIER, BASE_PACKAGES)

    def test_record_from_a_green_baseline(self) -> None:
        record = self.record(self.evidence())
        self.assertEqual(qualify.validate_record(record), [])
        self.assertEqual(record["commit"], COMMIT)
        self.assertEqual(record["run"], {"id": "123", "url": RUN_URL})
        self.assertEqual(record["image"]["digest"], "sha256:" + "7" * 64)
        self.assertEqual(record["verifier_version"], BASE_VERIFIER)
        self.assertEqual(record["packages"], BASE_PACKAGES.split())
        self.assertEqual([pin["tag"] for pin in record["actions"]], ["v1.8.0", "v4.4.0"])
        self.assertEqual([combo["id"] for combo in record["combinations"]], [c["id"] for c in self.combinations()])
        self.assertNotIn("candidate", record)

    def test_record_refuses_a_candidate_run(self) -> None:
        with self.assertRaisesRegex(qualify.QualifyError, "never recorded as the last passing set"):
            self.record(self.evidence(label="candidate", candidate="livingproof-evaluator-scenario=2.2.6"))

    def test_record_refuses_red_or_partial_runs(self) -> None:
        with self.assertRaisesRegex(qualify.QualifyError, "only an all-PASS run is recorded"):
            self.record(self.evidence(verdict="FAIL"))
        with self.assertRaisesRegex(qualify.QualifyError, "missing"):
            self.record(self.evidence()[:1])
        with self.assertRaisesRegex(qualify.QualifyError, "more than once"):
            items = self.evidence()
            self.record(items + items[:1])

    def test_record_refuses_mismatched_provenance(self) -> None:
        cases = (
            ({"commit": "b" * 40}, "ran at"),
            ({"url": RUN_URL.replace("123", "9")}, "belongs to"),
            ({"digest": "sha256:" + "8" * 64}, "ran in"),
        )
        for changes, message in cases:
            with self.subTest(message=message), self.assertRaisesRegex(qualify.QualifyError, message):
                self.record(self.evidence(**changes))
        with self.assertRaisesRegex(qualify.QualifyError, "pinned by digest"):
            qualify.build_record(self.root, self.evidence(), self.WORKFLOW, "ghcr.io/x:1", COMMIT, "123", RUN_URL)

    def test_record_refuses_mixed_versions(self) -> None:
        items = self.evidence()
        items[0]["requested"]["packages"] = ["livingproof-evaluator-run=3.1.8"]
        with self.assertRaisesRegex(qualify.QualifyError, "different verifier or package versions"):
            self.record(items)

    def test_baseline_without_overrides_records_the_verifier_the_runs_report(self) -> None:
        items = []
        for combo in self.combinations():
            run = run_json(combo["id"])
            run["provenance"]["verifier_version"] = "20.9.3"
            items.append(qualify.build_evidence(run, combo, "baseline", "", "", "", ""))
        record = self.record(items)
        self.assertEqual(record["verifier_version"], "20.9.3")
        self.assertEqual(record["packages"], [])
        self.assertEqual(qualify.validate_record(record), [])

    def test_record_refuses_a_verifier_that_differs_from_the_override(self) -> None:
        items = self.evidence()
        for item in items:
            item["run"]["verifier_version"] = "20.9.0"
        with self.assertRaisesRegex(qualify.QualifyError, "was requested, but the runs report 20.9.0"):
            self.record(items)

    def test_record_refuses_mixed_verifier_versions(self) -> None:
        items = []
        for index, combo in enumerate(self.combinations()):
            run = run_json(combo["id"])
            run["provenance"]["verifier_version"] = f"20.9.{index}"
            items.append(qualify.build_evidence(run, combo, "baseline", "", "", "", ""))
        with self.assertRaisesRegex(qualify.QualifyError, "different verifier versions"):
            self.record(items)

    def test_plan_without_overrides_is_empty(self) -> None:
        outputs = qualify.plan(self.root, "workflow_dispatch", "", "", fetch=lambda url: self.fail("no PyPI"))
        self.assertEqual((outputs["verifier-version"], outputs["packages"], outputs["label"]), ("", "", "baseline"))

    def test_cli_evidence_and_record_round_trip(self) -> None:
        evidence_dir = self.root / "evidence"
        for combo in self.combinations():
            run_path = self.root / f"{combo['id']}-run.json"
            run = run_json(combo["id"])
            files = qualify.catalog_files(self.root, combo)
            if files is not None:
                private_dir = self.root / "private-run"
                private_dir.mkdir()
                run_path = private_dir / "run.json"
                config = json.loads((self.root / combo["config"]).read_text(encoding="utf-8"))
                trial = config["trial"]
                scenario_id, scenario_version = trial["scenario"].rsplit("@", 1)
                for kind, name, ident, version in (
                    ("scenarios", "scenario", scenario_id, scenario_version),
                    ("worlds", "world", trial["world"]["id"], trial["world"]["version"]),
                ):
                    data = files[kind].read_bytes()
                    dest = private_dir / name / files[kind].name
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    dest.write_bytes(data)
                    run[name] = {"id": ident, "version": version, "sha256": hashlib.sha256(data).hexdigest()}
                run["evaluators"] = [
                    {"id": "livingproof-scenario", "version": "2.8.4", "verdict": "PASS"},
                    *[e for e in run.get("evaluators", []) if e.get("id") != "livingproof-scenario"],
                ]
            run_path.write_text(json.dumps(run), encoding="utf-8")
            code = qualify.main(["--root", str(self.root), "evidence", "--run-json", str(run_path),
                                 "--combination", json.dumps(combo), "--label", "baseline",
                                 "--verifier-version", BASE_VERIFIER, "--packages", BASE_PACKAGES,
                                 "--out", str(evidence_dir / f"{combo['id']}.json")])
            self.assertEqual(code, 0)
        out = self.root / qualify.LAST_PASSING_PATH
        code = qualify.main(["--root", str(self.root), "record", "--evidence-dir", str(evidence_dir),
                             "--runtime", RUNTIME, "--commit", COMMIT, "--run-id", "123",
                             "--run-url", RUN_URL, "--out", str(out)])
        self.assertEqual(code, 0)
        record = json.loads(out.read_text(encoding="utf-8"))
        tags = {pin["action"]: pin["tag"] for pin in record["actions"]}
        self.assertEqual(tags["Living-Proof-Labs/verify-action"], "v2.0.29")
        self.assertEqual(tags["actions/download-artifact"], "v8.0.2")
        self.assertEqual(repo_check.check_last_passing(self.root), [])
        self.assertEqual(repo_check.check_repository(self.root), [])

    def test_cli_record_without_evidence_fails_clearly(self) -> None:
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = qualify.main(["--root", str(self.root), "record", "--evidence-dir", str(self.root / "none"),
                                 "--runtime", RUNTIME, "--commit", COMMIT, "--run-id", "1",
                                 "--run-url", RUN_URL, "--out", str(self.root / "x.json")])
        self.assertEqual(code, 2)
        self.assertIn("No evidence files", err.getvalue())


class CheckLastPassingTests(RepositoryCopy):
    def valid_record(self) -> dict:
        return {
            "format": qualify.RECORD_FORMAT,
            "commit": COMMIT,
            "run": {"id": "123", "url": RUN_URL},
            "image": {"ref": RUNTIME, "digest": "sha256:" + "7" * 64},
            "verifier_version": BASE_VERIFIER,
            "packages": BASE_PACKAGES.split(),
            "actions": [{"action": "Living-Proof-Labs/verify-action", "sha": "2" * 40, "tag": "v1.8.0"}],
            "combinations": [{"id": "mock-mock", "verdict": "PASS", "run_id": "r1"}],
        }

    def write(self, record: dict) -> list[str]:
        (self.root / qualify.LAST_PASSING_PATH).write_text(json.dumps(record), encoding="utf-8")
        return repo_check.check_last_passing(self.root)

    def test_absent_record_is_fine(self) -> None:
        self.assertEqual(repo_check.check_last_passing(self.root), [])

    def test_valid_record_passes(self) -> None:
        self.assertEqual(self.write(self.valid_record()), [])

    def test_rejects_each_broken_field(self) -> None:
        cases = {
            "commit": ("abc", "commit must be the full"),
            "verifier_version": ("", "exact verifier version the runs report"),
            "run": ({"id": "124", "url": RUN_URL}, "run must give"),
            "image": ({"ref": "ghcr.io/x:1", "digest": "sha256:" + "7" * 64}, "digest-pinned ref"),
            "packages": (["livingproof-evaluator-run>=3"], "packages:"),
            "actions": ([{"action": "a", "sha": "short", "tag": "v1"}], "actions must list"),
            "combinations": ([{"id": "mock-mock", "verdict": "FAIL", "run_id": "r1"}], "must have verdict PASS"),
            "candidate": ({"spec": "x=1"}, "never part of the last passing set"),
        }
        for field, (value, message) in cases.items():
            with self.subTest(field=field):
                record = self.valid_record()
                record[field] = value
                errors = self.write(record)
                self.assertTrue(any(message in e for e in errors), errors)

    def test_check_repository_reports_a_broken_record(self) -> None:
        record = self.valid_record()
        record["format"] = "other"
        self.write(record)
        errors = repo_check.check_repository(self.root)
        self.assertTrue(any("release-qualification-last-passing/1" in e for e in errors), errors)

    def test_accepts_gitlab_pipeline_and_job_urls(self) -> None:
        cases = (
            ("456", "https://gitlab.com/living-proof-labs/verification-report-template/-/pipelines/456"),
            ("789", "https://gitlab.com/living-proof-labs/sub/verification-report-template/-/jobs/789"),
            ("42", "https://gitlab.example.com/team/robot-ci/-/pipelines/42"),
        )
        for run_id, url in cases:
            with self.subTest(url=url):
                record = self.valid_record()
                record["run"] = {"id": run_id, "url": url}
                self.assertEqual(self.write(record), [])

    def test_rejects_unrelated_or_malformed_run_urls(self) -> None:
        bad_urls = (
            "https://example.com/run/123",
            "http://gitlab.com/living-proof-labs/repo/-/pipelines/123",
            "https://github.com/living-proof-labs/repo/-/pipelines/123",
            "https://gitlab.com/single-segment/-/pipelines/123",
            "https://gitlab.com/group/project/-/pipelines/abc",
            "https://gitlab.com/group/project/-/pipelines/123?ref=main",
            "https://gitlab.com/group/project/-/builds/123",
        )
        for url in bad_urls:
            with self.subTest(url=url):
                record = self.valid_record()
                record["run"] = {"id": "123", "url": url}
                errors = self.write(record)
                self.assertTrue(any("run must give" in e for e in errors), errors)


class CiRunUrlTests(RepositoryCopy):
    def test_parse_ci_run_url_supported_and_rejected_urls(self) -> None:
        self.assertEqual(
            qualify.parse_ci_run_url(RUN_URL),
            ("github", "github.com", "123"),
        )
        self.assertEqual(
            qualify.parse_ci_run_url("https://gitlab.com/living-proof-labs/verification-report-template/-/pipelines/456"),
            ("gitlab", "gitlab.com", "456"),
        )
        self.assertEqual(
            qualify.parse_ci_run_url("https://gitlab.com/living-proof-labs/nested/project/-/jobs/789"),
            ("gitlab", "gitlab.com", "789"),
        )
        self.assertEqual(
            qualify.parse_ci_run_url("https://gitlab.internal:8443/robotics/ci/-/jobs/99"),
            ("gitlab", "gitlab.internal:8443", "99"),
        )
        for bad in (
            "https://example.com/run/1",
            "http://gitlab.com/group/repo/-/pipelines/1",
            "https://github.com/group/repo/-/pipelines/1",
            "https://GitHub.com/group/repo/-/pipelines/1",
            "https://gitlab.com/onlyproject/-/jobs/1",
            "https://gitlab.com/group/repo/-/pipelines/notanint",
            "https://gitlab.com/group/repo/-/pipelines/1#frag",
            "https://gitlab.com/group/repo/-/pipelines/1\n",
            "https://gitlab.com/group/-/pipelines/1",
        ):
            with self.subTest(url=bad):
                self.assertIsNone(qualify.parse_ci_run_url(bad))

    def test_build_record_accepts_gitlab_run_urls_and_rejects_unrelated_urls(self) -> None:
        gitlab_pipeline = "https://gitlab.com/living-proof-labs/verification-report-template/-/pipelines/456"
        evidence = [
            qualify.build_evidence(
                run_json(combo["id"], url=gitlab_pipeline),
                combo,
                "baseline",
                "",
                "",
                BASE_VERIFIER,
                BASE_PACKAGES,
            )
            for combo in self.combinations()
        ]
        workflow_text = "      - uses: actions/checkout@" + "1" * 40 + " # v4.4.0\n"
        record = qualify.build_record(
            self.root, evidence, workflow_text, RUNTIME, COMMIT, "456", gitlab_pipeline
        )
        self.assertEqual(record["run"], {"id": "456", "url": gitlab_pipeline})
        self.assertEqual(qualify.validate_record(record), [])

        combo = self.combinations()[0]
        with self.assertRaisesRegex(
            qualify.QualifyError, "GitHub Actions run URL or a GitLab CI pipeline or job URL"
        ):
            qualify.build_evidence(
                run_json(combo["id"], url="https://example.com/run/1"),
                combo,
                "baseline",
                "",
                "",
                BASE_VERIFIER,
                BASE_PACKAGES,
            )


class ObservationTests(RepositoryCopy):
    def obs_combo(self) -> dict:
        return qualify.load_observations(self.root)[0]

    def obs_run(self, verdict: str = "FAIL", integrity: str = "PASS", scenario_verdict: str = "FAIL") -> dict:
        doc = run_json("g1-mujoco-walk-corner-left", verdict=verdict)
        doc["scenario"] = {"id": "walk-corner-left", "version": "0.3.0", "sha256": "1" * 64}
        doc["world"] = {"id": "hallway-corner", "version": "0.3.0", "sha256": "2" * 64}
        doc["evaluators"] = [
            {"id": "livingproof-run-integrity", "version": "3.1.26", "verdict": integrity},
            {"id": "livingproof-scenario", "version": "2.2.14", "verdict": scenario_verdict},
        ]
        return doc

    def test_accepts_measured_fail_or_pass_with_passing_integrity(self) -> None:
        combo = self.obs_combo()
        cfg = self.obs_config_file()
        for verdict in ("FAIL", "PASS"):
            with self.subTest(verdict=verdict):
                summary = qualify.check_observation(
                    self.root,
                    self.obs_run(verdict=verdict, integrity="PASS", scenario_verdict=verdict),
                    combo,
                    config_file=cfg,
                )
                self.assertEqual(summary["verdict"], verdict)
                self.assertEqual(summary["integrity_verdict"], "PASS")
                self.assertEqual(len(summary["evaluators"]), 2)

    def test_accepts_gitlab_pipeline_and_job_urls(self) -> None:
        combo = self.obs_combo()
        cfg = self.obs_config_file()
        for url in (
            "https://gitlab.com/living-proof-labs/verification-report-template/-/pipelines/456",
            "https://gitlab.com/living-proof-labs/sub/verification-report-template/-/jobs/789",
            "https://gitlab.example.com/team/robot-ci/-/jobs/42",
        ):
            with self.subTest(url=url):
                run = self.obs_run(verdict="PASS", integrity="PASS", scenario_verdict="PASS")
                run["provenance"]["ci_run_url"] = url
                summary = qualify.check_observation(
                    self.root, run, combo, config_file=cfg
                )
                self.assertEqual(summary["verdict"], "PASS")

    def test_rejects_observation_evidence_in_last_passing_record(self) -> None:
        combo = self.combinations()[0]
        obs_ev = qualify.build_evidence(
            run_json(combo["id"]), combo, "baseline", "", "", BASE_VERIFIER, BASE_PACKAGES, lane="observation"
        )
        self.assertEqual(obs_ev["lane"], "observation")
        items = [obs_ev] + [
            qualify.build_evidence(run_json(c["id"]), c, "baseline", "", "", BASE_VERIFIER, BASE_PACKAGES)
            for c in self.combinations()[1:]
        ]
        with self.assertRaisesRegex(qualify.QualifyError, "Observation evidence is never recorded"):
            qualify.build_record(
                self.root,
                items,
                "      - uses: actions/checkout@" + "1" * 40 + " # v4.4.0\n",
                RUNTIME,
                COMMIT,
                "123",
                RUN_URL,
            )

    def test_rejects_inconclusive_integrity_failure_missing_evaluator_and_bad_refs(self) -> None:
        combo = self.obs_combo()
        cases = []

        bad_verdict = self.obs_run(verdict="INCONCLUSIVE")
        cases.append((bad_verdict, "Observation verdict is 'INCONCLUSIVE'"))

        bad_integrity = self.obs_run(integrity="FAIL")
        cases.append((bad_integrity, "must report PASS"))

        missing_integrity = self.obs_run()
        missing_integrity["evaluators"] = [missing_integrity["evaluators"][1]]
        cases.append((missing_integrity, "found 'missing'"))

        only_integrity = self.obs_run()
        only_integrity["evaluators"] = [only_integrity["evaluators"][0]]
        cases.append((only_integrity, "at least one other evaluator"))

        bad_ev_verdict = self.obs_run(scenario_verdict="INCONCLUSIVE")
        cases.append((bad_ev_verdict, "recorded verdict 'INCONCLUSIVE'"))

        bad_scenario = self.obs_run()
        bad_scenario["scenario"]["id"] = "walk-hallway"
        cases.append((bad_scenario, "scenario.id is 'walk-hallway'"))

        bad_world = self.obs_run()
        bad_world["world"]["version"] = "0.2.0"
        cases.append((bad_world, "world.version is '0.2.0'"))

        bad_digest = self.obs_run()
        bad_digest["world"]["sha256"] = "not-a-digest"
        cases.append((bad_digest, "world.sha256 must be a 64-character"))

        missing_prov = self.obs_run()
        missing_prov["provenance"]["commit"] = ""
        cases.append((missing_prov, "provenance.commit must be a non-empty string"))

        bad_commit = self.obs_run()
        bad_commit["provenance"]["commit"] = "not-a-sha"
        cases.append((bad_commit, "40-character lowercase hex commit"))

        bad_url = self.obs_run()
        bad_url["provenance"]["ci_run_url"] = "https://example.com/run/1"
        cases.append((bad_url, "GitHub Actions run URL"))

        bad_img_digest = self.obs_run()
        bad_img_digest["provenance"]["image"]["digest"] = "sha256:bad"
        cases.append((bad_img_digest, "sha256:<64 hex>"))

        dup_eval = self.obs_run(verdict="FAIL", integrity="PASS", scenario_verdict="FAIL")
        dup_eval["evaluators"] = [
            {"id": "livingproof-run-integrity", "version": "3.1.26", "verdict": "FAIL"},
            {"id": "livingproof-run-integrity", "version": "3.1.26", "verdict": "PASS"},
            {"id": "livingproof-scenario", "version": "2.2.14", "verdict": "FAIL"},
        ]
        cases.append((dup_eval, "repeats evaluator id 'livingproof-run-integrity'"))

        inconsistent_pass = self.obs_run(verdict="PASS", integrity="PASS", scenario_verdict="FAIL")
        cases.append((inconsistent_pass, "expected 'FAIL'"))

        inconsistent_fail = self.obs_run(verdict="FAIL", integrity="PASS", scenario_verdict="PASS")
        cases.append((inconsistent_fail, "expected 'PASS'"))

        empty_evals = self.obs_run()
        empty_evals["evaluators"] = []
        cases.append((empty_evals, "at least one evaluator result"))

        none_eval = self.obs_run()
        none_eval["evaluators"][1]["verdict"] = "NONE"
        cases.append((none_eval, "recorded verdict 'NONE'"))

        missing_ev_ver = self.obs_run()
        missing_ev_ver["evaluators"][1]["version"] = ""
        cases.append((missing_ev_ver, "must record a non-empty version"))

        missing_ev_id = self.obs_run()
        missing_ev_id["evaluators"][1]["id"] = " "
        cases.append((missing_ev_id, "non-empty id"))

        missing_world = self.obs_run()
        del missing_world["world"]
        cases.append((missing_world, "has no world object"))

        missing_scen = self.obs_run()
        del missing_scen["scenario"]
        cases.append((missing_scen, "has no scenario object"))

        missing_scen_ver = self.obs_run()
        missing_scen_ver["scenario"]["version"] = ""
        cases.append((missing_scen_ver, "scenario.version must be a non-empty string"))

        cfg = self.obs_config_file()
        for doc, message in cases:
            with self.subTest(message=message), self.assertRaisesRegex(qualify.QualifyError, message):
                qualify.check_observation(self.root, doc, combo, config_file=cfg)

        with self.assertRaisesRegex(qualify.QualifyError, "packaged robot scenario ref"):
            qualify.check_observation(self.root, self.obs_run(), combo)
        with self.assertRaisesRegex(qualify.QualifyError, "Missing observation config"):
            qualify.check_observation(self.root, self.obs_run(), combo, config_file=self.root / "missing.json")
        with self.assertRaisesRegex(qualify.QualifyError, "Missing observation config"):
            qualify.check_observation(self.root, self.obs_run(), {"id": "x", "config": "qualification/configs/missing.json"})
        with self.assertRaisesRegex(qualify.QualifyError, "non-empty 'config' path"):
            qualify.check_observation(self.root, self.obs_run(), {"id": "x"})
        with self.assertRaisesRegex(qualify.QualifyError, "must be a JSON object"):
            qualify.check_observation(self.root, [], combo, config_file=cfg)


    def test_check_observation_accepts_advisory_health_without_changing_verdict(self) -> None:
        combo = self.obs_combo()
        cfg = self.obs_config_file()
        for expected in ("PASS", "FAIL"):
            doc = self.obs_run(verdict=expected, scenario_verdict=expected)
            doc["evaluators"].append(
                {"id": "livingproof-health", "version": "2.1.3", "participation": "advisory"}
            )
            summary = qualify.check_observation(self.root, doc, combo, config_file=cfg)
            self.assertEqual(summary["verdict"], expected)
            health = next(e for e in summary["evaluators"] if e["id"] == "livingproof-health")
            self.assertEqual(health["participation"], "advisory")
            self.assertIsNone(health["verdict"])
        bad = self.obs_run(verdict="PASS", scenario_verdict="PASS")
        bad["evaluators"].append(
            {"id": "livingproof-health", "version": "2.1.3", "participation": "advisory", "verdict": "INCONCLUSIVE"}
        )
        with self.assertRaises(qualify.QualifyError):
            qualify.check_observation(self.root, bad, combo, config_file=cfg)

    def test_check_observation_accepts_unsupported_only_with_unmet_precondition(self) -> None:
        combo = self.obs_combo()
        cfg = self.obs_config_file()
        doc = self.obs_run(verdict="UNSUPPORTED")
        doc["evaluators"] = []
        doc["preconditions"] = [
            {
                "name": "scenario_supported",
                "met": False,
                "detail": "not listed in robot manifest scenarios",
            }
        ]
        summary = qualify.check_observation(self.root, doc, combo, config_file=cfg)
        self.assertEqual(summary["verdict"], "UNSUPPORTED")
        self.assertIsNone(summary["integrity_verdict"])
        self.assertEqual(summary["evaluators"], [])
        self.assertEqual(
            summary["preconditions"],
            [
                {
                    "name": "scenario_supported",
                    "met": False,
                    "detail": "not listed in robot manifest scenarios",
                }
            ],
        )

        mixed = dict(
            doc,
            preconditions=[
                {"name": "fits_width", "met": True},
                {"name": "hint", "met": False, "required": False},
                {"name": "scenario_supported", "met": False, "required": True},
            ],
        )
        mixed_summary = qualify.check_observation(self.root, mixed, combo, config_file=cfg)
        self.assertEqual(
            mixed_summary["preconditions"],
            [{"name": "scenario_supported", "met": False}],
        )

        bad_cases: list[tuple[str, dict, str]] = []

        with_evals = dict(doc, evaluators=self.obs_run()["evaluators"])
        bad_cases.append(("with-evaluators", with_evals, "no evaluator results"))

        missing_evals = {k: v for k, v in doc.items() if k != "evaluators"}
        bad_cases.append(("missing-evaluators", missing_evals, "no evaluator results"))

        missing_pre = {k: v for k, v in doc.items() if k != "preconditions"}
        bad_cases.append(("missing-preconditions", missing_pre, "preconditions' list"))

        non_list_pre = dict(doc, preconditions={"name": "scenario_supported", "met": False})
        bad_cases.append(("non-list-preconditions", non_list_pre, "preconditions' list"))

        empty_pre = dict(doc, preconditions=[])
        bad_cases.append(("empty-preconditions", empty_pre, "at least one unmet required precondition"))

        all_met = dict(doc, preconditions=[{"name": "scenario_supported", "met": True}])
        bad_cases.append(("all-met", all_met, "at least one unmet required precondition"))

        optional_unmet = dict(
            doc, preconditions=[{"name": "hint", "met": False, "required": False}]
        )
        bad_cases.append(("optional-unmet", optional_unmet, "at least one unmet required precondition"))

        non_obj = dict(doc, preconditions=["scenario_supported"])
        bad_cases.append(("non-object-entry", non_obj, "must be JSON objects"))

        blank_name = dict(doc, preconditions=[{"name": " ", "met": False}])
        bad_cases.append(("blank-name", blank_name, "non-empty 'name'"))

        bad_bool = dict(doc, preconditions=[{"name": "scenario_supported", "met": "false"}])
        bad_cases.append(("string-met", bad_bool, "'met' must be a boolean"))

        int_met = dict(doc, preconditions=[{"name": "scenario_supported", "met": 0}])
        bad_cases.append(("int-met", int_met, "'met' must be a boolean"))

        none_met = dict(doc, preconditions=[{"name": "scenario_supported", "met": None}])
        bad_cases.append(("none-met", none_met, "'met' must be a boolean"))

        bad_req = dict(
            doc, preconditions=[{"name": "scenario_supported", "met": False, "required": "yes"}]
        )
        bad_cases.append(("string-required", bad_req, "'required' must be a boolean"))

        none_req = dict(
            doc, preconditions=[{"name": "scenario_supported", "met": False, "required": None}]
        )
        bad_cases.append(("none-required", none_req, "'required' must be a boolean"))

        bad_detail = dict(
            doc, preconditions=[{"name": "scenario_supported", "met": False, "detail": "   "}]
        )
        bad_cases.append(("blank-detail", bad_detail, "'detail' must be a non-empty string"))

        none_detail = dict(
            doc, preconditions=[{"name": "scenario_supported", "met": False, "detail": None}]
        )
        bad_cases.append(("none-detail", none_detail, "'detail' must be a non-empty string"))

        bad_prov = dict(doc, provenance=dict(doc["provenance"], commit="bad"))
        bad_cases.append(("bad-provenance", bad_prov, "40-character lowercase hex commit"))

        for case, bad, message in bad_cases:
            with self.subTest(case=case), self.assertRaisesRegex(qualify.QualifyError, message):
                qualify.check_observation(self.root, bad, combo, config_file=cfg)

    def test_build_evidence_rejects_invalid_lane_and_candidate_observation(self) -> None:
        combo = self.obs_combo()
        with self.assertRaisesRegex(qualify.QualifyError, "Lane 'side' must be one of"):
            qualify.build_evidence(self.obs_run(), combo, "baseline", "", "", BASE_VERIFIER, BASE_PACKAGES, lane="side")
        with self.assertRaisesRegex(qualify.QualifyError, "baseline runs only"):
            qualify.build_evidence(
                self.obs_run(), combo, "candidate", "livingproof-evaluator-scenario=2.2.6", "",
                BASE_VERIFIER, BASE_PACKAGES, lane="observation",
            )

    def test_load_observations_handles_empty_and_invalid_values(self) -> None:
        matrix_path = self.root / qualify.MATRIX_PATH
        matrix = json.loads(matrix_path.read_text(encoding="utf-8"))
        matrix["observations"] = []
        matrix_path.write_text(json.dumps(matrix), encoding="utf-8")
        self.assertEqual(qualify.load_observations(self.root), [])
        matrix["observations"] = {}
        matrix_path.write_text(json.dumps(matrix), encoding="utf-8")
        with self.assertRaisesRegex(qualify.QualifyError, "must be a list"):
            qualify.plan(self.root, "workflow_dispatch", BASE_VERIFIER, BASE_PACKAGES)

    def test_cli_check_observation_handles_missing_and_valid_runs(self) -> None:
        combo_json = json.dumps(self.obs_combo())
        for label, argv, expected in (
            ("empty path", ["check-observation", "--run-json", "", "--combination", combo_json], "No run.json was produced"),
            ("missing file", ["check-observation", "--run-json", str(self.root / "nope.json"), "--combination", combo_json], "Missing run.json"),
            ("directory", ["check-observation", "--run-json", str(self.root), "--combination", combo_json], "Could not read run.json"),
            ("evidence bad combo", ["evidence", "--run-json", str(self.root / "obs-bad.json"), "--combination", "[]", "--label", "baseline", "--out", str(self.root / "out.json")], "Combination must be a JSON object"),
        ):
            with self.subTest(label=label):
                if label == "evidence bad combo":
                    (self.root / "obs-bad.json").write_text(json.dumps(self.obs_run()), encoding="utf-8")
                err = io.StringIO()
                with contextlib.redirect_stderr(err):
                    code = qualify.main(["--root", str(self.root), *argv])
                self.assertEqual(code, 2)
                self.assertIn(expected, err.getvalue())

        bad_json = self.root / "bad.json"
        bad_json.write_text("{", encoding="utf-8")
        for label, argv, expected in (
            ("malformed run.json", ["check-observation", "--run-json", str(bad_json), "--combination", combo_json], "not valid JSON"),
            ("bad combo json", ["check-observation", "--run-json", str(self.root / "obs-run.json"), "--combination", "{"], "not valid JSON"),
            ("non-object combo", ["check-observation", "--run-json", str(self.root / "obs-run.json"), "--combination", "[]"], "must be a JSON object"),
        ):
            with self.subTest(label=label):
                (self.root / "obs-run.json").write_text(json.dumps(self.obs_run(verdict="FAIL")), encoding="utf-8")
                err = io.StringIO()
                with contextlib.redirect_stderr(err):
                    code = qualify.main(["--root", str(self.root), *argv])
                self.assertEqual(code, 2)
                self.assertIn(expected, err.getvalue())

        run_path = self.root / "obs-run.json"
        run_path.write_text(json.dumps(self.obs_run(verdict="FAIL")), encoding="utf-8")
        cfg = self.obs_config_file()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = qualify.main([
                "--root", str(self.root), "check-observation", "--run-json", str(run_path),
                "--combination", combo_json, "--config-file", str(cfg),
            ])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out.getvalue())["verdict"], "FAIL")


class WorkflowWiringTests(RepositoryCopy):
    def test_rejects_workflow_without_the_tool(self) -> None:
        workflow = self.root / ".github/workflows/qualify.yml"
        text = workflow.read_text(encoding="utf-8")
        for command in ("plan", "evidence", "record", "check-observation"):
            with self.subTest(command=command):
                workflow.write_text(text.replace(f"tools/qualify.py {command}", "true"), encoding="utf-8")
                errors = repo_check.check_matrix(self.root)
                self.assertTrue(any(f"tools/qualify.py {command}" in e for e in errors), errors)
        workflow.write_text(text, encoding="utf-8")

    def test_rejects_observe_and_record_isolation_regressions(self) -> None:
        workflow = self.root / ".github/workflows/qualify.yml"
        text = workflow.read_text(encoding="utf-8")
        cases = (
            ("needs: [plan, qualify]", "needs: [plan, qualify, observe]", "record job must declare needs: [plan, qualify]"),
            ("pattern: qualification-baseline-evidence-", "pattern: qualification-*-evidence-", "qualification-baseline-evidence-*"),
            ("--lane observation", "--lane baseline", "pass --lane observation"),
            ("if: ${{ needs.plan.outputs.observations != '[]' && needs.plan.outputs.label == 'baseline' }}", "if: ${{ needs.plan.outputs.observations != '[]' }}", "only on baseline runs"),
        )
        for old, new, message in cases:
            with self.subTest(message=message):
                self.assertIn(old, text)
                workflow.write_text(text.replace(old, new, 1), encoding="utf-8")
                errors = repo_check.check_matrix(self.root)
                self.assertTrue(any(message in e for e in errors), errors)
        # Replacing fail-fast only inside observe must still fail check_matrix.
        marker = "\n  observe:\n"
        head, tail = text.split(marker, 1)
        workflow.write_text(head + marker + tail.replace("fail-fast: false", "fail-fast: true", 1), encoding="utf-8")
        errors = repo_check.check_matrix(self.root)
        self.assertTrue(any("observe job must set fail-fast: false" in e for e in errors), errors)
        workflow.write_text(text, encoding="utf-8")

    def test_rejects_observation_verify_disabling_media(self) -> None:
        workflow = self.root / ".github/workflows/qualify.yml"
        text = workflow.read_text(encoding="utf-8")
        self.assertEqual(repo_check.check_matrix(self.root), [])

        for job_name in ("observe", "observe-gazebo"):
            marker = f"\n  {job_name}:\n"
            self.assertIn(marker, text)
            head, rest = text.split(marker, 1)
            next_job = re.search(r"\n  [A-Za-z0-9_-]+:\n", rest)
            if next_job is not None:
                job_body, tail = rest[: next_job.start()], rest[next_job.start() :]
            else:
                job_body, tail = rest, ""
            verify_prefix = "      - name: Verify\n"
            self.assertIn(verify_prefix, job_body)
            before, after_verify = job_body.split(verify_prefix, 1)
            next_step = after_verify.find("\n      - ")
            self.assertNotEqual(next_step, -1)
            verify_step = verify_prefix + after_verify[: next_step + 1]
            rest_steps = after_verify[next_step + 1 :]

            for bad_value in ("'false'", '"false"', "false", "'off'"):
                with self.subTest(job=job_name, media=bad_value):
                    mutated_step = verify_step + f"          media: {bad_value}\n"
                    workflow.write_text(head + marker + before + mutated_step + rest_steps + tail, encoding="utf-8")
                    errors = repo_check.check_matrix(self.root)
                    self.assertTrue(
                        any(f"{job_name} Verify step must not disable trial media" in e for e in errors),
                        errors,
                    )

            with self.subTest(job=job_name, media="'true'"):
                mutated_step = verify_step + "          media: 'true'\n"
                workflow.write_text(head + marker + before + mutated_step + rest_steps + tail, encoding="utf-8")
                self.assertEqual(repo_check.check_matrix(self.root), [])

        workflow.write_text(text, encoding="utf-8")

    def test_rejects_observe_publication_before_or_without_check_observation_gate(self) -> None:
        workflow = self.root / ".github/workflows/qualify.yml"
        text = workflow.read_text(encoding="utf-8")
        marker = "\n  observe:\n"
        head, observe = text.split(marker, 1)
        observe_body, tail = observe.split("\n  record:\n", 1)

        def _write_observe(new_body: str) -> list[str]:
            workflow.write_text(head + marker + new_body + "\n  record:\n" + tail, encoding="utf-8")
            return repo_check.check_matrix(self.root)

        def _replace_step(step_name: str, transform) -> str:
            prefix = f"      - name: {step_name}\n"
            self.assertIn(prefix, observe_body)
            before, rest = observe_body.split(prefix, 1)
            next_idx = rest.find("\n      - ")
            if next_idx == -1:
                step_text, after = prefix + rest, ""
            else:
                step_text, after = prefix + rest[: next_idx + 1], rest[next_idx + 1 :]
            return before + transform(step_text) + after

        # Removing the check_observation gate from each publication/evidence step must fail.
        for step_name in ("Save results", "Report", "Attach review offer", "Write evidence", "Keep evidence"):
            with self.subTest(step=step_name, case="missing gate"):
                mutated = _replace_step(
                    step_name,
                    lambda s: s.replace(" && steps.check_observation.outcome == 'success'", ""),
                )
                errors = _write_observe(mutated)
                self.assertTrue(
                    any(f"observe step {step_name!r} must gate on \"steps.check_observation.outcome == 'success'\"" in e for e in errors),
                    errors,
                )

        # Removing steps.verify.outcome == 'success' from Save results, Write evidence, Keep evidence must fail.
        for step_name in ("Save results", "Write evidence", "Keep evidence"):
            with self.subTest(step=step_name, case="missing verify.outcome"):
                mutated = _replace_step(
                    step_name,
                    lambda s: s.replace(" && steps.verify.outcome == 'success'", ""),
                )
                errors = _write_observe(mutated)
                self.assertTrue(
                    any(f"observe step {step_name!r} must gate on \"steps.verify.outcome == 'success'\"" in e for e in errors),
                    errors,
                )

        # Bypass via || always() or inline comment must fail.
        for label, bad_if, expected in (
            (
                "or always()",
                "        if: ${{ always() || (steps.verify.outcome == 'success' && steps.verify.outputs.run_id != '' && steps.check_observation.outcome == 'success') }}\n",
                "must not use '||' or 'always()'",
            ),
            (
                "comment spoof",
                "        if: ${{ always() }} # !cancelled() && steps.verify.outcome == 'success' && steps.verify.outputs.run_id != '' && steps.check_observation.outcome == 'success'\n",
                "must not use '||' or 'always()'",
            ),
        ):
            with self.subTest(case=label):
                mutated = _replace_step(
                    "Save results",
                    lambda s, rep=bad_if: "\n".join(
                        rep.rstrip("\n") if ln.startswith("        if:") else ln for ln in s.splitlines()
                    ) + "\n",
                )
                errors = _write_observe(mutated)
                self.assertTrue(any(expected in e for e in errors), errors)

        # continue-on-error on check_observation must fail.
        mutated = _replace_step(
            "Check observation evidence and integrity",
            lambda s: s.replace("        id: check_observation\n", "        id: check_observation\n        continue-on-error: true\n"),
        )
        self.assertTrue(any("must not set continue-on-error" in e for e in _write_observe(mutated)))

        # Duplicate Save results step before check_observation must fail.
        extra_save = (
            "      - name: Save results\n"
            "        uses: Living-Proof-Labs/livingproof-results-github-actions@5dca88c9b935dddcadcb411de7fd335758aed6f5 # v4.6.4\n"
        )
        self.assertTrue(
            any("repeats step name 'Save results'" in e for e in _write_observe(observe_body.replace("      - name: Check observation evidence and integrity\n", extra_save + "      - name: Check observation evidence and integrity\n", 1)))
        )

        # Extra publication step under another name must fail.
        extra_pub = (
            "      - name: Shadow save\n"
            "        uses: Living-Proof-Labs/livingproof-results-github-actions@5dca88c9b935dddcadcb411de7fd335758aed6f5 # v4.6.4\n"
        )
        self.assertTrue(
            any("invokes 'Living-Proof-Labs/livingproof-results-github-actions@' outside gated step 'Save results'" in e for e in _write_observe(observe_body + "\n" + extra_pub))
        )

        # Moving Save results, Report, or Attach review offer before Check observation must fail.
        check_step_marker = "      - name: Check observation evidence and integrity\n"
        for move_step in ("Save results", "Report", "Attach review offer"):
            with self.subTest(move_before_check=move_step):
                move_marker = f"      - name: {move_step}\n"
                before_move, rest = observe_body.split(move_marker, 1)
                next_idx = rest.find("\n      - ")
                moved_block = move_marker + rest[: next_idx + 1]
                without_moved = before_move + rest[next_idx + 1 :]
                reordered = without_moved.replace(check_step_marker, moved_block + check_step_marker, 1)
                errors = _write_observe(reordered)
                self.assertTrue(
                    any(f"must run 'Check observation evidence and integrity' before {move_step!r}" in e for e in errors),
                    errors,
                )

        # Missing Keep verifier output step, missing check_observation failure disjunct, or wrong prefix must fail.
        self.assertTrue(
            any("missing step 'Keep verifier output from a failed run'" in e for e in _write_observe(_replace_step("Keep verifier output from a failed run", lambda s: "")))
        )
        self.assertTrue(
            any("steps.check_observation.outcome == 'failure'" in e for e in _write_observe(observe_body.replace(" || steps.check_observation.outcome == 'failure'", "", 1)))
        )
        self.assertTrue(
            any("-observation-failed-" in e for e in _write_observe(observe_body.replace("-observation-failed-", "-report-", 1)))
        )

        workflow.write_text(text, encoding="utf-8")

    def test_observation_gate_blocks_bad_integrity_or_provenance_and_allows_trusted_fail(self) -> None:
        obs_combo = qualify.load_observations(self.root)[0]
        combo_json = json.dumps(obs_combo)
        cfg = self.obs_config_file()
        base = run_json("g1-mujoco-walk-corner-left", verdict="FAIL")
        base["scenario"] = {"id": "walk-corner-left", "version": "0.3.0", "sha256": "1" * 64}
        base["world"] = {"id": "hallway-corner", "version": "0.3.0", "sha256": "2" * 64}
        base["evaluators"] = [
            {"id": "livingproof-run-integrity", "version": "3.1.26", "verdict": "PASS"},
            {"id": "livingproof-scenario", "version": "2.2.14", "verdict": "FAIL"},
        ]

        # Schema-valid manifests rejected by check-observation must exit non-zero so Save/Report/offer are skipped.
        bad_integrity = json.loads(json.dumps(base))
        bad_integrity["evaluators"][0]["verdict"] = "FAIL"
        bad_provenance = json.loads(json.dumps(base))
        bad_provenance["provenance"]["image"]["digest"] = "sha256:not-a-valid-digest"

        for label, doc, expected in (
            ("bad integrity", bad_integrity, "must report PASS"),
            ("bad provenance", bad_provenance, "sha256:<64 hex>"),
        ):
            with self.subTest(label=label):
                run_path = self.root / f"{label.replace(' ', '-')}.json"
                run_path.write_text(json.dumps(doc), encoding="utf-8")
                err = io.StringIO()
                with contextlib.redirect_stderr(err):
                    code = qualify.main([
                        "--root", str(self.root), "check-observation",
                        "--run-json", str(run_path), "--combination", combo_json,
                        "--config-file", str(cfg),
                        "--integrity-evaluator", "livingproof-run-integrity",
                    ])
                self.assertEqual(code, 2)
                self.assertIn(expected, err.getvalue())

        # Positive case: trusted measured FAIL passes check-observation and stays out of last-passing.json.
        good_fail_path = self.root / "trusted-fail.json"
        good_fail_path.write_text(json.dumps(base), encoding="utf-8")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = qualify.main([
                "--root", str(self.root), "check-observation",
                "--run-json", str(good_fail_path), "--combination", combo_json,
                "--config-file", str(cfg),
                "--integrity-evaluator", "livingproof-run-integrity",
            ])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out.getvalue())["verdict"], "FAIL")
        obs_ev = qualify.build_evidence(base, obs_combo, "baseline", "", "", BASE_VERIFIER, BASE_PACKAGES, lane="observation")
        items = [obs_ev] + [
            qualify.build_evidence(run_json(c["id"]), c, "baseline", "", "", BASE_VERIFIER, BASE_PACKAGES)
            for c in self.combinations()
        ]
        with self.assertRaisesRegex(qualify.QualifyError, "Observation evidence is never recorded"):
            qualify.build_record(
                self.root, items,
                "      - uses: actions/checkout@" + "1" * 40 + " # v4.4.0\n",
                RUNTIME, COMMIT, "123", RUN_URL,
            )


class PackagedConfigTests(RepositoryCopy):
    def _fake_dist(self, version: str, robot_id: str | None = None):
        profile_path = None
        rel = None
        if robot_id is not None:
            profile_dir = self.root / f"fake-{robot_id}"
            profile_dir.mkdir(exist_ok=True)
            profile_path = profile_dir / "robot.json"
            profile_path.write_text(json.dumps({"id": robot_id}), encoding="utf-8")
            rel = type("FakePath", (), {"name": "robot.json", "parts": ("pkg", "robot.json"), "as_posix": lambda s: "pkg/robot.json"})()

        class FakeDist:
            def __init__(self) -> None:
                self.version = version
                self.files = (rel,) if rel is not None else ()

            def locate_file(self, _rel):
                return profile_path

        return FakeDist()

    def _fake_entry_points(self, robot_eps: list, sim_eps: list):
        def _lookup(*, group: str):
            if group == qualify.ROBOT_ENTRY_POINT_GROUP:
                return robot_eps
            if group == qualify.SIM_ENTRY_POINT_GROUP:
                return sim_eps
            return []

        return _lookup

    def _ep(self, name: str, dist):
        return type("FakeEP", (), {"name": name, "dist": dist})()

    def _g1_combo(self) -> dict:
        return {
            "id": "g1-mujoco-walk-hallway",
            "robot": "unitree-g1",
            "sim": "mujoco",
            "scenario": "walk-hallway",
            "config": "packaged:unitree-g1/walk-hallway",
            "purpose": "test",
        }

    def test_parse_packaged_config_and_load_evaluators(self) -> None:
        self.assertIsNone(qualify.parse_packaged_config("qualification/configs/mock-mock.json"))
        self.assertEqual(
            qualify.parse_packaged_config("packaged:unitree-g1/walk-hallway"),
            ("unitree-g1", "walk-hallway"),
        )
        for bad in ("packaged:", "packaged:g1", "packaged:g1/", "packaged:Bad/walk", "packaged:g1/walk/extra"):
            with self.subTest(bad=bad), self.assertRaises(qualify.QualifyError):
                qualify.parse_packaged_config(bad)
        self.assertEqual(
            qualify.load_evaluators(self.root),
            ["livingproof-evaluator-run", "livingproof-evaluator-scenario", "livingproof-evaluator-health"],
        )

    def test_resolve_config_resolves_robot_json_profile_and_overlays_versions(self) -> None:
        ep_fn = self._fake_entry_points(
            [self._ep("g1", self._fake_dist("5.2.1", "unitree-g1")), self._ep("mock", self._fake_dist("4.1.1"))],
            [self._ep("mujoco", self._fake_dist("9.3.14"))],
        )
        calls: list[tuple[str, str]] = []

        def fake_load(robot_ep_name: str, scenario_id: str) -> dict:
            calls.append((robot_ep_name, scenario_id))
            return {
                "format": "livingproof-verifier-config/2.0.0",
                "trial": {
                    "configuration": "playground",
                    "scenario": "walk-hallway@0.2.0",
                    "world": {"id": "hallway-open", "version": "0.2.0"},
                },
            }

        versions = {
            "livingproof-evaluator-run": "3.1.28",
            "livingproof-evaluator-scenario": "2.5.3",
            "livingproof-evaluator-health": "2.1.3",
        }
        resolved = qualify.resolve_config(
            self.root,
            self._g1_combo(),
            entry_points_fn=ep_fn,
            load_scenario_fn=fake_load,
            dist_version_fn=versions.__getitem__,
        )
        self.assertEqual(calls, [("g1", "walk-hallway")])
        self.assertEqual(
            resolved,
            {
                "format": "livingproof-verifier-config/2.0.0",
                "trial": {
                    "robot": "unitree-g1@5.2.1",
                    "sim": "mujoco@9.3.14",
                    "configuration": "playground",
                    "scenario": "walk-hallway@0.2.0",
                    "world": {"id": "hallway-open", "version": "0.2.0"},
                },
                "evaluators": [
                    {"package": "livingproof-evaluator-run", "version": "3.1.28"},
                    {"package": "livingproof-evaluator-scenario", "version": "2.5.3"},
                {"package": "livingproof-evaluator-health", "version": "2.1.3"},
                ],
            },
        )

    def test_resolve_config_handles_exact_robot_name_and_existing_matching_evaluators(self) -> None:
        ep_fn = self._fake_entry_points(
            [self._ep("unitree-g1", self._fake_dist("5.2.1"))],
            [self._ep("mujoco", self._fake_dist("9.3.14"))],
        )
        pkg_doc = {
            "format": "livingproof-verifier-config/2.0.0",
            "trial": {
                "name": "g1-mujoco-walk-hallway",
                "robot": "unitree-g1@5.2.1",
                "sim": "mujoco@9.3.14",
                "scenario": "walk-hallway@0.2.0",
            },
            "evaluators": [{"package": "livingproof-evaluator-run", "version": "3.1.28"}],
        }
        resolved = qualify.resolve_config(
            self.root,
            self._g1_combo(),
            entry_points_fn=ep_fn,
            load_scenario_fn=lambda _r, _s: pkg_doc,
            dist_version_fn=lambda _pkg: "3.1.28",
        )
        self.assertEqual(resolved, pkg_doc)

    def test_resolve_config_relabels_matching_mujoco_trial_name_for_gazebo(self) -> None:
        ep_fn = self._fake_entry_points(
            [self._ep("go1", self._fake_dist("4.3.0", "unitree-go1"))],
            [self._ep("gazebo", self._fake_dist("2.6.3"))],
        )
        combo = {
            "id": "go1-gazebo-walk-hallway",
            "robot": "unitree-go1",
            "sim": "gazebo",
            "scenario": "walk-hallway",
            "config": "packaged:unitree-go1/walk-hallway",
            "purpose": "test",
        }
        pkg_doc = {
            "format": "livingproof-verifier-config/2.0.0",
            "trial": {
                "name": "go1-mujoco-walk-hallway",
                "scenario": "walk-hallway@0.2.0",
            },
        }
        versions = {
            "livingproof-evaluator-run": "3.1.29",
            "livingproof-evaluator-scenario": "2.5.4",
            "livingproof-evaluator-health": "2.1.3",
        }
        resolved = qualify.resolve_config(
            self.root,
            combo,
            entry_points_fn=ep_fn,
            load_scenario_fn=lambda _r, _s: pkg_doc,
            dist_version_fn=versions.__getitem__,
        )
        self.assertEqual(resolved["trial"]["name"], "go1-gazebo-walk-hallway")
        self.assertEqual(resolved["trial"]["sim"], "gazebo@2.6.3")
        self.assertEqual(resolved["trial"]["robot"], "unitree-go1@4.3.0")

        for bad_name in ("g1-mujoco-walk-hallway", "go1-mujoco-walk-corner-left", "wrong"):
            with self.subTest(bad_name=bad_name), self.assertRaisesRegex(qualify.QualifyError, "sets trial.name"):
                bad_doc = {
                    "format": "livingproof-verifier-config/2.0.0",
                    "trial": {"name": bad_name, "scenario": "walk-hallway@0.2.0"},
                }
                qualify.resolve_config(
                    self.root,
                    combo,
                    entry_points_fn=ep_fn,
                    load_scenario_fn=lambda _r, _s, d=bad_doc: d,
                    dist_version_fn=versions.__getitem__,
                )

    def test_split_observations_partitions_cleanly(self) -> None:
        self.assertEqual(qualify.split_observations([]), ([], []))
        mj = {"id": "a", "sim": "mujoco"}
        gz = {"id": "b", "sim": "gazebo"}
        self.assertEqual(qualify.split_observations([mj, gz]), ([mj], [gz]))

    def test_resolve_config_rejects_mismatches_and_missing_dependencies(self) -> None:
        ep_fn = self._fake_entry_points(
            [self._ep("g1", self._fake_dist("5.2.1", "unitree-g1"))],
            [self._ep("mujoco", self._fake_dist("9.3.14"))],
        )
        valid_pkg = {
            "format": "livingproof-verifier-config/2.0.0",
            "trial": {"scenario": "walk-hallway@0.2.0"},
        }
        versions = {
            "livingproof-evaluator-run": "3.1.28",
            "livingproof-evaluator-scenario": "2.5.3",
            "livingproof-evaluator-health": "2.1.3",
        }

        cases = [
            (
                "robot ref mismatch",
                dict(self._g1_combo(), config="packaged:unitree-go1/walk-hallway"),
                ep_fn,
                valid_pkg,
                "names robot 'unitree-go1'",
            ),
            (
                "scenario ref mismatch",
                dict(self._g1_combo(), config="packaged:unitree-g1/walk-corner-left"),
                ep_fn,
                valid_pkg,
                "names scenario 'walk-corner-left'",
            ),
            (
                "missing robot",
                self._g1_combo(),
                self._fake_entry_points([], [self._ep("mujoco", self._fake_dist("9.3.14"))]),
                valid_pkg,
                "No installed 'livingproof.robots' entry point",
            ),
            (
                "ambiguous robot",
                self._g1_combo(),
                self._fake_entry_points(
                    [self._ep("g1-a", self._fake_dist("5.2.1", "unitree-g1")), self._ep("g1-b", self._fake_dist("5.2.1", "unitree-g1"))],
                    [self._ep("mujoco", self._fake_dist("9.3.14"))],
                ),
                valid_pkg,
                "Multiple 'livingproof.robots' distributions",
            ),
            (
                "missing sim",
                self._g1_combo(),
                self._fake_entry_points([self._ep("g1", self._fake_dist("5.2.1", "unitree-g1"))], []),
                valid_pkg,
                "No installed 'livingproof.sims' entry point",
            ),
            (
                "bad format",
                self._g1_combo(),
                ep_fn,
                {"format": "bad", "trial": {"scenario": "walk-hallway@0.2.0"}},
                "must use format",
            ),
            (
                "bad trial name",
                self._g1_combo(),
                ep_fn,
                {"format": "livingproof-verifier-config/2.0.0", "trial": {"name": "wrong", "scenario": "walk-hallway@0.2.0"}},
                "sets trial.name 'wrong'",
            ),
            (
                "bad trial scenario",
                self._g1_combo(),
                ep_fn,
                {"format": "livingproof-verifier-config/2.0.0", "trial": {"scenario": "walk-corner-left@0.3.0"}},
                "trial.scenario must be 'walk-hallway@<version>'",
            ),
            (
                "conflicting trial robot",
                self._g1_combo(),
                ep_fn,
                {"format": "livingproof-verifier-config/2.0.0", "trial": {"robot": "unitree-g1@1.0.0", "scenario": "walk-hallway@0.2.0"}},
                "conflicts with installed 'unitree-g1@5.2.1'",
            ),
            (
                "conflicting trial sim",
                self._g1_combo(),
                ep_fn,
                {"format": "livingproof-verifier-config/2.0.0", "trial": {"sim": "mujoco@1.0.0", "scenario": "walk-hallway@0.2.0"}},
                "conflicts with installed 'mujoco@9.3.14'",
            ),
            (
                "conflicting evaluator version",
                self._g1_combo(),
                ep_fn,
                {
                    "format": "livingproof-verifier-config/2.0.0",
                    "trial": {"scenario": "walk-hallway@0.2.0"},
                    "evaluators": [{"package": "livingproof-evaluator-run", "version": "1.0.0"}],
                },
                "pins livingproof-evaluator-run==1.0.0, but 3.1.28 is installed",
            ),
            (
                "duplicate pre-existing evaluator",
                self._g1_combo(),
                ep_fn,
                {
                    "format": "livingproof-verifier-config/2.0.0",
                    "trial": {"scenario": "walk-hallway@0.2.0"},
                    "evaluators": [
                        {"package": "livingproof-evaluator-run", "version": "3.1.28"},
                        {"package": "livingproof_evaluator_run", "version": "3.1.28"},
                    ],
                },
                "repeats evaluator package",
            ),
            (
                "empty combo id",
                dict(self._g1_combo(), id=" "),
                ep_fn,
                valid_pkg,
                "must specify a non-empty 'id'",
            ),
        ]
        for label, combo, eps, pkg_doc, expected in cases:
            with self.subTest(label=label), self.assertRaisesRegex(qualify.QualifyError, expected):
                qualify.resolve_config(
                    self.root,
                    combo,
                    entry_points_fn=eps,
                    load_scenario_fn=lambda _r, _s, d=pkg_doc: d,
                    dist_version_fn=versions.__getitem__,
                )

        # Missing evaluator package raises a clear QualifyError.
        def _missing_pkg(name: str) -> str:
            raise qualify.importlib.metadata.PackageNotFoundError(name)

        with self.assertRaisesRegex(qualify.QualifyError, "is not installed in the runtime image"):
            qualify.resolve_config(
                self.root,
                self._g1_combo(),
                entry_points_fn=ep_fn,
                load_scenario_fn=lambda _r, _s: valid_pkg,
                dist_version_fn=_missing_pkg,
            )

        # Matrix omitting top-level evaluators when packaged config omits evaluators fails.
        matrix_path = self.root / qualify.MATRIX_PATH
        matrix = json.loads(matrix_path.read_text(encoding="utf-8"))
        del matrix["evaluators"]
        matrix_path.write_text(json.dumps(matrix), encoding="utf-8")
        with self.assertRaisesRegex(qualify.QualifyError, "declares no top-level 'evaluators'"):
            qualify.resolve_config(
                self.root,
                self._g1_combo(),
                entry_points_fn=ep_fn,
                load_scenario_fn=lambda _r, _s: valid_pkg,
                dist_version_fn=versions.__getitem__,
            )

    def test_check_observation_validates_config_file_shape_and_identity(self) -> None:
        combo = qualify.load_observations(self.root)[0]
        run_doc = run_json("g1-mujoco-walk-corner-left", verdict="FAIL")
        run_doc["scenario"] = {"id": "walk-corner-left", "version": "0.3.0", "sha256": "1" * 64}
        run_doc["world"] = {"id": "hallway-corner", "version": "0.3.0", "sha256": "2" * 64}
        run_doc["evaluators"] = [
            {"id": "livingproof-run-integrity", "version": "3.1.28", "verdict": "PASS"},
            {"id": "livingproof-scenario", "version": "2.5.3", "verdict": "FAIL"},
        ]
        bad_shape = self.root / "bad-shape.json"
        bad_shape.write_text("[]", encoding="utf-8")
        with self.assertRaisesRegex(qualify.QualifyError, "must be a JSON object"):
            qualify.check_observation(self.root, run_doc, combo, config_file=bad_shape)
        mismatch = self.obs_config_file()
        cfg = json.loads(mismatch.read_text(encoding="utf-8"))
        cfg["trial"]["robot"] = "unitree-go1@4.2.0"
        mismatch.write_text(json.dumps(cfg), encoding="utf-8")
        with self.assertRaisesRegex(qualify.QualifyError, "trial.robot is 'unitree-go1@4.2.0'"):
            qualify.check_observation(self.root, run_doc, combo, config_file=mismatch)

    def test_resolve_config_cli_supports_file_configs_and_stdout(self) -> None:
        mock_combo = self.combinations()[0]
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = qualify.main([
                "--root", str(self.root), "resolve-config",
                "--combination", json.dumps(mock_combo), "--out", "-",
            ])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out.getvalue())["trial"]["name"], "mock-mock")

        dest = self.root / "out/mock.json"
        code = qualify.main([
            "--root", str(self.root), "resolve-config",
            "--combination", json.dumps(mock_combo), "--out", str(dest),
        ])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(dest.read_text(encoding="utf-8"))["trial"]["name"], "mock-mock")

        for bad_arg, expected in (("{", "not valid JSON"), ("[]", "must be a JSON object")):
            with self.subTest(bad_arg=bad_arg):
                err = io.StringIO()
                with contextlib.redirect_stderr(err):
                    code = qualify.main([
                        "--root", str(self.root), "resolve-config",
                        "--combination", bad_arg, "--out", "-",
                    ])
                self.assertEqual(code, 2)
                self.assertIn(expected, err.getvalue())


if __name__ == "__main__":
    unittest.main()
