# SPDX-License-Identifier: Apache-2.0
"""Prepare the published qualification report history under docs/reports/.

The manual build calls this before rendering. With a GitHub token it loads the
recent Qualify results from the default branch with
livingproof-results-github-actions, assembles them into one static viewer with
livingproof-reporter, and writes a summary page beside it. Without a token, or
offline, it writes the same summary page with a placeholder so local builds
still work. Set QUALIFICATION_HISTORY=required (as CI does) to fail instead of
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
PUBLIC_HISTORY_ROOT = "https://docs.livingprooflabs.com/release-qualification/docs/reports/history"
DEFAULT_LIMIT = 50
MODES = ("auto", "required", "offline")
VIEWER_DIR = "history"

Runner = Callable[[Sequence[str], dict[str, str]], str]


class HistoryError(RuntimeError):
    """The live report history could not be loaded or assembled."""


@dataclass
class History:
    """What the summary page shows."""

    status: str  # "live", "empty" or "placeholder"
    note: str
    runs: list[dict[str, Any]] = field(default_factory=list)
    artifacts: dict[str, dict[str, Any]] = field(default_factory=dict)
    more_available: bool = False


def default_runner(args: Sequence[str], env: dict[str, str]) -> str:
    proc = subprocess.run(list(args), cwd=ROOT, env=env, capture_output=True, text=True)
    if proc.returncode != 0:
        first = (proc.stderr or proc.stdout or "").strip().splitlines()
        reason = first[0] if first else f"exit code {proc.returncode}"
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
    submission_workflow = f"https://github.com/{repository}/actions/workflows/{SUBMIT_REVIEW_WORKFLOW}"
    runner(
        [sys.executable, "-m", "livingproof_evaluator_mcp.review_history",
         "--repo", repository, "--results-dir", str(results),
         "--output", str(output / VIEWER_DIR),
         "--public-report-root", PUBLIC_HISTORY_ROOT,
         "--submission-workflow", submission_workflow,
         "--original-workflow", f".github/workflows/{QUALIFY_WORKFLOW}",
         "--site-prefix", REVIEW_SITE_PREFIX],
        env,
    )
    if not (output / VIEWER_DIR / "index.html").is_file():
        raise HistoryError("livingproof_evaluator_mcp.review_history wrote no index.html")
    runs = sorted(index.get("runs") or [], key=lambda r: str(r.get("started_at", "")), reverse=True)
    return History(
        status="live",
        note=f"Loaded from the default branch's {QUALIFY_WORKFLOW} results artifacts.",
        runs=runs,
        artifacts=artifacts,
        more_available=bool(index.get("more_available")),
    )


def _artifact_for(run_id: str, artifacts: dict[str, dict[str, Any]]) -> dict[str, Any] | None:
    for name, item in artifacts.items():
        if name.startswith(RESULTS_PREFIX + run_id + "-"):
            return item
    return None


def _code(value: object) -> str:
    return f"<code>{html.escape(str(value))}</code>"


def render_summary(
    history: History,
    last_passing: dict[str, Any] | None,
    repository: str,
) -> str:
    """Render docs/reports/index.html: last passing set, then run history."""
    repo_url = f"https://github.com/{repository}"
    runs_url = f"{repo_url}/actions/workflows/{QUALIFY_WORKFLOW}"
    parts: list[str] = []

    parts.append("<h2>Last passing set</h2>")
    if last_passing:
        run = last_passing.get("run") or {}
        image = last_passing.get("image") or {}
        commit = str(last_passing.get("commit", ""))
        parts.append("<ul>")
        parts.append(
            f'<li>Qualify run: <a href="{html.escape(str(run.get("url", runs_url)))}">'
            f'{html.escape(str(run.get("id", "")))}</a></li>'
        )
        parts.append(
            f'<li>Repository commit: <a href="{repo_url}/commit/{html.escape(commit)}">'
            f"{_code(commit[:12])}</a></li>"
        )
        parts.append(f"<li>Runtime image: {_code(image.get('ref', ''))}</li>")
        parts.append(f"<li>Verifier version: {_code(last_passing.get('verifier_version', ''))}</li>")
        packages = ", ".join(str(p) for p in last_passing.get("packages") or []) or "none"
        parts.append(f"<li>Packages: {_code(packages)}</li>")
        parts.append("</ul>")
        parts.append(
            "<table><thead><tr><th>Combination</th><th>Robot</th><th>Simulator</th>"
            "<th>Scenario</th><th>Verdict</th><th>Run</th></tr></thead><tbody>"
        )
        for combo in last_passing.get("combinations") or []:
            run_id = str(combo.get("run_id", ""))
            in_viewer = history.status == "live" and any(r.get("id") == run_id for r in history.runs)
            run_cell = (
                f'<a href="{VIEWER_DIR}/index.html#run={html.escape(run_id)}">{_code(run_id)}</a>'
                if in_viewer
                else _code(run_id)
            )
            parts.append(
                "<tr>"
                f"<td>{_code(combo.get('id', ''))}</td>"
                f"<td>{html.escape(str(combo.get('robot', '')))}</td>"
                f"<td>{html.escape(str(combo.get('sim', '')))}</td>"
                f"<td>{html.escape(str(combo.get('scenario', '')))}</td>"
                f"<td>{html.escape(str(combo.get('verdict', '')))}</td>"
                f"<td>{run_cell}</td>"
                "</tr>"
            )
        parts.append("</tbody></table>")
        parts.append(
            f'<p><a href="{repo_url}/blob/main/qualification/last-passing.json">'
            "Recorded <code>qualification/last-passing.json</code></a></p>"
        )
    else:
        parts.append("<p>No last passing set is recorded yet.</p>")

    parts.append("<h2>Qualification run history</h2>")
    parts.append(f'<p class="meta">{html.escape(history.note)}</p>')
    if history.status == "live":
        parts.append(
            f'<p><a href="{VIEWER_DIR}/index.html">Open the report viewer</a> · '
            f'<a href="{VIEWER_DIR}/index.json">index.json</a></p>'
        )
        parts.append(
            "<table><thead><tr><th>Started</th><th>Combination</th><th>Verdict</th>"
            "<th>Run ID</th><th>Commit</th><th>Workflow run</th></tr></thead><tbody>"
        )
        for entry in history.runs:
            run_id = str(entry.get("id", ""))
            item = _artifact_for(run_id, history.artifacts) or {}
            wf_run = item.get("workflow_run_id")
            sha = str(item.get("head_sha", ""))
            wf_cell = (
                f'<a href="{repo_url}/actions/runs/{html.escape(str(wf_run))}">'
                f"{html.escape(str(wf_run))}</a>"
                if wf_run
                else ""
            )
            sha_cell = (
                f'<a href="{repo_url}/commit/{html.escape(sha)}">{_code(sha[:12])}</a>' if sha else ""
            )
            parts.append(
                "<tr>"
                f"<td>{html.escape(str(entry.get('started_at', '')))}</td>"
                f"<td>{_code((entry.get('trial') or {}).get('name', ''))}</td>"
                f"<td>{html.escape(str(entry.get('verdict', '')))}</td>"
                f'<td><a href="{VIEWER_DIR}/index.html#run={html.escape(run_id)}">{_code(run_id)}</a></td>'
                f"<td>{sha_cell}</td>"
                f"<td>{wf_cell}</td>"
                "</tr>"
            )
        parts.append("</tbody></table>")
        if history.more_available:
            parts.append(
                '<p class="meta">Older runs exist; this page lists the most recent ones.</p>'
            )
    parts.append(
        f'<p>All Qualify runs, including failed combinations and pull request runs: '
        f'<a href="{runs_url}">{QUALIFY_WORKFLOW} workflow runs</a>. Results artifacts '
        "expire after their retention period, so the recorded last passing set is the "
        "permanent record.</p>"
    )

    body = "\n".join(parts)
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Qualification report history</title>
  <style>
    body {{ font-family: system-ui, -apple-system, sans-serif; max-width: 64rem; margin: 2rem auto; padding: 0 1.25rem; line-height: 1.5; color: #1f2328; }}
    table {{ border-collapse: collapse; width: 100%; margin: 0.75rem 0 1.5rem; font-size: 0.92rem; }}
    th, td {{ border: 1px solid #d0d7de; padding: 0.4rem 0.6rem; text-align: left; }}
    th {{ background: #f6f8fa; }}
    code {{ font-family: ui-monospace, SFMono-Regular, monospace; font-size: 0.88em; }}
    .meta {{ color: #57606a; }}
  </style>
</head>
<body>
<p><a href="../../index.html">Release qualification manual</a> ·
<a href="../qualification-history.html">About this history</a></p>
<h1>Qualification report history</h1>
{body}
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
                shutil.rmtree(output / VIEWER_DIR, ignore_errors=True)
                history = History(
                    status="placeholder",
                    note="The live history could not be loaded for this build.",
                )

    last_passing = load_last_passing(last_passing_path)
    if last_passing is not None:
        (output / "last-passing.json").write_text(
            json.dumps(last_passing, indent=2) + "\n", encoding="utf-8"
        )
    (output / "index.html").write_text(
        render_summary(history, last_passing, repository), encoding="utf-8"
    )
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
