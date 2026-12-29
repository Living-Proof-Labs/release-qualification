# SPDX-License-Identifier: Apache-2.0
"""Restore exact original Results for retained late reviews outside recent History."""

from __future__ import annotations

import re
import shutil
import sys
from hashlib import sha256
from pathlib import Path
from uuid import UUID


def restore_reviewed_baselines(repository, results, indexed_runs, work, token):
    """Stage verified originals only; review_history applies the actual revisions.

    The recent loader's extra lookahead run is not part of its selected window.
    Retained accepted review revisions are explicit exceptions to that window.
    """
    from livingproof_results import RunSnapshot, select_latest_snapshot, verify_run
    from livingproof_results_github_actions import adapter, history

    from prepare_reports import QUALIFY_WORKFLOW, SUBMIT_REVIEW_WORKFLOW, RESULTS_PREFIX, REVIEW_SITE_PREFIX

    owner, repo = adapter.parse_owner_repo(repository)
    branch = adapter.resolve_default_branch(owner, repo, token)
    receiver = f".github/workflows/{SUBMIT_REVIEW_WORKFLOW}"
    producer = f".github/workflows/{QUALIFY_WORKFLOW}"
    artifacts = history.list_revision_workflow_artifacts(
        owner, repo, token, revision_workflow=receiver, default_branch=branch,
    )
    recent = set(indexed_runs)
    # The adapter stages a lookahead run to compute more_available; don't
    # publish it just because its folder happens to exist.
    for entry in (results / "runs").iterdir():
        if entry.name not in recent:
            shutil.rmtree(entry)

    pattern = re.compile(rf"{re.escape(RESULTS_PREFIX)}([0-9a-f-]{{36}})-r([1-9][0-9]*)")
    targets = set()
    for artifact in artifacts:
        match = pattern.fullmatch(artifact.get("name", ""))
        if match and int(match[2]) >= 2 and not artifact.get("expired"):
            run_id = match[1]
            if str(UUID(run_id)) == run_id and UUID(run_id).version == 7 and run_id not in recent:
                targets.add(run_id)

    added = []
    for run_id in sorted(targets):
        name = f"{RESULTS_PREFIX}{run_id}-r1"
        originals = []
        for artifact in history.list_repository_artifacts(owner, repo, token, name=name):
            if artifact.get("name") != name:
                continue
            run = (artifact.get("workflow_run") or {}).get("id")
            if type(run) is not int or run < 1:
                continue
            if history.is_trusted_workflow_run(
                history.fetch_workflow_run(owner, repo, run, token),
                repo=repository, workflow=producer, default_branch=branch,
                allowed_events=("workflow_dispatch",),
            ):
                originals.append(artifact)
        has_qualification_site = any(
            a.get("name", "").startswith(f"{REVIEW_SITE_PREFIX}{run_id}-r")
            for a in artifacts
        )
        if not originals and not has_qualification_site:
            continue  # Other receiver lanes are not part of Qualify History.
        revisions = history.find_revision_candidates(
            run_id, artifacts, repo=repository, default_branch=branch,
            revision_workflow=receiver, paired_artifact_prefix=REVIEW_SITE_PREFIX,
            token=token,
        )
        if not revisions:
            continue
        retained = [a for a in originals if not a.get("expired")]
        if not retained:
            print(f"Qualification reviewed run {run_id}: original Results missing or expired; "
                  "cannot restore its report.", file=sys.stderr)
            continue
        choices = []
        for artifact in retained:
            number = artifact.get("id")
            digest = artifact.get("digest")
            if type(number) is not int or number < 1 or not isinstance(digest, str) or not re.fullmatch(
                r"sha256:[0-9a-f]{64}", digest
            ):
                raise ValueError(f"Missing exact artifact identity/digest for historical run {run_id}.")

            def verified_zip(owner, repo, artifact_id, token):
                data = adapter.download_artifact_zip(owner, repo, artifact_id, token)
                if "sha256:" + sha256(data).hexdigest() != digest:
                    raise ValueError(f"Historical artifact {artifact_id} failed GitHub digest verification.")
                return data

            loaded = work / f"historical-original-{number}"
            adapter.load_artifact(f"{repository}#{number}", loaded, token, fetcher=verified_zip)
            folders = list((loaded / "runs").iterdir())
            if len(folders) != 1 or folders[0].name != run_id:
                raise ValueError(f"Historical artifact {number} must contain exactly runs/{run_id}/.")
            path = folders[0]
            original = verify_run(path)
            state = RunSnapshot.from_manifest(
                original.manifest, manifest_sha256=sha256((path / "run.json").read_bytes()).hexdigest(),
            )
            if state.run_id != run_id or state.revision != 1:
                raise ValueError(f"Historical artifact {number} is not the expected original revision.")
            choices.append((state, path))
        selected = select_latest_snapshot(run_id, (state for state, _ in choices))
        path = next(path for state, path in choices if state == selected)
        shutil.copytree(path, results / "runs" / run_id)
        added.append(run_id)
    return added
