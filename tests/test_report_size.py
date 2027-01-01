# SPDX-License-Identifier: Apache-2.0
"""Unit tests for tools/report_size.py and its workflow wiring."""

from __future__ import annotations

import json
import os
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
    if isinstance(data, str):
        raw = data.encode("utf-8")
    else:
        raw = data
    path.write_bytes(raw)
    return len(raw)


def _make_run(
    viewer: Path,
    run_id: str,
    *,
    verdict: str = "PASS",
    simulator: str = "mujoco",
    files: dict[str, tuple[bytes | str, str, str]] | None = None,
) -> dict[str, int]:
    """Create runs/<run_id>/ with run.json and declared artifacts; return {rel: size}."""
    run_dir = viewer / "runs" / run_id
    sizes: dict[str, int] = {}
    artifacts = []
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
    manifest = {
        "id": run_id,
        "verdict": verdict,
        "provenance": {"simulator": {"name": simulator}},
        "artifacts": artifacts,
    }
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
            "<html><body><a href='runs/run-pass-uncited/review/direct.json'>x</a></body></html>",
        )
        # Passing uncited run: video counts toward slimming upper bound;
        # medium non-trial JSON & SVG & trial JSON count toward gzip estimates;
        # directly linked JSON, evaluator-result JSON, summary.json, and .report-gz are excluded.
        _make_run(
            v_new,
            "run-pass-uncited",
            verdict="PASS",
            simulator="mujoco",
            files={
                "media/walk.webm": (b"W" * 50_000, "video/webm", "video"),
                "obs/trace.json": (json.dumps({"data": "z" * 40_000}), "application/json", "file"),
                "obs/large.json.report-gz": (b"G" * 10_000, "application/gzip", "file"),
                "evidence-manifest/trials/t1/trial.json": (
                    json.dumps({"samples": "s" * 35_000}),
                    "application/json",
                    "trial",
                ),
                "evaluators/health/result.json": (
                    json.dumps({"pad": "r" * 30_000}),
                    "application/json",
                    "evaluator-result",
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
                "timeline.svg": ("<svg>" + ("<path d='M0 0'/>" * 1500) + "</svg>", "image/svg+xml", "file"),
                "obs/tiny.json": (json.dumps({"small": 1}), "application/json", "file"),
                "obs/huge.json": (json.dumps({"big": "b" * 1_050_000}), "application/json", "file"),
                "sim.mcap": (b"M" * 4_000, "application/octet-stream", "file"),
            },
        )
        # Failing run: video must remain retained.
        _make_run(
            v_new,
            "run-fail",
            verdict="FAIL",
            simulator="gazebo",
            files={
                "media/fail.mp4": (b"F" * 12_000, "video/mp4", "video"),
            },
        )
        # Passing run listed in last-passing.json: video must remain retained.
        _make_run(
            v_new,
            "run-pass-cited",
            verdict="PASS",
            simulator="gazebo",
            files={
                "media/cited.bin": (b"C" * 7_000, "video/webm", "video"),
            },
        )
        # Unknown verdict run: fail closed and retain video.
        _make_run(
            v_new,
            "run-unknown",
            verdict="WEIRD",
            simulator="mock",
            files={
                "media/unknown.webm": (b"U" * 3_000, "video/webm", "video"),
            },
        )

        # Older version whose directory name shares prefix check ("17.9.3" vs "17.9.37").
        v_old = site / "reports" / "17.9.3"
        _write(v_old / "index.json", json.dumps({"runs": []}))
        _make_run(v_old, "run-old", verdict="PASS", simulator="mujoco")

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
            max_site_size_mb=1.0,
            measure_gzip=True,
            gzip_min_bytes=16_384,
            max_gzip_bytes=10_000_000,
            top=5,
        )

        self.assertEqual(report["version_count"], 2)
        self.assertEqual(report["cited_runs_count"], 1)
        self.assertEqual(report["total_bytes"], report["rolling_bytes"] + report["versioned_total_bytes"] + report["other_bytes"])
        self.assertEqual(report["headroom_bytes"], 1_000_000 - report["total_bytes"])
        self.assertEqual(report["categories"]["video"], 2_000 + 50_000 + 12_000 + 3_000)
        self.assertEqual(report["categories"]["compressed_json"], 10_000)
        self.assertEqual(report["categories"]["mcap"], 4_000)
        self.assertIn("over_1mb", report["json_buckets"])
        self.assertIn("16kb_to_64kb", report["json_buckets"])
        self.assertIn("under_16kb", report["json_buckets"])

        viewers = {v["name"]: v for v in report["viewers"]}
        self.assertEqual(list(viewers.keys()), ["docs/reports", "reports/17.9.37", "reports/17.9.3"])
        self.assertTrue(viewers["reports/17.9.37"]["protected"])
        self.assertFalse(viewers["reports/17.9.3"]["protected"])

        # Only run-pass-uncited (50,000 B) is slimmed in reports/17.9.37;
        # fail (12,000) + cited video/webm media_type (7,000) + unknown (3,000) stay retained.
        slimming = viewers["reports/17.9.37"]["video_slimming"]
        self.assertEqual(slimming["passing_uncited_video_bytes"], 50_000)
        self.assertEqual(slimming["passing_uncited_video_runs"], 1)
        self.assertEqual(slimming["retained_video_bytes"], 12_000 + 7_000 + 3_000)
        self.assertEqual(slimming["retained_video_runs"], 3)

        # Gzip candidate classification mirrors livingproof-reporter exclusions.
        gz = viewers["reports/17.9.37"]["gzip_estimates"]
        self.assertEqual(gz["json_non_trial"]["eligible_files"], 2)  # obs/trace.json + obs/huge.json
        self.assertEqual(gz["json_trial"]["eligible_files"], 1)  # evidence-manifest/trials/t1/trial.json
        self.assertEqual(gz["text"]["eligible_files"], 1)  # timeline.svg
        self.assertGreater(gz["total_saved_bytes"], 1_000_000)

        self.assertEqual(report["by_verdict"]["PASS"]["runs"], 4)
        self.assertEqual(report["by_verdict"]["FAIL"]["runs"], 1)
        self.assertEqual(report["by_verdict"]["unknown"]["runs"], 1)
        self.assertEqual(report["by_simulator"]["gazebo"]["runs"], 2)
        self.assertEqual(len(report["top_files"]), 5)
        self.assertEqual(len(report["top_runs"]), 5)

        md = rs.render_markdown(report, title="Unit test size")
        self.assertIn("### Unit test size", md)
        self.assertIn("`reports/17.9.37`", md)
        self.assertIn("Passing, uncited trial videos", md)

    def test_skips_symlinks_handles_bad_run_json_and_respects_per_viewer_gzip_budget(self) -> None:
        site = self.root / "site"
        outside = self.root / "outside.json"
        _write(outside, "X" * 50_000)
        rolling = site / "docs" / "reports"
        _write(rolling / "index.json", "{}")
        run_dir = rolling / "runs" / "bad-run"
        _write(run_dir / "run.json", "{not valid json")
        _write(run_dir / "big1.json", json.dumps({"a": "x" * 20_000}))
        _write(run_dir / "big2.json", json.dumps({"b": "y" * 20_000}))
        os.symlink(outside, run_dir / "link.json")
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
        self.assertEqual(report["skipped_symlinks"], ["docs/reports/runs/bad-run/link.json"])
        viewers = {v["name"]: v for v in report["viewers"]}
        self.assertTrue(viewers["docs/reports"]["gzip_estimates"]["json_non_trial"]["truncated"])
        # Per-viewer budget means reports/1.0.0 was not starved by docs/reports.
        self.assertFalse(viewers["reports/1.0.0"]["gzip_estimates"]["json_non_trial"]["truncated"])
        self.assertEqual(viewers["reports/1.0.0"]["gzip_estimates"]["json_non_trial"]["measured_files"], 1)
        self.assertEqual(report["by_verdict"]["unknown"]["runs"], 1)

        md = rs.render_markdown(report)
        self.assertIn("Gzip measurement hit size budget on:", md)
        self.assertIn("Skipped symlinks: 1", md)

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
        self.assertEqual(rs.main(["--site", str(missing), "--best-effort", "--gzip-min-bytes", "-1"]), 1)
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
        self.assertIn("if: always() && inputs.mode == 'full'", action)
        self.assertIn("--best-effort", action)
        self.assertIn("report-size-${{ github.run_id }}-${{ github.run_attempt }}", action)
        self.assertIn("python3 tools/report_size.py", manual)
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
