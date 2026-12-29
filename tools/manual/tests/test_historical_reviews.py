# SPDX-License-Identifier: Apache-2.0
"""Exercise late review rollover with released Results, MCP and Reporter tools."""

import json
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import shutil
import sys
from zipfile import ZipFile

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tools/manual")]

from public_history import fixture
from historical_reviews import restore_reviewed_baselines
from prepare_reports import load_history, PUBLIC_REPORTS_ROOT
from livingproof_results import verify_run
from livingproof_results_github_actions import adapter, history
from livingproof_evaluator_mcp import review_history
from livingproof_evaluator_mcp.report_reviews import compose
from livingproof_evaluator_mcp.submit_review import receive, WORKFLOW

REPO = "Living-Proof-Labs/release-qualification"
TOKEN = "synthetic-only"
QUALIFY = ".github/workflows/qualify.yml"
SUBMIT = f"https://github.com/{REPO}/actions/workflows/submit-review.yml"


def zip_run(folder):
    data = BytesIO()
    with ZipFile(data, "w") as archive:
        for file in sorted(folder.rglob("*")):
            if file.is_file():
                archive.write(file, f"runs/{folder.name}/{file.relative_to(folder)}")
    return data.getvalue()


@pytest.mark.parametrize("case", ["restored", "expired", "missing", "bad_digest", "untrusted"])
def test_review_history_rollover(tmp_path, monkeypatch, capsys, case):
    root = tmp_path / "fixtures"
    fixture(root, tmp_path / "ids")
    (original,) = (root / "published-a/runs").iterdir()
    (lookahead,) = (root / "main-no-publish/runs").iterdir()
    (recent,) = (root / "published-d/runs").iterdir()
    run_id = original.name
    original_bytes = (original / "run.json").read_bytes()
    digest = sha256(original_bytes).hexdigest()
    receipt = tmp_path / "receipt"
    receipt.mkdir()
    assert receive({
        "GITHUB_REPOSITORY": REPO, "GITHUB_RUN_ID": "40",
        "GITHUB_ACTOR": "fixture-reviewer", "GITHUB_ACTOR_ID": "111",
        "GITHUB_TRIGGERING_ACTOR": "fixture-reviewer", "GITHUB_EVENT_NAME": "workflow_dispatch",
        "GITHUB_RUN_ATTEMPT": "1", "GITHUB_REF": "refs/heads/main",
        "GITHUB_WORKFLOW_REF": f"{REPO}/{WORKFLOW}@refs/heads/main",
    }, {"inputs": {
        "run_id": run_id, "run_sha256": digest, "request_id": "synthetic-rollover",
        "verdict": "ADVISORY", "rationale": "Fixture advisory only.", "assisting_client": "fixture",
    }}, receipt)
    # Compose the authentic offer and review receipt into a synthetic successor.
    # No new grader dependency in the manual environment; the advisory leaves
    # the automated grade unchanged.
    revised = tmp_path / "revised" / run_id
    compose(original, revised, [receipt], public_run_url=f"{PUBLIC_REPORTS_ROOT}/run/{run_id}/",
            submission_workflow=SUBMIT)
    manifest_path = revised / "run.json"
    manifest = json.loads(manifest_path.read_bytes())
    manifest.update(revision=2, predecessor_sha256=digest, automated_verdict=manifest["verdict"])
    manifest_path.write_text(json.dumps(manifest))
    verify_run(revised)

    def artifact(number, name, run, archive=None, expired=False):
        return {"id": number, "name": name, "workflow_run": {"id": run}, "expired": expired,
                "digest": "sha256:" + sha256(archive or b"pair").hexdigest()}

    archives = {"10": zip_run(original), "20": zip_run(revised)}
    original_artifact = artifact(10, f"livingproof-results-{run_id}-r1", 30, archives["10"],
                                 expired=case == "expired")
    if case == "bad_digest":
        original_artifact["digest"] = "sha256:" + "a" * 64
    revisions = [artifact(20, f"livingproof-results-{run_id}-r2", 40, archives["20"]),
                 artifact(21, f"qualification-report-site-{run_id}-r2", 40)]
    def run_metadata(_owner, _repo, run, _token):
        return {"id": run, "status": "completed", "conclusion": "success",
                "head_branch": "feature" if (run == 30 and case == "untrusted") else "main",
                "event": "workflow_dispatch", "path": QUALIFY if run == 30 else WORKFLOW,
                "head_repository": {"full_name": REPO}}

    monkeypatch.setattr(adapter, "resolve_default_branch", lambda *_a, **_k: "main")
    monkeypatch.setattr(history, "list_revision_workflow_artifacts", lambda *_a, **_k: revisions)
    monkeypatch.setattr(history, "list_repository_artifacts", lambda *_a, **_k:
                        [] if case == "missing" else [original_artifact])
    monkeypatch.setattr(history, "fetch_workflow_run", run_metadata)
    downloaded = []
    def download(_owner, _repo, artifact_id, token):
        assert token == TOKEN
        downloaded.append(artifact_id)
        return archives[artifact_id]
    monkeypatch.setattr(adapter, "download_artifact_zip", download)
    monkeypatch.setenv("GH_TOKEN", TOKEN)

    results = tmp_path / "recent"
    for folder in (recent, lookahead):
        shutil.copytree(folder, results / "runs" / folder.name)
    if case == "bad_digest":
        with pytest.raises(ValueError, match="digest verification"):
            restore_reviewed_baselines(REPO, results, [recent.name], tmp_path, TOKEN)
        return
    restored = restore_reviewed_baselines(REPO, results, [recent.name], tmp_path, TOKEN)
    assert not (results / "runs" / lookahead.name).exists()
    if case != "restored":
        assert restored == [] and downloaded == []
        assert "original Results missing or expired" in capsys.readouterr().err
        return

    assert restored == [run_id] and downloaded == ["10"]
    assert (results / "runs" / run_id / "run.json").read_bytes() == original_bytes
    # Exercise the exact manual assembly entry point through the same synthetic
    # artifact store (the production subprocess delegates to this same API).
    downloaded.clear()
    work = tmp_path / "build"
    work.mkdir()
    viewer = tmp_path / "published"
    viewer.mkdir()
    monkeypatch.setattr("prepare_reports.tool", lambda name: name)

    def runner(args, env):
        assert env["GH_TOKEN"] == TOKEN
        if args[1] == "list":
            return json.dumps({"items": [{"name": f"livingproof-results-{recent.name}-r1"}]})
        out = Path(args[args.index("--output") + 1])
        if args[1] == "load":
            assert args[args.index("--limit") + 1] == "1"
            for folder in (recent, lookahead):
                shutil.copytree(folder, out / "runs" / folder.name)
            (out / "index.json").write_text(json.dumps({
                "runs": [{"id": recent.name}], "more_available": True,
            }))
        else:
            assert args[1:3] == ["-m", "livingproof_evaluator_mcp.review_history"]
            review_history.prepare_history(
                Path(args[args.index("--results-dir") + 1]), out, repo=REPO,
                public_report_root=PUBLIC_REPORTS_ROOT, submission_workflow=SUBMIT,
                original_workflow=QUALIFY, site_prefix="qualification-report-site-",
            )
        return "{}"

    result = load_history(REPO, 1, work, viewer, {"GH_TOKEN": TOKEN}, runner)
    assert result.more_available and [r["id"] for r in result.runs] == [recent.name]
    assert downloaded == ["10", "20"]
    assert {r["id"] for r in json.loads((viewer / "index.json").read_bytes())["runs"]} == {
        recent.name, run_id,
    }
    published = viewer / "runs" / run_id
    assert verify_run(published).manifest["revision"] == 2
    assert (published / "run.json").read_bytes() == manifest_path.read_bytes()
    for artifact_entry in verify_run(original).artifacts:
        assert (published / artifact_entry.path).read_bytes() == (original / artifact_entry.path).read_bytes()
    assert (published / "evaluators/ai-agent/output/source-run.json").read_bytes() == original_bytes
    page = (viewer / "run" / run_id / "index.html").read_text()
    assert "fixture-reviewer" in page and "Fixture advisory only." in page
    assert f"../../index.html#run={run_id}" in page
    assert (viewer / "history/run" / run_id / "index.html").is_file()
