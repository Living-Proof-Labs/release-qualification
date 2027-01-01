# SPDX-License-Identifier: Apache-2.0
"""Tests for release-qualification scaffold checks, pins, Pages deployment guards, and gate contract."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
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

    def test_rejects_pages_deployment_outside_the_deployer_and_unsafe_triggers(self) -> None:
        cases = (
            ("pages: write", "pages: write"),
            ("id-token: write", "id-token: write"),
            ("publish-pr-previews", "Living-Proof-Labs/living-proof-labs.github.io/.github/actions/publish-pr-previews"),
            ("actions/deploy-pages", "actions/deploy-pages"),
            ("pull_request_target", "pull_request_target:"),
            ("mode: release", "mode: release"),
        )
        for token, line in cases:
            with self.subTest(token=token), tempfile.TemporaryDirectory() as tmp:
                copy = self._copy_repo(Path(tmp))
                wf = copy / ".github/workflows/manual.yml"
                wf.write_text(wf.read_text(encoding="utf-8") + f"\n      {line}\n", encoding="utf-8")
                errors = repo_check.check_repository(copy)
                self.assertTrue(any(token in err for err in errors), errors)

    def test_callers_may_grant_pages_permissions_but_not_deploy(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            copy = self._copy_repo(Path(tmp))
            wf = copy / ".github/workflows/release.yml"
            wf.write_text(wf.read_text(encoding="utf-8") + "\n      # mode: release in a comment is fine\n", encoding="utf-8")
            self.assertEqual(repo_check.check_repository(copy), [])
            wf.write_text(wf.read_text(encoding="utf-8") + "\n      - uses: actions/deploy-pages\n", encoding="utf-8")
            errors = repo_check.check_repository(copy)
            self.assertTrue(any("only .github/workflows/pages.yml may build or deploy" in e for e in errors), errors)

    def test_rejects_a_deployer_that_could_publish_a_branch(self) -> None:
        cases = (
            ("    if: github.ref == 'refs/heads/main'\n", "", "must only run on refs/heads/main"),
            ("      group: repository-manual-pages\n", "      group: pages-${{ github.ref }}\n", "repository-manual-pages"),
            ("      cancel-in-progress: false\n", "      cancel-in-progress: true\n", "must not cancel"),
            ("      name: github-pages\n", "      name: preview\n", "github-pages environment"),
            ("          mode: release\n", "          mode: preview\n", "release mode"),
            ("          QUALIFICATION_HISTORY: required\n", "", "live report history"),
            ("on:\n  workflow_call:\n", "on:\n  workflow_call:\n  push:\n", "reusable only"),
            ("          ref: ${{ github.sha }}\n", "          ref: refs/tags/v0.0.0\n", "check out github.sha"),
            (
                "        uses: ./.pages-workflow-head/.github/actions/publish-versioned-reports\n",
                "        uses: ./.github/actions/publish-versioned-reports\n",
                "must not invoke ./.github/actions/ from the checked-out release tag",
            ),
        )
        for old, new, message in cases:
            with self.subTest(message=message), tempfile.TemporaryDirectory() as tmp:
                copy = self._copy_repo(Path(tmp))
                wf = copy / ".github/workflows/pages.yml"
                text = wf.read_text(encoding="utf-8")
                self.assertIn(old, text)
                wf.write_text(text.replace(old, new, 1), encoding="utf-8")
                errors = repo_check.check_repository(copy)
                self.assertTrue(any(message in err for err in errors), errors)

    def test_publish_versioned_reports_action_resolves_helper_from_action_path(self) -> None:
        action = (ROOT / ".github/actions/publish-versioned-reports/action.yml").read_text(encoding="utf-8")
        self.assertNotIn("$GITHUB_WORKSPACE/tools/protected_reports.py", action)
        self.assertIn('ACTION_REPO_ROOT="$(cd "$GITHUB_ACTION_PATH/../../.." && pwd)"', action)
        # Keep publish-versioned-reports free of nested actions with Post hooks because
        # pages.yml removes .pages-workflow-head before job cleanup runs; callers set up uv.
        self.assertNotIn("astral-sh/setup-uv@", action)
        for workflow_rel, use_marker in (
            (".github/workflows/manual.yml", "uses: ./.github/actions/publish-versioned-reports"),
            (".github/workflows/pages.yml", "uses: ./.pages-workflow-head/.github/actions/publish-versioned-reports"),
        ):
            workflow = (ROOT / workflow_rel).read_text(encoding="utf-8")
            self.assertIn("uses: astral-sh/setup-uv@36300bab3f61b84e19f32b6bd26b7897f3c7e951 # v10.4.2", workflow)
            self.assertIn("enable-cache: false", workflow)
            self.assertLess(workflow.index("astral-sh/setup-uv@"), workflow.index(use_marker))
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "release-workspace"
            head = workspace / ".pages-workflow-head"
            action_dir = head / ".github/actions/publish-versioned-reports"
            tools_dir = head / "tools"
            action_dir.mkdir(parents=True)
            tools_dir.mkdir(parents=True)
            shutil.copy2(ROOT / "tools/protected_reports.py", tools_dir / "protected_reports.py")
            proc = subprocess.run(
                [
                    "bash",
                    "-euo",
                    "pipefail",
                    "-c",
                    'ACTION_REPO_ROOT="$(cd "$GITHUB_ACTION_PATH/../../.." && pwd)" && '
                    'python3 "$ACTION_REPO_ROOT/tools/protected_reports.py" --help >/dev/null',
                ],
                cwd=workspace,
                env={"PATH": "/usr/bin:/bin:/usr/local/bin", "GITHUB_ACTION_PATH": str(action_dir)},
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_rejects_preview_and_release_triggers_that_bypass_main(self) -> None:
        cases = (
            (".github/workflows/manual-previews.yml", "  workflow_dispatch:\n", "  workflow_dispatch:\n  pull_request:\n",
             "only on workflow_run"),
            (".github/workflows/manual-previews.yml",
             "github.event.workflow_run.head_repository.full_name == github.repository", "true", "skip fork runs"),
            (".github/workflows/manual-previews.yml", "github.event.workflow_run.head_branch == 'main'", "true",
             "Qualify on main"),
            (".github/workflows/release.yml", "    branches: [main]\n", "    branches: [main, 'vera/**']\n",
             "push to main only"),
            (".github/workflows/release.yml", "    uses: ./.github/workflows/verify.yml\n", "    uses: ./.github/workflows/manual.yml\n",
             "Verify before releasing"),
        )
        for rel, old, new, message in cases:
            with self.subTest(message=message), tempfile.TemporaryDirectory() as tmp:
                copy = self._copy_repo(Path(tmp))
                wf = copy / rel
                text = wf.read_text(encoding="utf-8")
                self.assertIn(old, text)
                wf.write_text(text.replace(old, new, 1), encoding="utf-8")
                errors = repo_check.check_repository(copy)
                self.assertTrue(any(message in err for err in errors), errors)

    def test_verify_drops_closed_previews_and_skips_its_jobs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            copy = self._copy_repo(Path(tmp))
            wf = copy / ".github/workflows/verify.yml"
            text = wf.read_text(encoding="utf-8")
            wf.write_text(text.replace("edited, closed]", "edited]", 1), encoding="utf-8")
            errors = repo_check.check_repository(copy)
            self.assertTrue(any("pull_request closed" in e for e in errors), errors)
        with tempfile.TemporaryDirectory() as tmp:
            copy = self._copy_repo(Path(tmp))
            wf = copy / ".github/workflows/verify.yml"
            text = wf.read_text(encoding="utf-8")
            marker = "    name: Mock Verify -> Results -> Report smoke\n    if: github.event.action != 'closed'\n"
            self.assertIn(marker, text)
            wf.write_text(text.replace(marker, "    name: Mock Verify -> Results -> Report smoke\n", 1), encoding="utf-8")
            errors = repo_check.check_repository(copy)
            self.assertTrue(any("job 'smoke' must skip" in e for e in errors), errors)
        with tempfile.TemporaryDirectory() as tmp:
            copy = self._copy_repo(Path(tmp))
            wf = copy / ".github/workflows/verify.yml"
            text = wf.read_text(encoding="utf-8")
            wf.write_text(text.replace("  workflow_call:\n", "  push:\n    branches: [main]\n", 1), encoding="utf-8")
            errors = repo_check.check_repository(copy)
            self.assertTrue(any("must not run on push" in e for e in errors), errors)
            self.assertTrue(any("workflow_call" in e for e in errors), errors)

    def test_markdown_may_link_into_generated_report_history(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            copy = self._copy_repo(Path(tmp))
            shutil.rmtree(copy / "docs/reports", ignore_errors=True)
            self.assertEqual(repo_check.check_repository(copy), [])
            page = copy / "docs/qualification-history.md"
            page.write_text(page.read_text(encoding="utf-8") + "\n[gone](missing/index.html)\n", encoding="utf-8")
            errors = repo_check.check_repository(copy)
            self.assertTrue(any("missing/index.html" in e for e in errors), errors)

    def test_rejects_python_packaging_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            copy = self._copy_repo(Path(tmp))
            (copy / "pyproject.toml").write_text("[project]\nname = 'x'\n", encoding="utf-8")
            errors = repo_check.check_repository(copy)
            self.assertTrue(any("pyproject.toml" in err for err in errors), errors)

    def test_rejects_guideline_version_mismatch_and_missing_commit_hash(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            copy = self._copy_repo(Path(tmp))
            taskfile = copy / "Taskfile.yml"
            original = taskfile.read_text(encoding="utf-8")
            mutated, count = re.subn(
                r"(GUIDELINES_VERSION: ')v\d+\.\d+\.\d+(')",
                r"\g<1>v0.0.0\2",
                original,
            )
            self.assertEqual(count, 1)
            self.assertNotEqual(mutated, original)
            taskfile.write_text(mutated, encoding="utf-8")
            errors = repo_check.check_repository(copy)
            self.assertTrue(any("Guidelines tag mismatch" in err for err in errors), errors)

        with tempfile.TemporaryDirectory() as tmp:
            copy = self._copy_repo(Path(tmp))
            agents = copy / "AGENTS.md"
            agents.write_text(
                re.sub(r"`[0-9a-f]{40}`", "`deadbeef`", agents.read_text(encoding="utf-8")),
                encoding="utf-8",
            )
            errors = repo_check.check_repository(copy)
            self.assertTrue(any("40-character commit hash" in err for err in errors), errors)

    def test_rejects_broken_local_markdown_link_and_anchor(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            copy = self._copy_repo(Path(tmp))
            readme = copy / "README.md"
            readme.write_text(
                readme.read_text(encoding="utf-8")
                + "\nSee [missing](docs/does-not-exist.md) and [anchor](#nonexistent-heading).\n",
                encoding="utf-8",
            )
            errors = repo_check.check_repository(copy)
            self.assertTrue(any("Broken local link" in err for err in errors), errors)
            self.assertTrue(any("Broken local anchor" in err for err in errors), errors)

    def test_rejects_non_renovate_pip_compile_lock_header(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            copy = self._copy_repo(Path(tmp))
            lock = copy / "tools/manual/requirements.lock"
            lock.write_text(
                "# This file was autogenerated by uv via the following command:\n"
                "#    uv pip compile /tmp/requirements.in -o /tmp/requirements.lock\n",
                encoding="utf-8",
            )
            errors = repo_check.check_repository(copy)
            self.assertTrue(any("requirements.lock header" in err for err in errors), errors)

    def test_rejects_unpinned_container_tag_and_invalid_smoke_config(self) -> None:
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

        with tempfile.TemporaryDirectory() as tmp:
            copy = self._copy_repo(Path(tmp))
            (copy / "fixtures/smoke-mock-config.json").write_text('{"format": "bad"}\n', encoding="utf-8")
            errors = repo_check.check_repository(copy)
            self.assertTrue(any("livingproof-verifier-config/2.0.0" in err for err in errors), errors)

    def test_rejects_merge_group_skipping_required_jobs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            copy = self._copy_repo(Path(tmp))
            wf = copy / ".github/workflows/verify.yml"
            wf.write_text(
                wf.read_text(encoding="utf-8").replace(
                    '"merge_group":["release-candidate"]',
                    '"merge_group":["release-candidate","smoke"]',
                ),
                encoding="utf-8",
            )
            errors = repo_check.check_repository(copy)
            self.assertTrue(any("must not skip" in err for err in errors), errors)

    def test_rejects_setup_uv_cache_in_check_job(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            copy = self._copy_repo(Path(tmp))
            wf = copy / ".github/workflows/verify.yml"
            wf.write_text(
                wf.read_text(encoding="utf-8").replace("          enable-cache: false\n", ""),
                encoding="utf-8",
            )
            errors = repo_check.check_repository(copy)
            self.assertTrue(any("enable-cache: false" in err for err in errors), errors)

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

        # Any failing, cancelled, or skipped verification job must fail the gate on PR and merge_group.
        for event in ("pull_request", "merge_group"):
            for bad in ("failure", "cancelled", "skipped"):
                for job in ("check", "smoke", "manual"):
                    broken = dict(all_ok, **{job: bad})
                    self.assertFalse(
                        _evaluate_gate(broken, required, allowed_skips, event)[0],
                        f"{event} {job}={bad}",
                    )

    def test_junit_runner_records_pass_fail_error_skip_and_subtests(self) -> None:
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
                "        self.assertEqual(1, 2)\n"
                "    def test_err(self):\n"
                "        raise RuntimeError('boom')\n"
                "    @unittest.skip('expected skip')\n"
                "    def test_skip(self):\n"
                "        pass\n"
                "    def test_subtests(self):\n"
                "        for val in (1, 2):\n"
                "            with self.subTest(val=val):\n"
                "                self.assertEqual(val, 1)\n",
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
            self.assertEqual(suite.attrib["tests"], "6")
            self.assertEqual(suite.attrib["failures"], "2")
            self.assertEqual(suite.attrib["errors"], "1")
            self.assertEqual(suite.attrib["skipped"], "1")
            self.assertEqual(len(suite.findall("./testcase/failure")), 2)
            self.assertEqual(len(suite.findall("./testcase/error")), 1)
            self.assertEqual(len(suite.findall("./testcase/skipped")), 1)


if __name__ == "__main__":
    unittest.main()
