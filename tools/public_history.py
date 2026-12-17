# SPDX-License-Identifier: Apache-2.0
"""Assemble a qualification bundle from explicitly approved Results artifacts."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import tarfile
import tempfile
from uuid import UUID

MISMATCH_MESSAGE = "Selected artifact does not match the approved run or revision"
# Fixture names: the two a caller approves for publication, and the two it does not.
APPROVED = ("published-a", "published-d")
UNAPPROVED = ("pr-only", "main-no-publish")
BUNDLE = "public-history"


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
                raise ValueError(MISMATCH_MESSAGE)
            save_run(staged, snapshot)
        call("livingproof-results", "verify", str(staged))
        call("livingproof-reporter", "assemble", "--results-dir", str(staged), "--output", str(output))


def fixture_identity(fixtures, name):
    """The run UUID and manifest SHA-256 of one saved fixture store."""
    (snapshot,) = (fixtures / name / "runs").iterdir()
    return identity(snapshot / "run.json")


def parse_artifacts(values):
    """Turn NAME=ID arguments into {name: artifact id}, for the approved fixtures only."""
    artifacts = {}
    for value in values:
        name, separator, artifact = value.partition("=")
        if not separator or not artifact.isdecimal() or int(artifact) <= 0 or name in artifacts:
            raise ValueError(f"Expected one NAME=ID per approved fixture, not {value!r}")
        artifacts[name] = int(artifact)
    if set(artifacts) != set(APPROVED):
        raise ValueError(f"Expected artifact IDs for exactly {sorted(APPROVED)}, got {sorted(artifacts)}")
    return artifacts


def require_exact_bundle(site, approved, unapproved):
    """Assert the bundle holds exactly the approved runs and evidence, and write its listing.

    approved and unapproved map a fixture name to its run UUID. Returns the paths of the
    tar archive and of the file listing written beside the bundle.
    """
    assert (site / "index.html").stat().st_size > 0, "The bundle has no index.html"
    index = json.loads((site / "index.json").read_text())
    ids = sorted(row["id"] for row in index["runs"])
    assert index["count"] == len(approved) and ids == sorted(approved.values()), index
    for name, run in approved.items():
        evidence = site / "runs" / run / "evidence" / f"{name}.txt"
        assert evidence.is_file() and evidence.stat().st_size > 0, f"Missing evidence {evidence}"
    archive = site.parent / "qualified-history.tar"
    listing = site.parent / "qualified-history-files.txt"
    with tarfile.open(archive, "w") as tar:
        tar.add(site, arcname=".")
    with tarfile.open(archive) as tar:
        names = tar.getnames()
    listing.write_text("".join(f"{name}\n" for name in names))
    for name, run in unapproved.items():
        leaked = [entry for entry in names if run in entry or f"{name}.txt" in entry]
        assert not leaked, f"Unapproved run or evidence would be published: {leaked}"
    return archive, listing


def qualify_exact(repo, fixtures, workdir, artifacts):
    """Assemble the approved snapshots by exact ID and prove nothing else is published.

    Writes approved.json, mismatched.json, the bundle, its tar and its listing under workdir.
    """
    identities = {name: fixture_identity(fixtures, name) for name in APPROVED + UNAPPROVED}
    rows = [
        {"artifact_id": artifacts[name], "run_id": identities[name][0],
         "manifest_sha256": identities[name][1]}
        for name in APPROVED
    ]
    approved_path = workdir / "approved.json"
    approved_path.write_text(json.dumps(rows))
    site = workdir / BUNDLE
    assemble(repo, approved_path, site)

    # Negative control: a wrong manifest hash must be rejected, with nothing written.
    mismatched = [dict(rows[0], manifest_sha256="0" * 64)] + rows[1:]
    mismatched_path = workdir / "mismatched.json"
    mismatched_path.write_text(json.dumps(mismatched))
    refused = workdir / "unapproved-history"
    try:
        assemble(repo, mismatched_path, refused)
    except ValueError as error:
        assert MISMATCH_MESSAGE in str(error), f"Unexpected rejection: {error}"
    else:
        raise AssertionError("Mismatched manifest was accepted")
    assert not refused.exists() and not refused.is_symlink(), "A rejected selection wrote output"

    archive, listing = require_exact_bundle(
        site,
        {name: identities[name][0] for name in APPROVED},
        {name: identities[name][0] for name in UNAPPROVED},
    )
    print(f"Qualified exact-ID History: {', '.join(APPROVED)} published; "
          f"{', '.join(UNAPPROVED)} excluded; wrote {archive.name} and {listing.name}.")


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
    exact = sub.add_parser("qualify-exact", help="assemble the approved fixtures and prove the rest stay out")
    exact.add_argument("repository")
    exact.add_argument("fixtures", type=Path, help="directory written by the fixture command")
    exact.add_argument("workdir", type=Path, help="existing directory for the bundle and records")
    exact.add_argument("--artifact", action="append", default=[], metavar="NAME=ID",
                       help="Actions artifact ID of an approved fixture; give published-a and published-d")
    args = parser.parse_args()
    if args.command == "fixture":
        fixture(args.root, args.outputs)
    elif args.command == "assemble":
        assemble(args.repository, args.selection, args.output)
    else:
        qualify_exact(args.repository, args.fixtures, args.workdir, parse_artifacts(args.artifact))


if __name__ == "__main__":
    main()
