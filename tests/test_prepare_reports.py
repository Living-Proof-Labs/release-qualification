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
            (out / "index.html").write_text("<html><title>Living Proof Labs capability report</title>viewer</html>", encoding="utf-8")
            (out / "index.json").write_text("{}", encoding="utf-8")
            (out / "style.css").write_text("", encoding="utf-8")
            for run in self.runs:
                page = out / "run" / run["id"]
                page.mkdir(parents=True)
                (page / "index.html").write_text("run page", encoding="utf-8")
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
        historical = mock.patch("historical_reviews.restore_reviewed_baselines", return_value=[])
        historical.start()
        self.addCleanup(historical.stop)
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
        self.assertEqual(history_args[history_args.index("--public-report-root") + 1], prepare_reports.PUBLIC_REPORTS_ROOT)
        self.assertFalse(prepare_reports.PUBLIC_REPORTS_ROOT.endswith("/history"))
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
        # The viewer itself is docs/reports/index.html, with no summary page in front.
        page = (self.out / "index.html").read_text(encoding="utf-8")
        self.assertEqual(page, "<html><title>Living Proof Labs capability report</title>viewer</html>")
        self.assertTrue((self.out / "index.json").is_file())
        self.assertTrue((self.out / "style.css").is_file())
        self.assertNotIn("Last passing set", page)
        self.assertNotIn("Open the report viewer", page)
        # The former docs/reports/history/ address redirects, keeping #run= deep links.
        legacy = (self.out / "history/index.html").read_text(encoding="utf-8")
        self.assertIn('location.replace("../index.html" + location.search + location.hash)', legacy)
        for run_id in (RUN_A, RUN_B):
            self.assertTrue((self.out / "run" / run_id / "index.html").is_file())
            moved = (self.out / "history/run" / run_id / "index.html").read_text(encoding="utf-8")
            self.assertIn(f'"../../../run/{run_id}/index.html" + location.search + location.hash', moved)

    def test_copies_the_recorded_last_passing_set_beside_the_viewer(self) -> None:
        self._prepare({"GH_TOKEN": "t"})
        recorded = json.loads((ROOT / "qualification/last-passing.json").read_text(encoding="utf-8"))
        copied = json.loads((self.out / "last-passing.json").read_text(encoding="utf-8"))
        self.assertEqual(copied, recorded)
        # The recorded set is no longer rendered as a summary table in front of the viewer.
        page = (self.out / "index.html").read_text(encoding="utf-8")
        self.assertNotIn("Last passing set", page)

    def test_without_a_token_auto_writes_a_placeholder_and_calls_nothing(self) -> None:
        tools = FakeTools()
        history = self._prepare({}, tools)
        self.assertEqual(history.status, "placeholder")
        self.assertEqual(tools.calls, [])
        self.assertFalse((self.out / "history").exists())
        page = (self.out / "index.html").read_text(encoding="utf-8")
        self.assertIn("Built without a GitHub token", page)
        self.assertIn("standalone report viewer", page)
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
                self.assertFalse((self.out / "run").exists())
                self.assertFalse((self.out / "style.css").exists())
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

    def test_placeholder_escapes_the_note(self) -> None:
        history = prepare_reports.History(status="placeholder", note="<script>x</script>")
        page = prepare_reports.render_placeholder(history)
        self.assertNotIn("<script>x</script>", page)
        self.assertIn("&lt;script&gt;x&lt;/script&gt;", page)

    def test_main_returns_nonzero_on_a_required_failure(self) -> None:
        with mock.patch.dict("os.environ", {"QUALIFICATION_HISTORY": "required"}, clear=True):
            self.assertEqual(prepare_reports.main(["--output", str(self.out)]), 1)

    def test_default_runner_reports_error_line_after_progress_lines(self) -> None:
        fake_proc = mock.Mock(
            returncode=1,
            stdout="",
            stderr=(
                "GitHub artifact 17358765166 download attempt 1/6: HTTP 200\n"
                "Error: Run folder failed verification: UNSUPPORTED\n"
            ),
        )
        with mock.patch("subprocess.run", return_value=fake_proc):
            with self.assertRaisesRegex(
                prepare_reports.HistoryError,
                "Error: Run folder failed verification: UNSUPPORTED",
            ):
                prepare_reports.default_runner(["livingproof-results-github-actions", "load"], {})


if __name__ == "__main__":
    unittest.main()
