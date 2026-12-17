# SPDX-License-Identifier: Apache-2.0
"""Assemble a qualification bundle from explicitly approved Results artifacts."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import tempfile
from uuid import UUID


def save_run(*args, **kwargs):
    # Imported on use so the validation helpers load in a venv without the released packages.
    from livingproof_results import save_run as released_save_run

    return released_save_run(*args, **kwargs)


def call(*args):
    subprocess.run(args, check=True)


def identity(path):
    data = path.read_bytes()
    return json.loads(data)["id"], sha256(data).hexdigest()


def fixture(root, outputs):
    from livingproof_results import RunWriter

    root.mkdir(parents=True, exist_ok=False)
    for name in ("published-a", "pr-only", "main-no-publish", "published-d"):
        writer = RunWriter(root / (name + "-run"))
        evidence = root / (name + ".txt")
        evidence.write_text(f"Synthetic qualification evidence: {name}\n")
        writer.add_file(evidence, "file", title="Synthetic evidence",
                        description="Generated for release qualification only.",
                        dest=f"evidence/{name}.txt")
        writer.add_evaluator("publication-scope", title="Qualification fixture",
                             version="1.0.0", verdict="PASS")
        writer.finish(trial=name, verdict="PASS")
        store = root / name
        save_run(store, root / (name + "-run"))
        run_id, digest = identity(store / "runs" / writer.id / "run.json")
        with outputs.open("a") as out:
            print(f"{name}-run={run_id}\n{name}-sha={digest}", file=out)


def approved_rows(path):
    rows = json.loads(path.read_text())
    if not isinstance(rows, list) or not 1 <= len(rows) <= 20:
        raise ValueError("An explicit list of one to twenty approved snapshots is required")
    runs, artifacts = set(), set()
    for row in rows:
        if not isinstance(row, dict) or set(row) != {"artifact_id", "run_id", "manifest_sha256"}:
            raise ValueError("Expected an artifact ID, run UUID, and manifest SHA-256")
        artifact, run, digest = row["artifact_id"], row["run_id"], row["manifest_sha256"]
        if (type(artifact) is not int or artifact <= 0 or not isinstance(run, str)
                or str(UUID(run)) != run or not isinstance(digest, str)
                or not re.fullmatch(r"[0-9a-f]{64}", digest)):
            raise ValueError("Invalid approved snapshot identity")
        if run in runs or artifact in artifacts:
            raise ValueError("Approve exactly one snapshot per run and artifact")
        runs.add(run)
        artifacts.add(artifact)
    return rows


def assemble(repo, selection, output):
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo):
        raise ValueError("Expected one repository in owner/name form")
    if output.exists() or output.is_symlink():
        raise ValueError("Choose a fresh output path")
    rows = approved_rows(selection)
    with tempfile.TemporaryDirectory(prefix="public-history-") as temp:
        root = Path(temp)
        staged = root / "selected"
        for row in rows:
            # Exact retrieval only. Never list or load workflow history here.
            store = root / str(row["artifact_id"])
            call("livingproof-results-github-actions", "load",
                 f"{repo}#{row['artifact_id']}", "--output", str(store))
            entries = list((store / "runs").iterdir())
            if len(entries) != 1:
                raise ValueError("Expected one run in the selected artifact")
            snapshot = entries[0]
            if identity(snapshot / "run.json") != (row["run_id"], row["manifest_sha256"]):
                raise ValueError("Selected artifact does not match the approved run or revision")
            save_run(staged, snapshot)
        call("livingproof-results", "verify", str(staged))
        call("livingproof-reporter", "assemble", "--results-dir", str(staged), "--output", str(output))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    seed = sub.add_parser("fixture")
    seed.add_argument("root", type=Path)
    seed.add_argument("outputs", type=Path)
    build = sub.add_parser("assemble")
    build.add_argument("repository")
    build.add_argument("selection", type=Path)
    build.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.command == "fixture":
        fixture(args.root, args.outputs)
    else:
        assemble(args.repository, args.selection, args.output)


if __name__ == "__main__":
    main()
