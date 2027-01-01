# SPDX-License-Identifier: Apache-2.0
"""Exercise released workflow History against synthetic GitHub metadata and ZIPs.

Qualifies which saved runs the released Results GitHub Actions loader puts in a
workflow History for the customer template's verify-and-report.yml: every saved
default-branch run, including one that saved without publishing, and no pull
request run unless PR opt-in is requested. The GitHub metadata and archives are
synthetic, so no network or credential is used.

Internal hook, pinned. Public callers only get the CLI, which cannot take
synthetic metadata. This script therefore imports
livingproof_results_github_actions.adapter.load_workflow_artifact, an internal
function, to inject json_fetcher and zip_fetcher. It is pinned to
livingproof-results-github-actions 4.8.17 (the pin in
.github/workflows/qualify-public-history.yml and tools/manual/requirements.in),
and require_adapter() fails loudly, before anything runs, if the installed version
or the function's signature drifts. Update the pin and this check together.
"""
from importlib.metadata import version
import inspect
from io import BytesIO
import json
from pathlib import Path
import sys
from zipfile import ZipFile

from public_history import call, fixture

ADAPTER_VERSION = "4.8.17"
ADAPTER_PARAMETERS = (
    "owner", "repo", "workflow", "output_dir", "token",
    "name_prefix", "limit", "include_pull_requests", "include_workflow_dispatch",
    "json_fetcher", "zip_fetcher", "notify_legacy",
)

OWNER = "Living-Proof-Labs"
REPO = "release-qualification"
WORKFLOW = "verify-and-report.yml"
SAVE_PREFIX = "livingproof-results-"
LIMIT = 20
TOKEN = "synthetic-fixture-token"
REPO_PATH = f"https://api.github.com/repos/{OWNER}/{REPO}"


def require_adapter():
    """Return the internal loader, or fail loudly if it is not the pinned release."""
    installed = version("livingproof-results-github-actions")
    if installed != ADAPTER_VERSION:
        raise RuntimeError(
            f"livingproof-results-github-actions {installed} is installed, but this check is "
            f"pinned to {ADAPTER_VERSION}; update the pin and review the internal hook together"
        )
    from livingproof_results_github_actions.adapter import load_workflow_artifact

    parameters = tuple(inspect.signature(load_workflow_artifact).parameters)
    if parameters != ADAPTER_PARAMETERS:
        raise RuntimeError(
            f"load_workflow_artifact signature drifted: expected {ADAPTER_PARAMETERS}, "
            f"found {parameters}"
        )
    return load_workflow_artifact


def zip_store(store):
    data = BytesIO()
    with ZipFile(data, "w") as archive:
        for file in sorted((store / "runs").rglob("*")):
            if file.is_file():
                archive.write(file, file.relative_to(store))
    return data.getvalue()


def files_under(root):
    return {
        path.relative_to(root): path.read_bytes()
        for path in root.rglob("*")
        if path.is_file()
    }


def require_membership(results, runs):
    index = json.loads((results / "index.json").read_text())
    assert index["count"] == len(runs), index
    assert {row["id"] for row in index["runs"]} == runs, index
    assert {path.name for path in (results / "runs").iterdir()} == runs


def qualify(root):
    load_workflow_artifact = require_adapter()
    fixtures = root / "fixtures"
    root.mkdir(parents=True)
    fixture(fixtures, root / "fixture-identities.txt")
    # A and D trigger publication; C only saves on main. These all use the
    # same standard Results name. B models a pull request targeting main.
    entries = [
        # artifact ID, GitHub run ID, fixture, event
        (4, 104, "published-d", "workflow_dispatch"),
        (3, 103, "main-no-publish", "workflow_dispatch"),
        (2, 102, "pr-only", "pull_request"),
        (1, 101, "published-a", "workflow_dispatch"),
    ]
    snapshots = {}
    archives = {}
    metadata = {
        REPO_PATH: {"default_branch": "main"},
        f"{REPO_PATH}/actions/workflows?per_page=100": {
            "workflows": [{"id": 80, "path": f".github/workflows/{WORKFLOW}"}],
        },
        f"{REPO_PATH}/actions/workflows/80/runs?per_page=100": {
            "workflow_runs": [
                {"id": run, "event": event, "head_branch": "main",
                 "head_repository": {"full_name": f"{OWNER}/{REPO}"}}
                for _, run, _, event in entries
            ],
        },
    }
    for artifact, run, label, _ in entries:
        store = fixtures / label
        (snapshot,) = (store / "runs").iterdir()
        snapshots[artifact] = snapshot
        archives[artifact] = zip_store(store)
        metadata[f"{REPO_PATH}/actions/runs/{run}/artifacts?per_page=100"] = {
            "artifacts": [{"id": artifact, "name": f"{SAVE_PREFIX}{snapshot.name}-r1"}],
        }

    def fetch_json(url, token):
        assert token == TOKEN
        # No real GitHub calls or credentials: unknown fixture paths fail.
        return metadata[url]

    def load(output, *, include_pr=False, limit=LIMIT):
        downloads = []

        def fetch_zip(owner, repo, artifact, token):
            assert (owner, repo, token) == (OWNER, REPO, TOKEN)
            downloads.append(int(artifact))
            return archives[int(artifact)]

        load_workflow_artifact(
            OWNER, REPO, WORKFLOW, output, TOKEN, name_prefix=SAVE_PREFIX, limit=limit,
            include_pull_requests=include_pr, json_fetcher=fetch_json, zip_fetcher=fetch_zip,
        )
        return set(downloads)

    # Show why a multi-run report opts into a higher limit, and demonstrate
    # that PR opt-in is the behavior we deliberately do not use.
    single = root / "single"
    load(single, limit=1)
    single_index = json.loads((single / "index.json").read_text())
    assert single_index["count"] == 1 and single_index["more_available"], single_index
    pr_allowed = root / "pr-opt-in"
    assert load(pr_allowed, include_pr=True) == {1, 2, 3, 4}
    require_membership(pr_allowed, {snapshot.name for snapshot in snapshots.values()})

    results = root / "selected"
    assert load(results) == {1, 3, 4}
    call("livingproof-results", "verify", str(results))
    site = root / "site"
    call("livingproof-reporter", "assemble", "--results-dir", str(results), "--output", str(site))
    selected = {snapshots[i].name for i in (1, 3, 4)}
    require_membership(site, selected)
    assert (site / "index.html").is_file()
    assert json.loads((site / "index.json").read_text())["source"] == {
        "kind": "github-actions-artifacts", "location": f"{OWNER}/{REPO}", "ref": "main",
    }
    for artifact in (1, 3, 4):
        source = snapshots[artifact]
        assert files_under(site / "runs" / source.name) == files_under(source)
    print("Qualified default-branch History: A, C, and D; PR B excluded; exact evidence.")


if __name__ == "__main__":
    qualify(Path(sys.argv[1]))
