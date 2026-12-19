# SPDX-License-Identifier: Apache-2.0
"""Tests for tools/manual/prepare_reports.py, the published report history."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from collections.abc import Sequence
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools/manual"))

import prepare_reports  # noqa: E402

RUN_A = "01a28307-d921-7318-907d-1b117b2ceed0"
RUN_B = "01a2830a-6b73-7edc-9a25-3cbffda15e3a"


class FakeTools:
    """Stands in for livingproof-results-github-actions and livingproof-reporter."""

    def __init__(self, items: list[dict] | None = None, runs: list[dict] | None = None, fail: str = "") -> None:
        self.calls: list[tuple[list[str], dict[str, str]]] = []
        self.items = items if items is not None else [
            {"name": f"livingproof-results-{RUN_A}-r1", "workflow_run_id": 50006281429,
             "head_sha": "682d33d4c98b082ecde773fa97e0add51df862bc", "event": "workflow_dispatch"},
            {"name": f"livingproof-results-{RUN_B}-r1", "workflow_run_id": 50006281429,
             "head_sha": "682d33d4c98b082ecde773fa97e0add51df862bc", "event": "workflow_dispatch"},
        ]
        self.runs = runs if runs is not None else [
            {"id": RUN_A, "verdict": "PASS", "trial": {"name": "mock-mock"}, "started_at": "2026-12-17T08:04:19Z"},
            {"id": RUN_B, "verdict": "PASS", "trial": {"name": "g1-mujoco-walk-hallway"},
             "started_at": "2026-12-17T08:07:07Z"},
        ]
        self.fail = fail

    def __call__(self, args: Sequence[str], env: dict[str, str]) -> str:
        args = list(args)
        self.calls.append((args, dict(env)))
        command = args[2] if args[1] == "-m" else args[1]
        if command == self.fail:
            raise prepare_reports.HistoryError(f"{command} failed: simulated")
        if command == "list":
            return json.dumps({"items": self.items, "total": len(self.items)})
        if command == "load":
            out = Path(args[args.index("--output") + 1])
            (out / "runs").mkdir(parents=True)
            (out / "index.json").write_text(
                json.dumps({"count": len(self.runs), "more_available": False, "runs": self.runs}),
                encoding="utf-8",
            )
            return "{}"
        if command == "livingproof_evaluator_mcp.review_history":
            out = Path(args[args.index("--output") + 1])
            out.mkdir(parents=True)
            (out / "index.html").write_text("<html>viewer</html>", encoding="utf-8")
            (out / "index.json").write_text("{}", encoding="utf-8")
            return str(out)
        raise AssertionError(f"unexpected command {args}")


class PrepareReportsTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.out = self.tmp / "docs/reports"
        patcher = mock.patch.object(prepare_reports, "tool", side_effect=lambda name: name)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self._tmp.cleanup)

    def _prepare(self, env: dict[str, str], tools: FakeTools | None = None) -> prepare_reports.History:
        return prepare_reports.prepare(self.out, env=env, runner=tools or FakeTools())

    def test_live_history_loads_assembles_and_links_every_run(self) -> None:
        tools = FakeTools()
        history = self._prepare(
            {"GH_TOKEN": "t", "QUALIFICATION_HISTORY": "required",
             "GITHUB_REPOSITORY": "Living-Proof-Labs/release-qualification"},
            tools,
        )
        self.assertEqual(history.status, "live")
        self.assertEqual(
            [c[0][2] if c[0][1] == "-m" else c[0][1] for c in tools.calls],
            ["list", "load", "livingproof_evaluator_mcp.review_history"],
        )
        history_args = tools.calls[2][0]
        self.assertEqual(history_args[history_args.index("--repo") + 1], "Living-Proof-Labs/release-qualification")
        self.assertEqual(history_args[history_args.index("--public-report-root") + 1], prepare_reports.PUBLIC_HISTORY_ROOT)
        self.assertEqual(
            history_args[history_args.index("--submission-workflow") + 1],
            "https://github.com/Living-Proof-Labs/release-qualification/actions/workflows/submit-review.yml",
        )
        self.assertEqual(history_args[history_args.index("--original-workflow") + 1], ".github/workflows/qualify.yml")
        self.assertEqual(history_args[history_args.index("--site-prefix") + 1], prepare_reports.REVIEW_SITE_PREFIX)
        list_args, load_args = tools.calls[0][0], tools.calls[1][0]
        for args in (list_args, load_args):
            self.assertIn("Living-Proof-Labs/release-qualification", args)
            self.assertEqual(args[args.index("--workflow") + 1], "qualify.yml")
            self.assertEqual(args[args.index("--prefix") + 1], "livingproof-results-")
            self.assertNotIn("--include-pull-requests", args)
        self.assertEqual(load_args[load_args.index("--limit") + 1], str(prepare_reports.DEFAULT_LIMIT))
        self.assertTrue(all(env.get("GH_TOKEN") == "t" for _, env in tools.calls))
        self.assertTrue((self.out / "history/index.html").is_file())
        page = (self.out / "index.html").read_text(encoding="utf-8")
        for run_id in (RUN_A, RUN_B):
            self.assertIn(f'href="history/index.html#run={run_id}"', page)
        self.assertIn("actions/runs/50006281429", page)
        self.assertIn('href="history/index.html"', page)
        # Newest first.
        self.assertLess(page.index("g1-mujoco-walk-hallway</code></td><td>PASS"), page.index("mock-mock</code></td><td>PASS"))

    def test_summarizes_the_recorded_last_passing_set(self) -> None:
        self._prepare({"GH_TOKEN": "t"})
        recorded = json.loads((ROOT / "qualification/last-passing.json").read_text(encoding="utf-8"))
        copied = json.loads((self.out / "last-passing.json").read_text(encoding="utf-8"))
        self.assertEqual(copied, recorded)
        page = (self.out / "index.html").read_text(encoding="utf-8")
        self.assertIn("Last passing set", page)
        self.assertIn(recorded["run"]["url"], page)
        self.assertIn(recorded["image"]["ref"], page)
        for combo in recorded["combinations"]:
            self.assertIn(combo["id"], page)

    def test_without_a_token_auto_writes_a_placeholder_and_calls_nothing(self) -> None:
        tools = FakeTools()
        history = self._prepare({}, tools)
        self.assertEqual(history.status, "placeholder")
        self.assertEqual(tools.calls, [])
        self.assertFalse((self.out / "history").exists())
        page = (self.out / "index.html").read_text(encoding="utf-8")
        self.assertIn("Built without a GitHub token", page)
        self.assertIn("actions/workflows/qualify.yml", page)
        self.assertNotIn("history/index.html", page)

    def test_required_without_a_token_fails(self) -> None:
        with self.assertRaises(prepare_reports.HistoryError):
            self._prepare({"QUALIFICATION_HISTORY": "required"})

    def test_offline_ignores_the_token(self) -> None:
        tools = FakeTools()
        history = self._prepare({"GH_TOKEN": "t", "QUALIFICATION_HISTORY": "offline"}, tools)
        self.assertEqual(history.status, "placeholder")
        self.assertEqual(tools.calls, [])

    def test_auto_falls_back_when_a_tool_fails_and_leaves_no_partial_viewer(self) -> None:
        for failing in ("list", "load", "livingproof_evaluator_mcp.review_history"):
            with self.subTest(failing=failing):
                history = self._prepare({"GH_TOKEN": "t"}, FakeTools(fail=failing))
                self.assertEqual(history.status, "placeholder")
                self.assertFalse((self.out / "history").exists())
                self.assertIn("could not be loaded", (self.out / "index.html").read_text(encoding="utf-8"))

    def test_required_fails_when_a_tool_fails(self) -> None:
        for failing in ("list", "load", "livingproof_evaluator_mcp.review_history"):
            with self.subTest(failing=failing), self.assertRaises(prepare_reports.HistoryError):
                self._prepare({"GH_TOKEN": "t", "QUALIFICATION_HISTORY": "required"}, FakeTools(fail=failing))

    def test_no_stored_results_is_an_empty_history_not_an_error(self) -> None:
        tools = FakeTools(items=[])
        history = self._prepare({"GH_TOKEN": "t", "QUALIFICATION_HISTORY": "required"}, tools)
        self.assertEqual(history.status, "empty")
        self.assertEqual([c[0][1] for c in tools.calls], ["list"])
        self.assertIn("No unexpired Qualify results", (self.out / "index.html").read_text(encoding="utf-8"))

    def test_rejects_an_unknown_mode(self) -> None:
        with self.assertRaises(SystemExit):
            self._prepare({"QUALIFICATION_HISTORY": "sometimes"})

    def test_replaces_a_previous_output_directory(self) -> None:
        self.out.mkdir(parents=True)
        (self.out / "stale.html").write_text("old", encoding="utf-8")
        self._prepare({})
        self.assertFalse((self.out / "stale.html").exists())
        self.assertTrue((self.out / "index.html").is_file())

    def test_escapes_untrusted_run_fields(self) -> None:
        runs = [{"id": RUN_A, "verdict": "<b>PASS</b>", "trial": {"name": "<script>x</script>"},
                 "started_at": "2026"}]
        self._prepare({"GH_TOKEN": "t"}, FakeTools(runs=runs))
        page = (self.out / "index.html").read_text(encoding="utf-8")
        self.assertNotIn("<script>x</script>", page)
        self.assertIn("&lt;script&gt;x&lt;/script&gt;", page)
        self.assertIn("&lt;b&gt;PASS&lt;/b&gt;", page)

    def test_main_returns_nonzero_on_a_required_failure(self) -> None:
        with mock.patch.dict("os.environ", {"QUALIFICATION_HISTORY": "required"}, clear=True):
            self.assertEqual(prepare_reports.main(["--output", str(self.out)]), 1)


if __name__ == "__main__":
    unittest.main()
