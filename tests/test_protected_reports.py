# SPDX-License-Identifier: Apache-2.0
from __future__ import annotations

import json
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import protected_reports as pr

BASE = "https://docs.livingprooflabs.com/release-qualification/"
RUN1 = "01a291eb-b93e-7296-8c99-6a0a54cae371"
RUN2 = "01a291eb-b93e-7296-8c99-6a0a54cae372"


def run(identifier, version="17.8.3", branch="main", status="completed"):
    return {
        "id": identifier,
        "head_branch": branch,
        "head_repository": {"full_name": pr.REPOSITORY},
        "head_sha": "sha-" + version,
        "event": "workflow_dispatch",
        "status": status,
        "conclusion": "success" if status == "completed" else None,
    }


def artifact(identifier=RUN1, expired=False, revision=1):
    return {
        "id": revision,
        "name": f"livingproof-results-{identifier}-r{revision}",
        "expired": expired,
        "size_in_bytes": 10,
    }


def template_pr(number, body, merged=True, sha=None):
    return {
        "number": number,
        "body": body,
        "merged_at": "2026-12-31T00:00:00Z" if merged else None,
        "merge_commit_sha": sha or f"merge-{number}",
        "head": {"sha": f"head-{number}"},
    }


class FakeClient:
    token = ""

    def __init__(self):
        self.open = []
        self.closed = []
        self.releases = []
        self.runs = []
        self.artifacts = {}

    def pages(self, path, key=None):
        if path == f"repos/{pr.TEMPLATE}/pulls?state=open":
            return self.open
        if path == f"repos/{pr.TEMPLATE}/pulls?state=closed":
            return self.closed
        if path == f"repos/{pr.TEMPLATE}/tags":
            return [
                {"name": "v2.1.0", "commit": {"sha": "latest"}},
                {"name": "v2.0.0", "commit": {"sha": "old"}},
            ]
        if path == f"repos/{pr.TEMPLATE}/releases":
            return self.releases
        if path.startswith(f"repos/{pr.REPOSITORY}/actions/workflows/"):
            return self.runs
        raise AssertionError(path)

    def get(self, path, missing_ok=False):
        if path == f"repos/{pr.REPOSITORY}":
            return {"default_branch": "main"}
        if path == f"repos/{pr.TEMPLATE}/compare/v2.0.0...v2.1.0":
            return {
                "commits": [
                    {"sha": "latest", "commit": {"message": "feat: release (#2)"}}
                ],
                "total_commits": 1,
            }
        if path.startswith(f"repos/{pr.TEMPLATE}/compare/"):
            return {"status": "diverged" if "untagged" in path else "ahead"}
        prefix = f"repos/{pr.REPOSITORY}/actions/runs/"
        if path.startswith(prefix):
            identifier = int(path[len(prefix) :].split("/")[0])
            items = self.artifacts.get(identifier, [])
            return {"total_count": len(items), "artifacts": items}
        raise AssertionError(path)

    def file(self, repository, path, ref):
        if repository == pr.REPOSITORY and ref.startswith("sha-"):
            return f"env:\n  RUNTIME: ghcr.io/living-proof-labs/livingproof:{ref[4:]}\n"
        return None


class ProtectedTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.last = self.root / "last-passing.json"
        self.last.write_text(
            json.dumps(
                {
                    "image": {"ref": "ghcr.io/living-proof-labs/livingproof:17.8.3"},
                    "run": {"id": "10"},
                }
            )
        )
        self.client = FakeClient()

    def test_combines_open_tagged_and_last_passing_citations(self):
        c = self.client
        c.open = [
            template_pr(3, f"[proof]({BASE}reports/17.9.34/index.html)", merged=False)
        ]
        c.closed = [
            template_pr(
                2,
                f"livingproof 17.9.33 is qualified: {BASE}docs/reports/index.html#run={RUN1}",
            ),
            template_pr(1, f"{BASE}reports/17.8.3/index.html"),
            template_pr(4, f"{BASE}reports/17.0.0/index.html", merged=False),
            template_pr(5, f"{BASE}reports/17.1.0/index.html", sha="untagged"),
        ]
        c.releases = [
            {"tag_name": "v2.1.0", "body": f"{BASE}reports/17.9.32/", "draft": False},
            {"tag_name": "v3.0.0", "body": f"{BASE}reports/99.0.0/", "draft": True},
        ]
        state = pr.compute_protected(c, self.last)
        self.assertEqual(state["versions"], ["17.9.34", "17.9.33", "17.9.32", "17.8.3"])
        self.assertIn("qualification/last-passing.json", state["sources"]["17.8.3"])

    def test_resolves_legacy_links(self):
        c = self.client
        c.open = [
            template_pr(3, f"{BASE}docs/reports/index.html#run={RUN1}", merged=False)
        ]
        c.runs = [run(10, "17.9.1")]
        c.artifacts[10] = [artifact()]
        self.assertEqual(
            pr.compute_protected(c, self.last)["versions"], ["17.9.1", "17.8.3"]
        )

    def test_ignores_other_sites_and_general_pages(self):
        text = (
            f"https://docs.livingprooflabs.com/other/reports/1.0.0/ {BASE}version.html"
        )
        self.assertEqual(pr.citations(text), (set(), set(), False))

    def test_unreadable_sources_fail(self):
        with (
            mock.patch.object(
                self.client, "pages", side_effect=pr.PublishError("unavailable")
            ),
            self.assertRaises(pr.PublishError),
        ):
            pr.compute_protected(self.client, self.last)
        self.last.write_text("{}")
        with self.assertRaises(pr.PublishError):
            pr.compute_protected(self.client, self.last)

    def test_selects_stored_default_branch_results(self):
        c = self.client
        c.runs = [run(20), run(10), run(30, branch="feature")]
        c.artifacts = {
            20: [artifact(RUN2)],
            10: [artifact(revision=1), artifact(revision=2)],
            30: [artifact()],
        }
        stored = pr.Stored(c)
        selected, artifacts = stored.find("17.8.3", "10")
        self.assertEqual(selected["id"], 10)
        self.assertEqual([a["name"][-3:] for a in artifacts], ["-r2"])
        self.assertEqual(stored.find("17.8.3")[0]["id"], 20)

    def test_expired_or_missing_stored_results_fail(self):
        c = self.client
        c.runs = [run(10)]
        c.artifacts = {10: [artifact(), artifact(RUN2, expired=True)]}
        with self.assertRaisesRegex(pr.PublishError, "expired"):
            pr.Stored(c).find("17.8.3")
        c.artifacts = {}
        with self.assertRaisesRegex(pr.PublishError, "no stored results"):
            pr.Stored(c).find("17.8.3")

    def make_reports(self, directory, versions):
        reports = directory / "reports"
        reports.mkdir(parents=True, exist_ok=True)
        for version in versions:
            folder = reports / version
            folder.mkdir(exist_ok=True)
            for name in (
                "index.html",
                "index.json",
                "files.json",
                "evidence-manifest.json",
            ):
                (folder / name).write_text("{}")
        catalog = {"format": pr.FORMAT, "versions": {v: {"count": 1} for v in versions}}
        (reports / "index.json").write_text(json.dumps(catalog))
        return reports

    def test_check_fails_when_protected_report_is_missing(self):
        reports = self.make_reports(self.root, ["17.9.33"])
        pr.check({"versions": ["17.9.33"]}, reports)
        with self.assertRaisesRegex(pr.PublishError, "17.8.3"):
            pr.check({"versions": ["17.9.33", "17.8.3"]}, reports)
        (reports / "17.9.33" / "evidence-manifest.json").unlink()
        with self.assertRaises(pr.PublishError):
            pr.check({"versions": ["17.9.33"]}, reports)

    def test_prepare_restores_only_missing_versions(self):
        previous = {
            "format": pr.FORMAT,
            "versions": {"17.9.33": {}},
            "workflow": f"{pr.REPOSITORY}:{pr.WORKFLOW}",
            "through_run": 100,
            "pending_runs": [99],
        }
        calls = []

        def publish(stored, version, state, output, work, **kwargs):
            calls.append(version)
            self.assertEqual(kwargs["previous_site"], BASE)
            self.make_reports(output.parent, ["17.9.33", version])

        work = self.root / "work"
        with (
            mock.patch.object(pr, "read_previous", return_value=previous),
            mock.patch.object(pr, "publish_stored", side_effect=publish),
            mock.patch.object(pr, "start_server", return_value="http://127.0.0.1:1/"),
        ):
            self.assertEqual(
                pr.prepare(self.client, {"versions": ["17.9.33"]}, BASE, work), BASE
            )
            self.assertEqual(calls, [])
            url = pr.prepare(
                self.client, {"versions": ["17.8.3", "17.9.33"]}, BASE, work
            )
        self.assertEqual(url, "http://127.0.0.1:1/")
        self.assertEqual(calls, ["17.8.3"])
        catalog = json.loads(
            (work / "previous-site" / "reports" / "index.json").read_text()
        )
        self.assertEqual(catalog["through_run"], 100)
        self.assertEqual(catalog["pending_runs"], [99])

    def test_first_publication_keeps_recent_and_unfinished_runs_pending(self):
        c = self.client
        c.runs = [
            run(40, "17.9.34", status="in_progress"),
            run(30, "17.9.33"),
            run(29, "17.9.33"),
            run(20, "17.9.32"),
            run(10, "17.8.3"),
        ]
        c.artifacts = {i: [artifact()] for i in (30, 29, 20, 10)}
        state = pr.initial_workflow_state(pr.Stored(c))
        self.assertEqual(state["through_run"], 40)
        self.assertEqual(state["pending_runs"], [20, 30, 40])

    def test_restore_failure_stops_before_serving(self):
        with (  # noqa: SIM117
            mock.patch.object(pr, "read_previous", return_value=None),
            mock.patch.object(
                pr,
                "publish_stored",
                side_effect=pr.PublishError("missing stored result"),
            ),
            mock.patch.object(pr, "start_server") as server,
        ):
            with self.assertRaises(pr.PublishError):
                pr.prepare(
                    self.client, {"versions": ["17.8.3"]}, BASE, self.root / "work"
                )
        server.assert_not_called()

    def test_local_server_serves_restored_reports(self):
        root = self.root / "site"
        self.make_reports(root, ["17.8.3"])
        url = pr.start_server(root, self.root)
        try:
            self.assertIn("17.8.3", pr.read_previous(url)["versions"])
        finally:
            pr.stop_server(self.root)
        self.assertFalse((self.root / "server.pid").exists())


