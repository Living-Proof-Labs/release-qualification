# SPDX-License-Identifier: Apache-2.0
"""Prepare the published qualification report history under docs/reports/.

The manual build calls this before rendering. With a GitHub token it loads the
recent Qualify results from the default branch with
livingproof-results-github-actions, assembles them into one static viewer with
livingproof-reporter (through livingproof-evaluator-mcp's review_history), and
places that standalone viewer directly at docs/reports/index.html, the same way
verification-report-template publishes its report. Without a token, or offline,
it writes a short placeholder page there instead so local builds still work.
Set QUALIFICATION_HISTORY=required (as CI does) to fail instead of
falling back, so a broken history never publishes silently.
"""

from __future__ import annotations

import argparse
import html
import json
import os
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
REPORTS_DIR = ROOT / "docs/reports"
LAST_PASSING = ROOT / "qualification/last-passing.json"
DEFAULT_REPOSITORY = "Living-Proof-Labs/release-qualification"
QUALIFY_WORKFLOW = "qualify.yml"
SUBMIT_REVIEW_WORKFLOW = "submit-review.yml"
RESULTS_PREFIX = "livingproof-results-"
REVIEW_SITE_PREFIX = "qualification-report-site-"
PUBLIC_REPORTS_ROOT = "https://docs.livingprooflabs.com/release-qualification/docs/reports"
DEFAULT_LIMIT = 50
MODES = ("auto", "required", "offline")
# Earlier publications served the viewer under docs/reports/history/. Keep that
# path as a client-side redirect so existing links, including #run= deep links
# and run/<id>/ review entry pages, still land on the viewer.
LEGACY_VIEWER_DIR = "history"

Runner = Callable[[Sequence[str], dict[str, str]], str]


class HistoryError(RuntimeError):
    """The live report history could not be loaded or assembled."""


@dataclass
class History:
    """What was prepared under docs/reports/."""

    status: str  # "live", "empty" or "placeholder"
    note: str
    runs: list[dict[str, Any]] = field(default_factory=list)
    artifacts: dict[str, dict[str, Any]] = field(default_factory=dict)
    more_available: bool = False


def default_runner(args: Sequence[str], env: dict[str, str]) -> str:
    proc = subprocess.run(list(args), cwd=ROOT, env=env, capture_output=True, text=True)
    if proc.returncode != 0:
        lines = [line for line in (proc.stderr or proc.stdout or "").strip().splitlines() if line.strip()]
        errors = [line for line in lines if line.lstrip().startswith("Error:")]
        reason = errors[-1] if errors else (lines[-1] if lines else f"exit code {proc.returncode}")
        raise HistoryError(f"{Path(args[0]).name} {args[1]} failed: {reason}")
    return proc.stdout


def tool(name: str) -> str:
    """Prefer the tool installed beside this interpreter (the manual venv)."""
    beside = Path(sys.executable).parent / name
    if beside.is_file():
        return str(beside)
    found = shutil.which(name)
    if not found:
        raise HistoryError(f"{name} is not installed; run task manual:setup")
    return found


def resolve_mode(value: str | None) -> str:
    mode = (value or "auto").strip().lower() or "auto"
    if mode not in MODES:
        raise SystemExit(f"QUALIFICATION_HISTORY must be one of {MODES}, not {value!r}")
    return mode


def github_token(env: dict[str, str]) -> str:
    return env.get("GH_TOKEN") or env.get("GITHUB_TOKEN") or ""


def load_last_passing(path: Path = LAST_PASSING) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def load_history(
    repository: str,
    limit: int,
    work: Path,
    output: Path,
    env: dict[str, str],
    runner: Runner = default_runner,
) -> History:
    """List, load and assemble the Qualify results from the default branch."""
    results_cli = tool("livingproof-results-github-actions")
    listed = json.loads(
        runner(
            [results_cli, "list", repository, "--workflow", QUALIFY_WORKFLOW,
             "--prefix", RESULTS_PREFIX, "--limit", "100", "--json"],
            env,
        )
    )
    items = listed.get("items") or []
    artifacts = {str(item.get("name", "")): item for item in items}
    if not items:
        return History(
            status="empty",
            note=(
                "No unexpired Qualify results are stored on the default branch yet. "
                "Run Qualify on main to record one."
            ),
        )
    results = work / "results"
    runner(
        [results_cli, "load", repository, "--workflow", QUALIFY_WORKFLOW,
         "--prefix", RESULTS_PREFIX, "--limit", str(limit), "--output", str(results), "--json"],
        env,
    )
    index_path = results / "index.json"
    if not index_path.is_file():
        raise HistoryError("livingproof-results-github-actions load wrote no index.json")
    index = json.loads(index_path.read_text(encoding="utf-8"))
    from historical_reviews import restore_reviewed_baselines

    restored = restore_reviewed_baselines(
        repository, results, [r["id"] for r in index.get("runs", [])], work, github_token(env),
    )
    if restored:
        print(f"prepare_reports: restoring {len(restored)} retained reviewed historical run(s)")
    submission_workflow = f"https://github.com/{repository}/actions/workflows/{SUBMIT_REVIEW_WORKFLOW}"
    runner(
        [sys.executable, "-m", "livingproof_evaluator_mcp.review_history",
         "--repo", repository, "--results-dir", str(results),
         "--output", str(work / "viewer"),
         "--public-report-root", PUBLIC_REPORTS_ROOT,
         "--submission-workflow", submission_workflow,
         "--original-workflow", f".github/workflows/{QUALIFY_WORKFLOW}",
         "--site-prefix", REVIEW_SITE_PREFIX],
        env,
    )
    viewer = work / "viewer"
    if not (viewer / "index.html").is_file():
        raise HistoryError("livingproof_evaluator_mcp.review_history wrote no index.html")
    for run_id in restored:
        run_path = viewer / "runs" / run_id / "run.json"
        if not run_path.is_file() or json.loads(run_path.read_text(encoding="utf-8")).get("revision", 1) < 2:
            raise HistoryError(f"historical reviewed run {run_id} was not overlaid with an accepted revision")
    for item in sorted(viewer.iterdir()):
        if item.name == LEGACY_VIEWER_DIR:
            raise HistoryError(f"the assembled viewer already contains a {LEGACY_VIEWER_DIR}/ directory")
        shutil.move(str(item), str(output / item.name))
    write_legacy_redirects(output)
    runs = sorted(index.get("runs") or [], key=lambda r: str(r.get("started_at", "")), reverse=True)
    return History(
        status="live",
        note=f"Loaded from the default branch's {QUALIFY_WORKFLOW} results artifacts.",
        runs=runs,
        artifacts=artifacts,
        more_available=bool(index.get("more_available")),
    )


