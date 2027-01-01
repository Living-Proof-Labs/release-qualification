# SPDX-License-Identifier: Apache-2.0
"""Unit tests for tools/report_size.py and its workflow wiring."""

from __future__ import annotations

import json
import os
import random
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import report_size as rs  # noqa: E402


def _write(path: Path, data: bytes | str) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = data.encode("utf-8") if isinstance(data, str) else data
    path.write_bytes(raw)
    return len(raw)


def _make_run(
    viewer: Path,
    run_id: str,
    *,
    verdict: str = "PASS",
    automated_verdict: str | None = None,
    simulator: str = "mujoco",
    files: dict[str, tuple[bytes | str, str, str]] | None = None,
    extra_artifacts: list[dict[str, object]] | None = None,
) -> dict[str, int]:
    """Create runs/<run_id>/ with run.json and declared artifacts; return {rel: size}."""
    run_dir = viewer / "runs" / run_id
    sizes: dict[str, int] = {}
    artifacts: list[dict[str, object]] = []
    for rel, (content, media_type, role) in (files or {}).items():
        size = _write(run_dir / rel, content)
        sizes[rel] = size
        artifacts.append(
            {
                "path": rel,
                "media_type": media_type,
                "role": role,
                "size_bytes": size,
            }
        )
    if extra_artifacts:
        artifacts.extend(extra_artifacts)
    manifest: dict[str, object] = {
        "id": run_id,
        "verdict": verdict,
        "provenance": {"simulator": {"name": simulator}},
        "artifacts": artifacts,
    }
    if automated_verdict is not None:
        manifest["automated_verdict"] = automated_verdict
    sizes["run.json"] = _write(run_dir / "run.json", json.dumps(manifest))
    return sizes


class ReportSizeTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_measures_sections_categories_verdicts_simulators_and_estimates(self) -> None:
        site = self.root / "site"
        _write(site / "index.html", "<html>manual</html>")
        _write(site / "docs" / "style.css", "body { color: black; }")

        rolling = site / "docs" / "reports"
        _write(rolling / "index.json", json.dumps({"runs": []}))
        _write(rolling / "index.html", "<html><head><meta charset='utf-8'></head></html>")
        _make_run(
            rolling,
            "run-roll-pass",
            verdict="PASS",
            simulator="mujoco",
            files={
                "clip.webm": (b"V" * 2_000, "video/webm", "video"),
                "obs/detail.json": (json.dumps({"x": "a" * 30_000}), "application/json", "file"),
            },
        )

        v_new = site / "reports" / "17.9.37"
        _write(v_new / "index.json", json.dumps({"runs": ["runs/run-pass-cited/run.json"]}))
        _write(
            v_new / "index.html",
            "<html><body><a href='/prefix/runs/run-pass-uncited/review/abs.json'>a</a></body></html>",
        )
        _write(
            v_new / "extra.html",
            "<html><body><a href='runs/run-pass-uncited/review/extra%20link.json'>b</a></body></html>",
        )
        _write(
            v_new / "run" / "run-pass-uncited" / "index.html",
            "<html><body><a href='../../runs/run-pass-uncited/review/direct.json'>c</a></body></html>",
        )
        # Stray regular file directly under runs/ must not create a phantom run.
        _write(v_new / "runs" / "README.md", "notes")
        # Passing uncited run: video counts toward slimming upper bound;
        # non-trial JSON, trial JSON, and SVG count toward gzip estimates;
        # directly linked JSON (root/extra/run HTML), public roles, summary patterns,
        # .report-gz, and JSON with an existing sibling .report-gz are excluded.
        _make_run(
            v_new,
            "run-pass-uncited",
            verdict="PASS",
            simulator="mujoco",
            files={
                "media/walk.webm": (b"W" * 50_000, "video/webm", "video"),
                "obs/trace.json": (json.dumps({"data": "z" * 40_000}), "application/json", "file"),
                "obs/medium64k.json": (json.dumps({"m": "q" * 70_000}), "application/json", "file"),
                "obs/already.json": (json.dumps({"p": "p" * 25_000}), "application/json", "file"),
                "obs/already.json.report-gz": (b"G" * 10_000, "application/gzip", "file"),
                "evidence-manifest/trials/t1/trial.json": (
                    json.dumps({"samples": "s" * 35_000}),
                    "application/json",
                    "trial",
                ),
                "evidence-manifest/trials/t1/eval.json": (
                    json.dumps({"eval": "e" * 35_000}),
                    "application/json",
                    "evaluator-result",
                ),
                "evaluators/health/result.json": (
                    json.dumps({"pad": "r" * 30_000}),
                    "application/json",
                    "evaluator-result",
                ),
                "evaluators/health/custom-result.json": (
                    json.dumps({"pad": "c" * 30_000}),
                    "application/json",
                    "file",
                ),
                "evaluators/health/custom_result.json": (
                    json.dumps({"pad": "u" * 30_000}),
                    "application/json",
                    "file",
                ),
                "evaluators/health/custom.result.json": (
                    json.dumps({"pad": "d" * 30_000}),
                    "application/json",
                    "file",
                ),
                "evaluators/health/role-result.json": (
                    json.dumps({"pad": "l" * 30_000}),
                    "application/json",
                    "result",
                ),
                "evaluators/health/role-trial-summary.json": (
                    json.dumps({"pad": "t" * 30_000}),
                    "application/json",
                    "trial-summary",
                ),
                "evaluators/health/role-summary.json": (
                    json.dumps({"pad": "y" * 30_000}),
                    "application/json",
                    "summary",
                ),
                "trial/summary.json": (
                    json.dumps({"pad": "m" * 30_000}),
                    "application/json",
                    "file",
                ),
                "review/direct.json": (
                    json.dumps({"pad": "d" * 30_000}),
                    "application/json",
                    "file",
                ),
                "review/abs.json": (
                    json.dumps({"pad": "a" * 30_000}),
                    "application/json",
                    "file",
                ),
                "review/extra link.json": (
                    json.dumps({"pad": "e" * 30_000}),
                    "application/json",
                    "file",
                ),
                "timeline.svg": ("<svg>" + ("<path d='M0 0'/>" * 1500) + "</svg>", "image/svg+xml", "file"),
                "obs/tiny.json": (json.dumps({"small": 1}), "application/json", "file"),
                "obs/huge.json": (json.dumps({"big": "b" * 1_050_000}), "application/json", "file"),
                "sim.mcap": (b"M" * 4_000, "application/octet-stream", "file"),
                "media/misnamed.json": (b"J" * 20_000, "video/webm", "video"),
            },
        )
        # Failing run: video must remain retained.
        _make_run(
            v_new,
            "run-fail",
            verdict="FAIL",
            simulator="gazebo",
            files={"media/fail.mp4": (b"F" * 12_000, "video/mp4", "video")},
        )
        # Inconclusive run: video must remain retained.
        _make_run(
            v_new,
            "run-inconclusive",
            verdict="INCONCLUSIVE",
            simulator="gazebo",
            files={"media/inc.webm": (b"I" * 5_000, "video/webm", "video")},
        )
        # Human-reviewed PASS whose automated_verdict was FAIL: video must remain retained.
        _make_run(
            v_new,
            "run-auto-fail",
            verdict="PASS",
            automated_verdict="FAIL",
            simulator="mujoco",
            files={"media/autofail.webm": (b"A" * 4_000, "video/webm", "video")},
        )
        # Passing run listed in last-passing.json (with .bin extension and video/webm media_type).
        _make_run(
            v_new,
            "run-pass-cited",
            verdict="PASS",
            simulator="gazebo",
            files={"media/cited.bin": (b"C" * 7_000, "video/webm", "video")},
        )
        # Unknown verdict run: fail closed and retain video.
        _make_run(
            v_new,
            "run-unknown",
            verdict="WEIRD",
            simulator="mock",
            files={"media/unknown.webm": (b"U" * 3_000, "video/webm", "video")},
        )

        # Prerelease and older version directories plus non-version dir.
        v_pre = site / "reports" / "17.9.37-rc.1"
        _write(v_pre / "index.json", json.dumps({"runs": []}))
        _make_run(v_pre, "run-pre", verdict="PASS", simulator="mujoco")

        v_old = site / "reports" / "17.9.3"
        _write(v_old / "index.json", json.dumps({"runs": []}))
        _make_run(v_old, "run-old", verdict="PASS", simulator="mujoco")

        v_misc = site / "reports" / "notes"
        _write(v_misc / "index.json", json.dumps({"runs": []}))

        state_path = self.root / "protected.json"
        state_path.write_text(json.dumps({"versions": ["17.9.37"]}), encoding="utf-8")
        last_passing_path = self.root / "last-passing.json"
        last_passing_path.write_text(
            json.dumps({"combinations": [{"run_id": "run-pass-cited"}]}),
            encoding="utf-8",
        )

        report = rs.measure_site(
            site,
            state_path=state_path,
            last_passing_path=last_passing_path,
            max_site_size_mb=2.0,
            measure_gzip=True,
            gzip_min_bytes=16_384,
            max_gzip_bytes=10_000_000,
            top=5,
        )

        self.assertEqual(report["version_count"], 4)
        self.assertEqual(report["cited_runs_count"], 1)
        self.assertEqual(report["warnings"], [])
        self.assertEqual(
            report["total_bytes"],
            report["rolling_bytes"] + report["versioned_total_bytes"] + report["other_bytes"],
        )
        self.assertEqual(report["headroom_bytes"], 2_000_000 - report["total_bytes"])
        # categories["video"] reconciles identically with manifest media_type videos (including cited.bin and misnamed.json).
        expected_video = 2_000 + 50_000 + 20_000 + 12_000 + 5_000 + 4_000 + 7_000 + 3_000
        self.assertEqual(report["categories"]["video"], expected_video)
        self.assertEqual(report["categories"]["compressed_json"], 10_000)
        self.assertEqual(report["categories"]["mcap"], 4_000)
        self.assertIn("over_1mb", report["json_buckets"])
        self.assertIn("64kb_to_1mb", report["json_buckets"])
        self.assertIn("16kb_to_64kb", report["json_buckets"])
        self.assertIn("under_16kb", report["json_buckets"])

        viewers = {v["name"]: v for v in report["viewers"]}
        self.assertEqual(
            list(viewers.keys()),
            ["docs/reports", "reports/17.9.37", "reports/17.9.37-rc.1", "reports/17.9.3", "reports/notes"],
        )
        self.assertTrue(viewers["reports/17.9.37"]["protected"])
        self.assertFalse(viewers["reports/17.9.3"]["protected"])
        self.assertEqual(viewers["reports/17.9.37"]["run_count"], 6)
        self.assertEqual(viewers["reports/17.9.37"]["categories"]["video"], expected_video - 2_000)

        # Only run-pass-uncited (50,000 + 20,000) is slimmed in reports/17.9.37.
        slimming = viewers["reports/17.9.37"]["video_slimming"]
        self.assertEqual(slimming["passing_uncited_video_bytes"], 70_000)
        self.assertEqual(slimming["passing_uncited_video_runs"], 1)
        self.assertEqual(slimming["retained_video_bytes"], 12_000 + 5_000 + 4_000 + 7_000 + 3_000)
        self.assertEqual(slimming["retained_video_runs"], 5)

        # Gzip candidate classification mirrors livingproof-reporter exclusions (and excludes misnamed.json + extra.html link + sibling .report-gz).
        gz = viewers["reports/17.9.37"]["gzip_estimates"]
        self.assertEqual(gz["json_non_trial"]["eligible_files"], 3)  # trace.json, medium64k.json, huge.json
        self.assertEqual(gz["json_trial"]["eligible_files"], 1)  # evidence-manifest/trials/t1/trial.json
        self.assertEqual(gz["text"]["eligible_files"], 1)  # timeline.svg
        self.assertGreater(gz["total_saved_bytes"], 1_000_000)

        self.assertEqual(report["by_verdict"]["PASS"]["runs"], 6)
        self.assertEqual(report["by_verdict"]["FAIL"]["runs"], 1)
        self.assertEqual(report["by_verdict"]["INCONCLUSIVE"]["runs"], 1)
        self.assertEqual(report["by_verdict"]["unknown"]["runs"], 1)
        self.assertEqual(report["by_simulator"]["gazebo"]["runs"], 3)
        self.assertEqual(
            sum(v["video_bytes"] for v in report["by_verdict"].values()),
            expected_video,
        )
        self.assertEqual(len(report["top_files"]), 5)
        self.assertEqual(len(report["top_runs"]), 5)

        cap = report["capacity_estimate"]
        self.assertFalse(cap["gzip_truncated"])
        fixed = report["rolling_bytes"] + report["other_bytes"]
        self.assertEqual(cap["fixed_bytes"], fixed)
        self.assertEqual(cap["versions_fit_current"], (2_000_000 - fixed) // cap["avg_version_bytes"])
        self.assertGreaterEqual(cap["versions_fit_after_gzip"], cap["versions_fit_current"])
        self.assertGreaterEqual(cap["versions_fit_after_video_slimming"], cap["versions_fit_current"])

        md = rs.render_markdown(report, title="Unit test size")
        self.assertIn("### Unit test size", md)
        self.assertIn("reports/17.9.37", md)
        self.assertIn("non-trial JSON:", md)
        self.assertIn("not yet compressed by `livingproof-reporter`", md)
        self.assertIn("Passing, uncited trial videos", md)

    def test_rejects_cross_run_traversal_and_non_list_metadata(self) -> None:
        site = self.root / "site"
        v1 = site / "reports" / "1.0.0"
        _write(v1 / "index.json", "{}")
        _make_run(
            v1,
            "run-a",
            files={"obs.json": (json.dumps({"x": "a" * 20_000}), "application/json", "file")},
            extra_artifacts=[
                {"path": "../run-b/obs.json", "media_type": "video/webm", "role": "evaluator-result"},
                {"path": "/abs/path.webm", "media_type": "video/webm", "role": "video"},
            ],
        )
        _make_run(
            v1,
            "run-b",
            files={"obs.json": (json.dumps({"y": "b" * 20_000}), "application/json", "file")},
        )
        # Non-list artifacts must not raise TypeError.
        _write(
            v1 / "runs" / "run-bad" / "run.json",
            json.dumps({"id": "run-bad", "verdict": "PASS", "artifacts": 42}),
        )
        # Non-list combinations and versions emit warnings cleanly.
        bad_state = self.root / "bad-state.json"
        bad_state.write_text(json.dumps({"versions": "1.0.0"}), encoding="utf-8")
        bad_lp = self.root / "bad-lp.json"
        bad_lp.write_text(json.dumps({"combinations": 123}), encoding="utf-8")

        report = rs.measure_site(
            site,
            state_path=bad_state,
            last_passing_path=bad_lp,
            measure_gzip=True,
            gzip_min_bytes=16_384,
        )
        self.assertEqual(report["categories"].get("video", 0), 0)
        self.assertEqual(report["viewers"][0]["gzip_estimates"]["json_non_trial"]["eligible_files"], 2)
        self.assertEqual(len(report["warnings"]), 2)
        self.assertTrue(any("versions" in w for w in report["warnings"]))
        self.assertTrue(any("combinations" in w for w in report["warnings"]))

    def test_json_bucket_boundaries_and_incompressible_file(self) -> None:
        self.assertEqual(rs._json_bucket(16_383), "under_16kb")
        self.assertEqual(rs._json_bucket(16_384), "16kb_to_64kb")
        self.assertEqual(rs._json_bucket(65_535), "16kb_to_64kb")
        self.assertEqual(rs._json_bucket(65_536), "64kb_to_1mb")
        self.assertEqual(rs._json_bucket(1_000_000), "64kb_to_1mb")
        self.assertEqual(rs._json_bucket(1_000_001), "over_1mb")

        site = self.root / "site"
        v1 = site / "reports" / "1.0.0"
        _write(v1 / "index.json", "{}")
        # Deterministic pseudo-random incompressible bytes >= 16 KB yield saved_bytes == 0.
        incomp = random.Random(0).randbytes(20_000)
        _make_run(v1, "r1", files={"obs/raw.txt": (incomp, "text/plain", "file")})
        report = rs.measure_site(site, measure_gzip=True, gzip_min_bytes=16_384)
        text_est = report["viewers"][0]["gzip_estimates"]["text"]
        self.assertEqual(text_est["measured_files"], 1)
        self.assertEqual(text_est["saved_bytes"], 0)

    def test_skips_symlinks_handles_bad_run_json_and_respects_per_viewer_gzip_budget(self) -> None:
        site = self.root / "site"
        outside = self.root / "outside.json"
        _write(outside, "X" * 50_000)
        outside_dir = self.root / "outside_dir"
        _write(outside_dir / "secret.json", "Y" * 50_000)
        rolling = site / "docs" / "reports"
        _write(rolling / "index.json", "{}")
        run_dir = rolling / "runs" / "bad-run"
        _write(run_dir / "run.json", "{not valid json")
        _write(run_dir / "big1.json", json.dumps({"a": "x" * 20_000}))
        _write(run_dir / "big2.json", json.dumps({"b": "y" * 20_000}))
        os.symlink(outside, run_dir / "link.json")
        os.symlink(outside_dir, run_dir / "linkdir")
        v1 = site / "reports" / "1.0.0"
        _write(v1 / "index.json", "{}")
        _make_run(
            v1,
            "ok-run",
            files={"obs/a.json": (json.dumps({"c": "z" * 20_000}), "application/json", "file")},
        )

        report = rs.measure_site(
            site,
            measure_gzip=True,
            gzip_min_bytes=16_384,
            max_gzip_bytes=25_000,
        )
        self.assertEqual(
            report["skipped_symlinks"],
            ["docs/reports/runs/bad-run/link.json", "docs/reports/runs/bad-run/linkdir"],
        )
        viewers = {v["name"]: v for v in report["viewers"]}
        self.assertTrue(viewers["docs/reports"]["gzip_estimates"]["json_non_trial"]["truncated"])
        self.assertIn(
            "size budget",
            viewers["docs/reports"]["gzip_estimates"]["json_non_trial"]["truncation_reasons"],
        )
        # Per-viewer budget means reports/1.0.0 was not starved by docs/reports.
        self.assertFalse(viewers["reports/1.0.0"]["gzip_estimates"]["json_non_trial"]["truncated"])
        self.assertEqual(viewers["reports/1.0.0"]["gzip_estimates"]["json_non_trial"]["measured_files"], 1)
        self.assertTrue(report["capacity_estimate"]["gzip_truncated"])
        self.assertEqual(report["by_verdict"]["unknown"]["runs"], 1)

        md = rs.render_markdown(report)
        self.assertIn("Gzip measurement incomplete (partial lower bound) on:", md)
        self.assertIn("Skipped symlinks: 2", md)

    def test_sanitizes_markdown_cells_and_warns_on_missing_optional_inputs(self) -> None:
        site = self.root / "site"
        v1 = site / "reports" / "1.0.0"
        _write(v1 / "index.json", "{}")
        _make_run(
            v1,
            "r1",
            simulator="sim|`evil`\n|x|",
            files={"a|b`c.txt": ("hi", "text/plain", "file")},
        )
        report = rs.measure_site(
            site,
            state_path=self.root / "missing-state.json",
            last_passing_path=self.root / "missing-lp.json",
        )
        self.assertEqual(len(report["warnings"]), 2)
        md = rs.render_markdown(report)
        self.assertNotIn("`sim|", md)
        self.assertIn("sim&#124;", md)
        self.assertIn("a&#124;b`c.txt", md)
        self.assertIn("Warning:", md)

    def test_capacity_estimate_when_over_limit_or_without_versioned_reports(self) -> None:
        site = self.root / "rolling-only"
        _write(site / "docs" / "reports" / "index.json", "{}")
        _make_run(
            site / "docs" / "reports",
            "r1",
            files={"a.webm": (b"V" * 1000, "video/webm", "video")},
        )
        report = rs.measure_site(site, max_site_size_mb=0.0005)
        self.assertLess(report["headroom_bytes"], 0)
        self.assertIsNone(report["capacity_estimate"]["avg_version_bytes"])
        self.assertIsNone(report["capacity_estimate"]["versions_fit_current"])
        self.assertIn("OVER limit", rs.render_markdown(report))

    def test_cli_validation_and_best_effort_mode(self) -> None:
        missing = self.root / "nope"
        self.assertEqual(rs.main(["--site", str(missing)]), 1)
        self.assertEqual(rs.main(["--site", str(missing), "--best-effort"]), 0)
        self.assertEqual(rs.main(["--site", str(missing), "--best-effort", "--max-site-size-mb", "0"]), 1)
        self.assertEqual(rs.main(["--site", str(missing), "--best-effort", "--max-site-size-mb", "nan"]), 1)
        self.assertEqual(rs.main(["--site", str(missing), "--best-effort", "--max-site-size-mb", "inf"]), 1)
        self.assertEqual(rs.main(["--site", str(missing), "--best-effort", "--gzip-min-bytes", "-1"]), 1)
        self.assertEqual(rs.main(["--site", str(missing), "--best-effort", "--max-gzip-bytes", "-1"]), 1)
        self.assertEqual(rs.main(["--site", str(missing), "--best-effort", "--top", "0"]), 1)

        site = self.root / "ok"
        _write(site / "index.html", "hi")
        json_out = self.root / "out" / "size.json"
        summary = self.root / "out" / "summary.md"
        self.assertEqual(
            rs.main(
                [
                    "--site",
                    str(site),
                    "--json-out",
                    str(json_out),
                    "--summary-file",
                    str(summary),
                    "--title",
                    "Smoke size",
                ]
            ),
            0,
        )
        parsed = json.loads(json_out.read_text(encoding="utf-8"))
        self.assertEqual(parsed["format"], "release-qualification-report-size/1")
        self.assertIn("### Smoke size", summary.read_text(encoding="utf-8"))

    def test_workflows_wire_report_size_safely(self) -> None:
        action = (ROOT / ".github/actions/publish-versioned-reports/action.yml").read_text(
            encoding="utf-8"
        )
        manual = (ROOT / ".github/workflows/manual.yml").read_text(encoding="utf-8")
        self.assertIn('python3 "$ACTION_REPO_ROOT/tools/report_size.py"', action)
        self.assertIn("!cancelled() && inputs.mode == 'full'", action)
        self.assertNotIn("if: always() && inputs.mode == 'full'", action)
        self.assertIn("--best-effort", action)
        self.assertIn("report-size-${{ github.run_id }}-${{ github.run_attempt }}", action)
        self.assertIn("python3 tools/report_size.py", manual)
        self.assertIn("!cancelled() && github.event_name == 'pull_request'", manual)
        self.assertIn("report-size-preview-${{ github.run_id }}-${{ github.run_attempt }}", manual)

        # Ensure the action's ACTION_REPO_ROOT invocation works when run from a separate workspace.
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "workspace"
            head = workspace / ".pages-workflow-head"
            action_dir = head / ".github/actions/publish-versioned-reports"
            tools_dir = head / "tools"
            action_dir.mkdir(parents=True)
            tools_dir.mkdir(parents=True)
            (tools_dir / "report_size.py").write_bytes((ROOT / "tools/report_size.py").read_bytes())
            proc = subprocess.run(
                [
                    "bash",
                    "-euo",
                    "pipefail",
                    "-c",
                    'ACTION_REPO_ROOT="$(cd "$GITHUB_ACTION_PATH/../../.." && pwd)" && '
                    'python3 "$ACTION_REPO_ROOT/tools/report_size.py" --help >/dev/null',
                ],
                cwd=workspace,
                env={"PATH": "/usr/bin:/bin:/usr/local/bin", "GITHUB_ACTION_PATH": str(action_dir)},
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)


if __name__ == "__main__":
    unittest.main()