class WorkflowTests(unittest.TestCase):
    def test_deployment_uses_shared_action_and_requires_protection(self):
        pages = (ROOT / ".github/workflows/pages.yml").read_text()
        action = (
            ROOT / ".github/actions/publish-versioned-reports/action.yml"
        ).read_text()
        checkout_head = pages.index("path: .pages-workflow-head")
        publish = pages.index("uses: ./.pages-workflow-head/.github/actions/publish-versioned-reports")
        cleanup = pages.index("rm -rf .pages-workflow-head")
        self.assertLess(pages.index("/build-manual@"), checkout_head)
        self.assertLess(checkout_head, publish)
        self.assertLess(publish, cleanup)
        self.assertLess(cleanup, pages.index("/publish-pr-previews@"))
        self.assertLess(publish, pages.index("/deploy-pages@"))
        self.assertNotIn("continue-on-error", pages)
        self.assertNotIn("continue-on-error", action)

        positions = [
            action.index('tools/protected_reports.py" ' + command)
            for command in ("install", "protect", "prepare")
        ]
        first_action = action.index("Living-Proof-Labs/report-action@")
        self.assertLess(positions[0], positions[1])
        self.assertLess(positions[1], positions[2])
        self.assertLess(positions[2], first_action)
        self.assertLess(
            action.rindex("Living-Proof-Labs/report-action@"),
            action.index('tools/protected_reports.py" check'),
        )
        self.assertIn(
            "versioned-workflow: Living-Proof-Labs/release-qualification:qualify.yml",
            action,
        )
        self.assertIn("rolling-viewer: artifacts/manual/html/docs/reports", action)
        self.assertEqual(action.count("keep-versions: '3'"), 2)
        self.assertEqual(action.count("compress-trial-data: 'true'"), 2)
        self.assertEqual(action.count("max-site-size-mb: '950'"), 2)
        self.assertEqual(action.count("steps.protected.outputs.versions"), 2)
        pins = re.findall(r"uses:\s*Living-Proof-Labs/report-action@([^\s]+)", action)
        self.assertEqual(len(pins), 2)
        for pin in pins:
            self.assertRegex(pin, r"^[0-9a-f]{40}$")

        preview = (ROOT / ".github/workflows/manual.yml").read_text()
        self.assertIn("uses: ./.github/actions/publish-versioned-reports", preview)
        self.assertIn("overwrite: true", preview)
        self.assertIn("/pr-preview.tar", preview)
        self.assertNotIn(
            "livingproof_evaluator_mcp.versioned_reports",
            (ROOT / "Taskfile.yml").read_text(),
        )


