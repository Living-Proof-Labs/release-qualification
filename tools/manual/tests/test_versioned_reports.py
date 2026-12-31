# SPDX-License-Identifier: Apache-2.0
"""The manual build publishes versioned reports and preserves them on later builds."""

from __future__ import annotations

import json
import os
import shlex
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def versioned_command() -> list[str]:
    taskfile = (ROOT / "Taskfile.yml").read_text(encoding="utf-8")
    build = taskfile.split("  manual:build:" + chr(10), 1)[1]
    build = build.split("  manual:verify:", 1)[0]
    commands = [
        line.strip()[2:]
        for line in build.splitlines()
        if line.strip().startswith("- ") and "livingproof_evaluator_mcp.versioned_reports" in line
    ]
    assert len(commands) == 1, "manual:build must call the versioned reports package CLI"
    args = shlex.split(commands[0])
    assert build.index("tools/manual/build.py") < build.index(commands[0])
    return args


def test_manual_build_calls_versioned_reports(tmp_path: Path) -> None:
    import sys

    command = versioned_command()
    command[0] = sys.executable
    env = dict(os.environ, QUALIFICATION_HISTORY="offline")
    result = subprocess.run(command, check=False, cwd=ROOT, env=env, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert "skipped" in result.stdout

    env = dict(os.environ, QUALIFICATION_HISTORY="required")
    env.pop("GH_TOKEN", None)
    env.pop("GITHUB_TOKEN", None)
    result = subprocess.run(command, check=False, cwd=ROOT, env=env, capture_output=True, text=True)
    assert result.returncode == 1
    assert "needs GH_TOKEN" in result.stderr


HARNESS = r"""
import base64, io, json, os, shutil, sys, zipfile
from pathlib import Path
from urllib.parse import unquote, urlsplit
from livingproof_results import copy_golden, golden_run, rebuild_index
from livingproof_reporter.assemble import assemble
from livingproof_evaluator_mcp import versioned_reports as vr

root = Path(sys.argv[1])
command = json.loads(sys.argv[2])
repo = "Living-Proof-Labs/release-qualification"

def result(number, version, workflow):
    folder = root / f"result-{number}"
    if not folder.exists():
        copy_golden(folder)
        original = Path(golden_run(folder))
        manifest = json.loads((original / "run.json").read_text())
        rid = f"0193a8f0-0000-7000-8000-{number:012x}"
        manifest["id"] = rid
        manifest["provenance"] = {
            "image": {"version": version},
            "ci_run_url": f"https://github.com/{repo}/actions/runs/{workflow}",
        }
        (original / "run.json").write_text(json.dumps(manifest))
        original.rename(original.parent / rid)
    return next((folder / "runs").iterdir())

fixtures = {
    10: ("17.9.32", result(1, "17.9.32", 10)),
    20: ("17.9.33", result(2, "17.9.33", 20)),
}

class GitHub:
    repository = repo
    current = 10

    def __init__(self, *args):
        pass

    def get(self, path):
        if path == "":
            return {"default_branch": "main"}
        if path.startswith("/contents/"):
            workflow = int(path.split("ref=")[1], 16)
            content = f"env:\n  RUNTIME: ghcr.io/example/livingproof:{fixtures[workflow][0]}\n"
            return {"content": base64.b64encode(content.encode()).decode()}
        if "/runs?" in path:
            return {"workflow_runs": [
                {"id": n, "head_sha": f"{n:040x}", "head_branch": "main",
                 "head_repository": {"full_name": repo}, "event": "workflow_dispatch",
                 "status": "completed", "conclusion": "success"}
                for n in sorted(fixtures, reverse=True) if n <= GitHub.current
            ]}
        if path.startswith("/actions/runs/"):
            n = int(path.split("/")[3])
            return {"artifacts": [{"id": n, "name": f"livingproof-results-{fixtures[n][1].name}-r1"}]}
        raise AssertionError(path)

    def download(self, n):
        buffer = io.BytesIO()
        folder = fixtures[n][1]
        with zipfile.ZipFile(buffer, "w") as archive:
            for p in folder.rglob("*"):
                if p.is_file():
                    archive.write(p, f"runs/{folder.name}/{p.relative_to(folder).as_posix()}")
        return buffer.getvalue()

    def extract(self, data, destination):
        from livingproof_results_github_actions.adapter import _extract_run_folders
        return _extract_run_folders(data, destination)

previous = root / "previous"

def fetch(url):
    relative = unquote(urlsplit(url).path).removeprefix("/release-qualification/")
    path = previous / relative
    return path.read_bytes() if path.is_file() else None

vr.GitHub = GitHub
original_publish = vr.publish

def publish(*args, **kwargs):
    return original_publish(*args, fetch=fetch, **kwargs)

vr.publish = publish
os.environ["GH_TOKEN"] = "test"
os.environ["QUALIFICATION_HISTORY"] = "required"

for deployment, current in enumerate((10, 20), 1):
    GitHub.current = current
    work = root / f"deployment-{deployment}"
    site = work / "artifacts/manual/html"
    site.mkdir(parents=True)
    results = work / "results"
    (results / "runs").mkdir(parents=True)
    folder = fixtures[current][1]
    shutil.copytree(folder, results / "runs" / folder.name)
    rebuild_index(results)
    assemble(results, site / "docs/reports")
    shutil.copytree(site / "docs/reports", work / "docs/reports")
    os.chdir(work)
    assert vr.main(command[3:]) == 0
    if previous.exists():
        shutil.rmtree(previous)
    shutil.copytree(site, previous)

catalog = json.loads((previous / "reports/index.json").read_text())
assert set(catalog["versions"]) == {"17.9.32", "17.9.33"}
for n, (version, folder) in fixtures.items():
    index = json.loads((previous / "reports" / version / "index.json").read_text())
    assert [run["id"] for run in index["runs"]] == [folder.name]
    assert (previous / "reports" / version / "runs" / folder.name / "run.json").is_file()
rolling = json.loads((previous / "docs/reports/index.json").read_text())
assert [run["id"] for run in rolling["runs"]] == [fixtures[20][1].name]
"""


def test_configured_command_preserves_versions_across_deployments(tmp_path: Path) -> None:
    import sys

    command = versioned_command()
    result = subprocess.run(
        [sys.executable, "-c", HARNESS, str(tmp_path), json.dumps(command)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
