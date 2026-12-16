# SPDX-License-Identifier: Apache-2.0
"""Tests for release-qualification scaffold checks, pins, privacy guards, and gate contract."""

from __future__ import annotations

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


def _evaluate_gate(
    needs: dict[str, str],
    required_jobs: list[str],
    allowed_skips: dict[str, list[str]],
    event_name: str,
) -> tuple[bool, str]:
    allowed = set(allowed_skips.get(event_name, []))
    bad: list[str] = []
    for job in required_jobs:
        if job not in needs:
            bad.append(f"{job}=missing")
    for job in sorted(set(required_jobs) | set(needs)):
        if job not in needs:
            continue
        result = needs[job]
        if result == "success":
            continue
        if result == "skipped" and job in allowed:
            continue
        bad.append(f"{job}={result}")
    if bad:
        return False, ", ".join(bad)
    return True, "ok"


class RepositoryScaffoldTests(unittest.TestCase):
    def _copy_repo(self, tmp: Path) -> Path:
        dest = tmp / "repo"
        shutil.copytree(
            ROOT,
            dest,
            ignore=shutil.ignore_patterns(".git", ".venv", ".venv-docs", "artifacts", "__pycache__"),
        )
        return dest

    def test_current_repository_passes_all_deterministic_checks(self) -> None:
        self.assertEqual(repo_check.check_repository(ROOT), [])

    def test_rejects_unpinned_action_tag(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            copy = self._copy_repo(Path(tmp))
            wf = copy / ".github/workflows/verify.yml"
            wf.write_text(
                wf.read_text(encoding="utf-8").replace(
                    "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1",
                    "actions/checkout@v7",
                ),
                encoding="utf-8",
            )
            errors = repo_check.check_repository(copy)
            self.assertTrue(any("40-char SHA pin" in err for err in errors), errors)

    def test_rejects_public_pages_while_private(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            copy = self._copy_repo(Path(tmp))
            wf = copy / ".github/workflows/manual.yml"
            wf.write_text(
                wf.read_text(encoding="utf-8") + "\n      # deploy\n      pages: write\n",
                encoding="utf-8",
            )
            errors = repo_check.check_repository(copy)
            self.assertTrue(any("pages: write" in err for err in errors), errors)

    def test_rejects_python_packaging_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            copy = self._copy_repo(Path(tmp))
            (copy / "pyproject.toml").write_text("[project]\nname = 'x'\n", encoding="utf-8")
            errors = repo_check.check_repository(copy)
            self.assertTrue(any("pyproject.toml" in err for err in errors), errors)

    def test_rejects_guideline_version_mismatch(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            copy = self._copy_repo(Path(tmp))
            taskfile = copy / "Taskfile.yml"
            taskfile.write_text(
                taskfile.read_text(encoding="utf-8").replace("v10.0.28", "v10.0.27"),
                encoding="utf-8",
            )
            errors = repo_check.check_repository(copy)
            self.assertTrue(any("Guidelines tag mismatch" in err for err in errors), errors)

    def test_rejects_broken_local_markdown_link(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            copy = self._copy_repo(Path(tmp))
            readme = copy / "README.md"
            readme.write_text(
                readme.read_text(encoding="utf-8") + "\nSee [missing](docs/does-not-exist.md).\n",
                encoding="utf-8",
            )
            errors = repo_check.check_repository(copy)
            self.assertTrue(any("Broken local link" in err for err in errors), errors)

    def test_rejects_unpinned_container_tag(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            copy = self._copy_repo(Path(tmp))
            wf = copy / ".github/workflows/verify.yml"
            wf.write_text(
                re.sub(
                    r"ghcr\.io/living-proof-labs/livingproof:[^\s]+",
                    "ghcr.io/living-proof-labs/livingproof:latest",
                    wf.read_text(encoding="utf-8"),
                ),
                encoding="utf-8",
            )
            errors = repo_check.check_repository(copy)
            self.assertTrue(any("@sha256 digest" in err for err in errors), errors)

    def test_verification_gate_contract_matches_verify_workflow(self) -> None:
        vtext = (ROOT / ".github/workflows/verify.yml").read_text(encoding="utf-8")
        gate = repo_check._job_block(vtext, "verification-gate")
        self.assertIsNotNone(gate)
        assert gate is not None
        needs_match = re.search(r"^\s{4}needs:\s*\[([^\]]+)\]", gate, re.M)
        req_match = re.search(r"^\s{10}required-jobs:\s*(.+)$", gate, re.M)
        skips_match = re.search(r"^\s{10}allowed-skips:\s*'([^']*)'\s*$", gate, re.M)
        self.assertIsNotNone(needs_match)
        self.assertIsNotNone(req_match)
        self.assertIsNotNone(skips_match)
        assert needs_match and req_match and skips_match

        required = [s.strip() for s in re.split(r"[\s,]+", req_match.group(1)) if s.strip()]
        allowed_skips = json.loads(skips_match.group(1))

        all_ok = {job: "success" for job in required}
        self.assertTrue(_evaluate_gate(all_ok, required, allowed_skips, "pull_request")[0])

        for event in ("push", "workflow_dispatch", "merge_group"):
            non_pr = dict(all_ok, **{"release-candidate": "skipped"})
            self.assertTrue(_evaluate_gate(non_pr, required, allowed_skips, event)[0], event)

        # Skipping release-candidate on pull_request must fail the gate.
        pr_skipped = dict(all_ok, **{"release-candidate": "skipped"})
        self.assertFalse(_evaluate_gate(pr_skipped, required, allowed_skips, "pull_request")[0])

        # Any failing, cancelled, or skipped verification job must fail the gate.
        for bad in ("failure", "cancelled", "skipped"):
            for job in ("check", "smoke", "manual"):
                broken = dict(all_ok, **{job: bad})
                self.assertFalse(_evaluate_gate(broken, required, allowed_skips, "pull_request")[0])

    def test_junit_runner_records_failure_and_exits_nonzero(self) -> None:
        import subprocess
        import xml.etree.ElementTree as ET

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "fixture"
            (root / "tools").mkdir(parents=True)
            (root / "tests").mkdir()
            shutil.copy2(ROOT / "tools/run_tests.py", root / "tools/run_tests.py")
            (root / "tests/test_sample.py").write_text(
                "import unittest\n"
                "class Sample(unittest.TestCase):\n"
                "    def test_ok(self):\n"
                "        self.assertEqual(1, 1)\n"
                "    def test_fail(self):\n"
                "        self.assertEqual(1, 2)\n",
                encoding="utf-8",
            )
            xml_path = root / "artifacts/tests.xml"
            proc = subprocess.run(
                [sys.executable, str(root / "tools/run_tests.py"), "--junit-xml", str(xml_path)],
                cwd=root,
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc.returncode, 1)
            self.assertTrue(xml_path.is_file())
            tree = ET.parse(xml_path)
            suite = tree.find("testsuite")
            self.assertIsNotNone(suite)
            assert suite is not None
            self.assertEqual(suite.attrib["tests"], "2")
            self.assertEqual(suite.attrib["failures"], "1")
            failures = suite.findall("./testcase/failure")
            self.assertEqual(len(failures), 1)


if __name__ == "__main__":
    unittest.main()