class InstallTests(unittest.TestCase):
    def test_parses_exact_pins_and_detects_missing_version_only(self):
        reqs = [
            "livingproof==17.9.33",
            "livingproof_reporter[extra]==5.22.1; python_version >= '3.12'",
            "click>=8.0",
        ]
        self.assertEqual(
            pr.parse_exact_pins(reqs),
            {"livingproof": "17.9.33", "livingproof-reporter": "5.22.1"},
        )
        missing_version = (
            "error: No solution found when resolving dependencies\n"
            "  cause: Because there is no version of livingproof-reporter==5.22.1 "
            "and you require livingproof-reporter==5.22.1, we can conclude that "
            "your requirements are unsatisfiable.\n"
        )
        self.assertTrue(pr.is_missing_pinned_version(reqs, missing_version))
        missing_with_extra = (
            "error: No solution found when resolving dependencies\n"
            "  cause: Because there is no version of livingproof-reporter[extra]==5.22.1 "
            "and you require livingproof-reporter[extra]==5.22.1, we can conclude that "
            "your requirements are unsatisfiable.\n"
        )
        self.assertTrue(pr.is_missing_pinned_version(reqs, missing_with_extra))
        missing_pkg = (
            "error: No solution found when resolving dependencies\n"
            "  cause: Because livingproof-reporter was not found in the package registry "
            "and you require livingproof-reporter==5.22.1, we can conclude that "
            "your requirements are unsatisfiable.\n"
        )
        self.assertTrue(pr.is_missing_pinned_version(reqs, missing_pkg))
        wrong_version = (
            "  cause: Because there is no version of livingproof-reporter==9.9.9 "
            "and you require livingproof-reporter==9.9.9.\n"
        )
        self.assertFalse(pr.is_missing_pinned_version(reqs, wrong_version))
        conflict = (
            "error: No solution found when resolving dependencies\n"
            "  cause: Because livingproof-reporter==5.22.1 depends on "
            "livingproof-results>=4.11.0 and you require livingproof-results==4.0.0.\n"
        )
        self.assertFalse(pr.is_missing_pinned_version(reqs, conflict))

    def test_retries_missing_exact_pin_with_refresh_then_succeeds(self):
        calls = []
        sleeps = []
        missing_stderr = (
            "error: No solution found when resolving dependencies\n"
            "  cause: Because there is no version of livingproof-reporter==5.22.1 "
            "and you require livingproof-reporter==5.22.1, we can conclude that "
            "your requirements are unsatisfiable.\n"
        )

        def fake_run(cmd, **kwargs):
            calls.append(cmd)
            if len(calls) < 3:
                return mock.Mock(returncode=1, stdout="", stderr=missing_stderr)
            return mock.Mock(returncode=0, stdout="Installed 4 packages\n", stderr="")

        pr.install_packages(
            Path("/tmp/venv/bin/python"),
            ["livingproof==17.9.33", "livingproof-reporter==5.22.1"],
            attempts=4,
            delays=(5.0, 10.0),
            runner=fake_run,
            sleeper=sleeps.append,
        )
        self.assertEqual(len(calls), 3)
        self.assertEqual(sleeps, [5.0, 10.0])
        for cmd in calls:
            self.assertIn("--refresh", cmd)
            self.assertIn("--python", cmd)

    def test_fails_after_bounded_retries_when_version_stays_missing(self):
        calls = []
        sleeps = []
        missing_stderr = (
            "  cause: Because there is no version of livingproof-reporter==5.22.1 "
            "and you require livingproof-reporter==5.22.1.\n"
        )

        def fake_run(cmd, **kwargs):
            calls.append(cmd)
            return mock.Mock(returncode=1, stdout="", stderr=missing_stderr)

        with self.assertRaises(pr.PublishError):
            pr.install_packages(
                Path("/tmp/venv/bin/python"),
                ["livingproof-reporter==5.22.1"],
                attempts=3,
                delays=(1.0, 2.0),
                runner=fake_run,
                sleeper=sleeps.append,
            )
        self.assertEqual(len(calls), 3)
        self.assertEqual(sleeps, [1.0, 2.0])

    def test_fails_immediately_on_dependency_conflict(self):
        calls = []
        sleeps = []
        conflict_stderr = (
            "error: No solution found when resolving dependencies\n"
            "  cause: Because livingproof-reporter==5.22.1 depends on "
            "livingproof-results>=4.11.0 and you require livingproof-results==4.0.0.\n"
        )

        def fake_run(cmd, **kwargs):
            calls.append(cmd)
            return mock.Mock(returncode=1, stdout="", stderr=conflict_stderr)

        with self.assertRaises(pr.PublishError):
            pr.install_packages(
                Path("/tmp/venv/bin/python"),
                ["livingproof-reporter==5.22.1", "livingproof-results==4.0.0"],
                attempts=5,
                delays=(1.0,),
                runner=fake_run,
                sleeper=sleeps.append,
            )
        self.assertEqual(len(calls), 1)
        self.assertEqual(sleeps, [])

    def test_cli_install_subcommand_invokes_installer(self):
        with mock.patch.object(
            pr, "install_packages", side_effect=pr.PublishError("boom")
        ) as mocked:
            code = pr.main(
                ["install", "--python", "/tmp/py", "--attempts", "2", "pkg==1.0.0"]
            )
        self.assertEqual(code, 1)
        mocked.assert_called_once_with(Path("/tmp/py"), ["pkg==1.0.0"], attempts=2)


if __name__ == "__main__":
    unittest.main()
