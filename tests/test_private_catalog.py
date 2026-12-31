# SPDX-License-Identifier: Apache-2.0
"""Private absolute-path catalog qualification case (livingproof-verifier#176)."""

from __future__ import annotations

import contextlib
import copy
import hashlib
import io
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import qualify  # noqa: E402


class PrivateCatalogTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "repo"
        shutil.copytree(ROOT / "qualification", self.root / "qualification")
        self.combo = next(c for c in qualify.load_combinations(self.root)
                          if c["id"] == "g1-mujoco-private-catalog")
        self.run_dir = Path(tmp.name) / "run"
        run = {
            "id": "private-run",
            "verdict": "PASS",
            "evaluators": [{"id": "livingproof-scenario", "version": "2.8.4", "verdict": "PASS"}],
            "provenance": {
                "ci_run_url": "https://github.com/Living-Proof-Labs/release-qualification/actions/runs/1",
                "verifier_version": "20.22.2",
                "commit": "a" * 40,
                "image": {"ref": "image@sha256:" + "b" * 64, "digest": "sha256:" + "b" * 64},
            },
        }
        config = json.loads((self.root / self.combo["config"]).read_text())
        for kind, name in (("scenarios", "scenario"), ("worlds", "world")):
            src = self.root / config["catalog"][kind][0]
            dst = self.run_dir / name / src.name
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dst)
            doc = json.loads(src.read_text())
            ident, version = ((doc["scenario"]["id"], doc["scenario"]["revision"])
                              if name == "scenario" else (doc["id"], doc["content_version"]))
            run[name] = {"id": ident, "version": version,
                         "sha256": hashlib.sha256(src.read_bytes()).hexdigest()}
        self.run = run

    def evidence(self) -> tuple[int, str]:
        run_json = self.run_dir / "run.json"
        run_json.write_text(json.dumps(self.run))
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = qualify.main([
                "--root", str(self.root), "evidence", "--run-json", str(run_json),
                "--combination", json.dumps(self.combo), "--label", "baseline",
                "--out", str(self.run_dir / "evidence.json"),
            ])
        return code, err.getvalue()

    def test_resolves_delivered_files_to_absolute_paths(self) -> None:
        out = self.root.parent / "resolved.json"
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = qualify.main(["--root", str(self.root), "select-config",
                                 "--combination", json.dumps(self.combo), "--out", str(out)])
        self.assertEqual(code, 0)
        self.assertEqual(output.getvalue(), f"path={out}\n")
        catalog = json.loads(out.read_text())["catalog"]
        for kind in ("scenarios", "worlds"):
            path = Path(catalog[kind][0])
            self.assertTrue(path.is_absolute())
            self.assertTrue(path.is_file())
            self.assertTrue(path.is_relative_to(self.root / "qualification" / "catalog"))

    def test_existing_checked_in_config_is_unchanged(self) -> None:
        mock = next(c for c in qualify.load_combinations(self.root) if c["id"] == "mock-mock")
        out = self.root.parent / "mock.json"
        self.assertEqual(qualify.select_config(self.root, mock, str(out)), mock["config"])
        self.assertFalse(out.exists())

    def test_refuses_missing_or_outside_catalog_files(self) -> None:
        path = self.root / self.combo["config"]
        original = json.loads(path.read_text())
        for value in ("qualification/catalog/missing/world.json", "../world.json",
                      str(self.root / original["catalog"]["worlds"][0])):
            with self.subTest(value=value):
                doc = copy.deepcopy(original)
                doc["catalog"]["worlds"] = [value]
                path.write_text(json.dumps(doc))
                with self.assertRaises(qualify.QualifyError):
                    qualify.select_config(self.root, self.combo, str(self.root.parent / "out.json"))

    def test_records_matching_private_catalog_evidence(self) -> None:
        code, err = self.evidence()
        self.assertEqual(code, 0, err)
        evidence = json.loads((self.run_dir / "evidence.json").read_text())
        self.assertEqual(evidence["run"]["catalog"],
                         {"scenario": self.run["scenario"], "world": self.run["world"]})

    def test_refuses_recorded_files_other_than_the_delivered_ones(self) -> None:
        for name, filename in (("scenario", "parameters.json"), ("world", "world.json")):
            path = self.run_dir / name / filename
            original = path.read_bytes()
            with self.subTest(name=name):
                path.write_bytes(original + b"\n")
                code, err = self.evidence()
                self.assertEqual(code, 2)
                self.assertIn(f"did not record the delivered {name}", err)
                path.write_bytes(original)

    def test_refuses_builtin_scenario_identity(self) -> None:
        self.run["scenario"]["id"] = "walk-hallway"
        code, err = self.evidence()
        self.assertEqual(code, 2)
        self.assertIn("did not record the delivered scenario", err)

    def test_refuses_missing_scenario_grade(self) -> None:
        self.run["evaluators"] = []
        code, err = self.evidence()
        self.assertEqual(code, 2)
        self.assertIn("not graded PASS by livingproof-scenario", err)