def _redirect_page(target: str, title: str = "Qualification report history") -> str:
    """A standalone redirect that keeps the query string and #fragment."""
    safe = html.escape(target, quote=True)
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{html.escape(title)}</title>
  <link rel="canonical" href="{safe}">
  <script>
    location.replace("{safe}" + location.search + location.hash);
  </script>
  <noscript><meta http-equiv="refresh" content="0; url={safe}"></noscript>
</head>
<body>
<p>The qualification report history moved to <a href="{safe}">{safe}</a>.</p>
</body>
</html>
"""


def write_legacy_redirects(output: Path) -> None:
    """Redirect the former docs/reports/history/ viewer paths to docs/reports/."""
    legacy = output / LEGACY_VIEWER_DIR
    legacy.mkdir()
    (legacy / "index.html").write_text(_redirect_page("../index.html"), encoding="utf-8")
    runs = output / "run"
    if runs.is_dir():
        for run_dir in sorted(p for p in runs.iterdir() if (p / "index.html").is_file()):
            target = legacy / "run" / run_dir.name
            target.mkdir(parents=True)
            (target / "index.html").write_text(
                _redirect_page(f"../../../run/{run_dir.name}/index.html"), encoding="utf-8"
            )


def render_placeholder(history: History) -> str:
    """Render a short standalone page when the viewer is not built (local builds)."""
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Qualification report history</title>
  <style>
    body {{ font-family: system-ui, -apple-system, sans-serif; max-width: 48rem; margin: 2rem auto; padding: 0 1.25rem; line-height: 1.5; color: #1f2328; }}
    .meta {{ color: #57606a; }}
  </style>
</head>
<body>
<h1>Qualification report history</h1>
<p class="meta">{html.escape(history.note)}</p>
<p>The published page is the standalone report viewer for the recent Qualify results.</p>
</body>
</html>
"""


def prepare(
    output: Path = REPORTS_DIR,
    *,
    env: dict[str, str] | None = None,
    runner: Runner = default_runner,
    last_passing_path: Path = LAST_PASSING,
) -> History:
    env = dict(os.environ if env is None else env)
    mode = resolve_mode(env.get("QUALIFICATION_HISTORY"))
    repository = env.get("GITHUB_REPOSITORY") or DEFAULT_REPOSITORY
    limit = int(env.get("QUALIFICATION_HISTORY_LIMIT") or DEFAULT_LIMIT)
    if output.exists():
        shutil.rmtree(output)
    output.mkdir(parents=True)

    token = github_token(env)
    if mode == "offline":
        history = History(status="placeholder", note="Built offline; the published manual lists the live history.")
    elif not token:
        if mode == "required":
            raise HistoryError("QUALIFICATION_HISTORY=required needs GH_TOKEN or GITHUB_TOKEN")
        history = History(
            status="placeholder",
            note="Built without a GitHub token; the published manual lists the live history.",
        )
    else:
        env["GH_TOKEN"] = token
        with tempfile.TemporaryDirectory(prefix="qualification-history-") as tmp:
            try:
                history = load_history(repository, limit, Path(tmp), output, env, runner)
            except (HistoryError, OSError, ValueError) as exc:
                if mode == "required":
                    raise
                print(f"prepare_reports: falling back to a placeholder: {exc}", file=sys.stderr)
                for item in output.iterdir():
                    if item.is_dir():
                        shutil.rmtree(item, ignore_errors=True)
                    else:
                        item.unlink()
                history = History(
                    status="placeholder",
                    note="The live history could not be loaded for this build.",
                )

    last_passing = load_last_passing(last_passing_path)
    if last_passing is not None:
        (output / "last-passing.json").write_text(
            json.dumps(last_passing, indent=2) + "\n", encoding="utf-8"
        )
    if history.status != "live":
        (output / "index.html").write_text(render_placeholder(history), encoding="utf-8")
    print(f"prepare_reports: {history.status} history with {len(history.runs)} run(s) in {output}")
    return history


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--output", type=Path, default=REPORTS_DIR)
    args = parser.parse_args(argv)
    try:
        prepare(args.output)
    except HistoryError as exc:
        print(f"prepare_reports: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
