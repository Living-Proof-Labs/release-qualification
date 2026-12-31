# SPDX-License-Identifier: Apache-2.0
"""Compute protected qualification versions and restore missing ones from stored results."""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

REPOSITORY = "Living-Proof-Labs/release-qualification"
TEMPLATE = "Living-Proof-Labs/verification-report-template"
WORKFLOW = "qualify.yml"
SITE = "https://docs.livingprooflabs.com/release-qualification/"
KEEP = 3
MAX_SIZE_MB = 950
FORMAT = "livingproof-versioned-reports/2"
VERSION = r"[0-9]+(?:[.][0-9]+){2}"
UUID = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
TEMPLATE_WORKFLOW = ".github/workflows/verify-and-report.yml"
RUNTIME = re.compile(
    r"^\s*RUNTIME:\s*['\"]?[^\s'\"]+:("
    + VERSION
    + r")(?:@sha256:[0-9a-f]{64})?['\"]?\s*(?:#.*)?$",
    re.MULTILINE,
)
REPORT_LINK = re.compile(
    r"https?://docs[.]livingprooflabs[.]com/release-qualification/"
    r"(?P<path>[^\s)<>\]\"']*)"
)


class PublishError(RuntimeError):
    pass


def vkey(version: str) -> tuple[int, ...]:
    return tuple(int(x) for x in version.lstrip("v").split("."))


class _Redirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        redirected = super().redirect_request(req, fp, code, msg, headers, newurl)
        if redirected is not None:
            old = urllib.parse.urlsplit(req.full_url)
            new = urllib.parse.urlsplit(newurl)
            if (old.scheme, old.netloc) != (new.scheme, new.netloc):
                redirected.remove_header("Authorization")
        return redirected


class Client:
    def __init__(self, token: str | None = None):
        self.token = (
            token
            if token is not None
            else (os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN") or "")
        )
        self.opener = urllib.request.build_opener(_Redirect())
        self.cache: dict[str, Any] = {}

    def get(self, path: str, missing_ok: bool = False) -> Any:
        if path in self.cache:
            return self.cache[path]
        headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": "release-qualification-protected-reports",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if self.token:
            headers["Authorization"] = "Bearer " + self.token
        url = "https://api.github.com/" + path.lstrip("/")
        request = urllib.request.Request(url, headers=headers)
        try:
            with self.opener.open(request, timeout=60) as response:
                value = json.loads(response.read())
        except urllib.error.HTTPError as exc:
            if missing_ok and exc.code == 404:
                value = None
            else:
                raise PublishError(f"Could not read {url}: HTTP {exc.code}") from exc
        except (urllib.error.URLError, TimeoutError) as exc:
            raise PublishError(f"Could not read {url}: {exc}") from exc
        self.cache[path] = value
        return value

    def pages(self, path: str, key: str | None = None) -> list[Any]:
        result: list[Any] = []
        page = 1
        separator = "&" if "?" in path else "?"
        while True:
            data = self.get(f"{path}{separator}per_page=100&page={page}")
            batch = data.get(key, []) if key else data
            if not isinstance(batch, list):
                raise PublishError(f"Unexpected GitHub response for {path}.")
            result.extend(batch)
            if len(batch) < 100:
                return result
            page += 1

    def file(self, repository: str, path: str, ref: str) -> str | None:
        data = self.get(
            f"repos/{repository}/contents/{urllib.parse.quote(path, safe='/')}"
            f"?ref={urllib.parse.quote(ref, safe='')}",
            missing_ok=True,
        )
        if data is None:
            return None
        if not isinstance(data, dict) or data.get("encoding") != "base64":
            raise PublishError(f"Could not decode {repository}/{path} at {ref}.")
        return base64.b64decode(data["content"]).decode("utf-8")


def last_passing(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        ref = data["image"]["ref"]
        match = re.fullmatch(r"[^\s]+:(" + VERSION + r")(?:@sha256:[0-9a-f]{64})?", ref)
        if not match:
            raise ValueError(f"image reference has no version: {ref!r}")
        run = data.get("run") or {}
        return {
            "version": match.group(1),
            "run": str(run["id"]) if run.get("id") else None,
        }
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise PublishError(
            f"Could not read the last passing version from {path}: {exc}"
        ) from exc


def citations(text: str | None) -> tuple[set[str], set[str], bool]:
    """Return directly cited versions, cited legacy rolling-run identifiers, and any citation."""
    versions: set[str] = set()
    runs: set[str] = set()
    cited = False
    for match in REPORT_LINK.finditer(text or ""):
        path = urllib.parse.unquote(match.group("path"))
        direct = re.match(r"reports/(" + VERSION + r")(?:[/]?.*)?$", path)
        if direct:
            versions.add(direct.group(1))
            cited = True
            continue
        if path == "docs/reports" or path.startswith(
            ("docs/reports/", "docs/reports#", "docs/reports?")
        ):
            cited = True
            legacy = re.findall(
                r"(?:#run[=/]|/runs?/|/history/runs/)(" + UUID + r")", path
            )
            runs.update(legacy)
    return versions, runs, cited


class Stored:
    """Completed default-branch Qualify runs and their saved result artifacts."""

    def __init__(self, client: Any):
        self.client = client
        self._runs: list[dict[str, Any]] | None = None
        self._artifacts: dict[int, list[dict[str, Any]]] = {}

    def runs(self) -> list[dict[str, Any]]:
        if self._runs is None:
            branch = self.client.get(f"repos/{REPOSITORY}")["default_branch"]
            runs = self.client.pages(
                f"repos/{REPOSITORY}/actions/workflows/{WORKFLOW}/runs"
                f"?branch={urllib.parse.quote(branch, safe='')}",
                "workflow_runs",
            )
            selected = []
            for run in runs:
                head = (run.get("head_repository") or {}).get("full_name", "")
                if (
                    run.get("head_branch") == branch
                    and str(head).casefold() == REPOSITORY.casefold()
                    and run.get("event") in ("workflow_dispatch", "push")
                ):
                    selected.append(run)
            self._runs = sorted(selected, key=lambda r: int(r["id"]), reverse=True)
        return self._runs

    def completed(self) -> list[dict[str, Any]]:
        return [
            r
            for r in self.runs()
            if r.get("status") == "completed"
            and r.get("conclusion") in ("success", "failure")
        ]

    def version(self, run: dict[str, Any]) -> str | None:
        text = self.client.file(
            REPOSITORY, f".github/workflows/{WORKFLOW}", str(run["head_sha"])
        )
        match = RUNTIME.search(text or "")
        return match.group(1) if match else None

    def artifacts(self, run_id: int) -> list[dict[str, Any]]:
        if run_id not in self._artifacts:
            path = f"repos/{REPOSITORY}/actions/runs/{run_id}/artifacts"
            first = self.client.get(path + "?per_page=100&page=1")
            batch = list(first.get("artifacts") or [])
            total = int(first.get("total_count") or len(batch))
            pages = (total + 99) // 100

            def fetch(page: int) -> list[dict[str, Any]]:
                return list(
                    self.client.get(path + f"?per_page=100&page={page}").get(
                        "artifacts"
                    )
                    or []
                )

            if pages > 1:
                with ThreadPoolExecutor(max_workers=5) as pool:
                    for extra in pool.map(fetch, range(2, pages + 1)):
                        batch.extend(extra)
            selected: dict[str, tuple[int, dict[str, Any]]] = {}
            for artifact in batch:
                match = re.fullmatch(
                    r"livingproof-results-(" + UUID + r")-r([1-9][0-9]*)",
                    str(artifact.get("name") or ""),
                )
                if match:
                    result, revision = match.group(1), int(match.group(2))
                    if result not in selected or revision > selected[result][0]:
                        selected[result] = (revision, artifact)
            self._artifacts[run_id] = [selected[k][1] for k in sorted(selected)]
        return self._artifacts[run_id]

    def find(
        self, version: str, preferred: str | None = None
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        runs = list(self.completed())
        if preferred:
            runs.sort(key=lambda r: str(r["id"]) != str(preferred))
        for run in runs:
            if self.version(run) != version:
                continue
            artifacts = self.artifacts(int(run["id"]))
            if not artifacts:
                continue
            expired = [a for a in artifacts if a.get("expired")]
            if expired:
                raise PublishError(
                    f"Protected version {version} cannot be restored completely: "
                    f"{len(expired)} of {len(artifacts)} stored results from workflow run "
                    f"{run['id']} have expired."
                )
            return run, artifacts
        raise PublishError(
            f"Protected version {version} is missing and no stored results are available. "
            "Workflow artifacts expire; refusing to publish without it."
        )


def resolve_legacy(stored: Stored, identifiers: set[str]) -> dict[str, str]:
    """Map legacy rolling citations to versions using saved result artifact names."""
    remaining = set(identifiers)
    found: dict[str, str] = {}

    def scan(run: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        return run, stored.artifacts(int(run["id"]))

    runs = stored.completed()
    # Search newest runs first in small parallel groups.
    with ThreadPoolExecutor(max_workers=4) as pool:
        for start in range(0, len(runs), 4):
            if not remaining:
                break
            for run, artifacts in pool.map(scan, runs[start : start + 4]):
                for artifact in artifacts:
                    name = str(artifact["name"])
                    identifier = name[len("livingproof-results-") :].rsplit("-r", 1)[0]
                    if identifier in remaining:
                        version = stored.version(run)
                        if version:
                            found[identifier] = version
                            remaining.remove(identifier)
    return found


def compute_protected(client: Any, last_passing_path: Path) -> dict[str, Any]:
    sources: dict[str, set[str]] = {}

    def add(version: str, source: str) -> None:
        sources.setdefault(version, set()).add(source)

    last = last_passing(last_passing_path)
    add(last["version"], "qualification/last-passing.json")
    documents: list[tuple[str, str, str | None]] = []

    for pr in client.pages(f"repos/{TEMPLATE}/pulls?state=open"):
        documents.append(
            (
                f"{TEMPLATE}#{pr['number']}",
                pr.get("body") or "",
                (pr.get("head") or {}).get("sha"),
            )
        )

    tagged = [
        t
        for t in client.pages(f"repos/{TEMPLATE}/tags")
        if re.fullmatch(r"v[0-9]+[.][0-9]+[.][0-9]+", str(t.get("name") or ""))
    ]
    tagged.sort(key=lambda t: vkey(t["name"]), reverse=True)
    releases = {
        r["tag_name"]: r
        for r in client.pages(f"repos/{TEMPLATE}/releases")
        if not r.get("draft")
    }

    if tagged:
        latest = tagged[0]
        latest_sha = latest["commit"]["sha"]
        latest_name = latest["name"]
        if len(tagged) > 1:
            comparison = client.get(
                f"repos/{TEMPLATE}/compare/{urllib.parse.quote(tagged[1]['name'], safe='')}..."
                f"{urllib.parse.quote(latest_name, safe='')}"
            )
            commits = comparison.get("commits") or []
            if int(comparison.get("total_commits") or len(commits)) > len(commits):
                raise PublishError(
                    "The latest template release has too many commits to inspect."
                )
        else:
            commits = [{"sha": latest_sha, "commit": {"message": ""}}]
        latest_shas = {c["sha"] for c in commits}
        numbers: set[int] = set()
        for commit in commits:
            message = (commit.get("commit") or {}).get("message") or ""
            for match in re.finditer(r"(?:[(]#|Merge pull request #)([0-9]+)", message):
                numbers.add(int(match.group(1)))
        release_notes = (releases.get(latest_name) or {}).get("body") or ""
        documents.append((f"{TEMPLATE}@{latest_name}", release_notes, latest_sha))
        for path in ("README.md", TEMPLATE_WORKFLOW):
            text = client.file(TEMPLATE, path, latest_sha)
            if text:
                documents.append((f"{TEMPLATE}@{latest_name}/{path}", text, latest_sha))

        tagged_shas = {t["commit"]["sha"] for t in tagged}
        for pr in client.pages(f"repos/{TEMPLATE}/pulls?state=closed"):
            if not pr.get("merged_at"):
                continue
            body = pr.get("body") or ""
            source = f"{TEMPLATE}#{pr['number']}"
            sha = pr.get("merge_commit_sha")
            if int(pr["number"]) in numbers or sha in latest_shas:
                documents.append(
                    (source, body, sha or (pr.get("head") or {}).get("sha"))
                )
                continue
            # Earlier tagged releases retain protection only for explicit stable
            # versioned links. Legacy links were published before versioned reports.
            direct, _, _ = citations(body)
            if direct and sha:
                contained = sha in tagged_shas
                if not contained:
                    comparison = client.get(
                        f"repos/{TEMPLATE}/compare/{sha}..."
                        f"{urllib.parse.quote(latest_name, safe='')}"
                    )
                    contained = comparison.get("status") in ("ahead", "identical")
                if contained:
                    for version in direct:
                        add(version, source)

        for tag in tagged[1:]:
            body = (releases.get(tag["name"]) or {}).get("body") or ""
            direct, _, _ = citations(body)
            for version in direct:
                add(version, f"{TEMPLATE}@{tag['name']}")

    legacy_documents: list[tuple[str, set[str], str | None]] = []
    for source, body, ref in documents:
        direct, legacy, cited = citations(body)
        for version in direct:
            add(version, source)
        # New citations name the version in the URL. Legacy rolling links are
        # resolved only when the document has not moved to versioned links.
        if not direct and cited:
            legacy_documents.append((source, legacy, ref))

    stored = Stored(client)
    # Legacy rolling links do not contain a version. Prefer the version that
    # the template document explicitly says was qualified. Earlier runs linked
    # only for comparison do not become protected.
    remaining: list[tuple[str, set[str], str | None]] = []
    for source, legacy, ref in legacy_documents:
        body = next((b for s, b, _ in documents if s == source), "")
        matches = re.findall(
            r"livingproof[\x60]?\s+(" + VERSION + r")\s+(?:is\s+)?qualified\b",
            body,
            re.IGNORECASE,
        )
        if matches:
            for version in matches:
                add(version, source)
        else:
            remaining.append((source, legacy, ref))

    identifiers = set().union(*(item[1] for item in remaining)) if remaining else set()
    resolved = resolve_legacy(stored, identifiers) if identifiers else {}
    for source, legacy, ref in remaining:
        versions = {resolved[i] for i in legacy if i in resolved}
        if any(i not in resolved for i in legacy) or not legacy:
            runtime = None
            if ref:
                workflow = client.file(TEMPLATE, TEMPLATE_WORKFLOW, ref)
                match = RUNTIME.search(workflow or "")
                runtime = match.group(1) if match else None
            if runtime is None:
                raise PublishError(
                    f"Could not determine the qualification version cited by {source}."
                )
            versions.add(runtime)
        for version in versions:
            add(version, source)

    ordered = sorted(sources, key=vkey, reverse=True)
    return {
        "versions": ordered,
        "sources": {v: sorted(sources[v]) for v in ordered},
        "last_passing": last,
    }


def read_previous(site: str) -> dict[str, Any] | None:
    url = (
        site.rstrip("/")
        + "/reports/index.json?"
        + urllib.parse.urlencode({"protected-reports": str(time.time_ns())})
    )
    request = urllib.request.Request(
        url,
        headers={"Cache-Control": "no-cache", "User-Agent": "release-qualification"},
    )
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            data = json.loads(response.read())
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None
        raise PublishError(f"Could not read {url}: HTTP {exc.code}") from exc
    except urllib.error.URLError as exc:
        raise PublishError(f"Could not read {url}: {exc.reason}") from exc
    if (
        not isinstance(data, dict)
        or data.get("format") != FORMAT
        or not isinstance(data.get("versions"), dict)
    ):
        raise PublishError(f"{url} is not a versioned report catalog.")
    return data


def github_output(values: dict[str, str]) -> None:
    output = os.environ.get("GITHUB_OUTPUT")
    if output:
        with open(output, "a", encoding="utf-8") as handle:
            handle.writelines(f"{key}={value}\n" for key, value in values.items())


def recorded_version(manifest: dict[str, Any]) -> str | None:
    provenance = manifest.get("provenance") or {}
    version = (provenance.get("image") or {}).get("version")
    if not version:
        for package in provenance.get("packages") or []:
            if package.get("distribution") == "livingproof":
                version = package.get("version")
                break
    return version


def load_stored(
    stored: Stored,
    run: dict[str, Any],
    artifacts: list[dict[str, Any]],
    version: str,
    destination: Path,
) -> Path:
    import livingproof_results
    from livingproof_reporter.versioned_workflows import GitHub, _extract

    gh = GitHub(REPOSITORY, stored.client.token)
    (destination / "runs").mkdir(parents=True, exist_ok=True)

    def load(artifact: dict[str, Any]) -> None:
        folder = _extract(gh, artifact, destination / "runs")
        manifest = json.loads((folder / "run.json").read_text(encoding="utf-8"))
        ci_url = str((manifest.get("provenance") or {}).get("ci_run_url") or "")
        expected = f"https://github.com/{REPOSITORY}/actions/runs/{run['id']}"
        if (
            manifest.get("id") != folder.name
            or recorded_version(manifest) != version
            or not (ci_url == expected or ci_url.startswith(expected + "/"))
        ):
            raise PublishError(
                f"Stored result {folder.name} does not belong to workflow run "
                f"{run['id']} and version {version}."
            )
        livingproof_results.verify_run(folder)

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(load, artifacts))
    livingproof_results.rebuild_index(destination)
    return destination


def remove_tree(path: Path) -> None:
    if not path.exists():
        return
    for directory, _, _ in os.walk(path):
        os.chmod(directory, 0o755)
    shutil.rmtree(path)


def preview_sample(artifacts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Choose a small stored case and, when available, one case with larger evidence."""
    ordered = sorted(artifacts, key=lambda a: int(a.get("size_in_bytes") or 0))
    selected = ordered[:1]
    for artifact in ordered[1:]:
        size = int(artifact.get("size_in_bytes") or 0)
        if 1_000_000 <= size <= 3_000_000:
            selected.append(artifact)
            break
    return selected


def publish_stored(
    stored: Stored,
    version: str,
    state: dict[str, Any],
    output: Path,
    work: Path,
    previous_site: str | None = None,
    previous_dir: Path | None = None,
    sample: bool = False,
) -> dict[str, Any]:
    from livingproof_reporter.assemble import assemble
    from livingproof_reporter.report_storage import compress_viewer
    from livingproof_reporter.versioned import build_versioned

    last = state.get("last_passing") or {}
    preferred = last.get("run") if last.get("version") == version else None
    run, artifacts = stored.find(version, preferred)
    if sample:
        artifacts = preview_sample(artifacts)
    print(
        f"Publishing {version} from {len(artifacts)} stored results of workflow run {run['id']}.",
        flush=True,
    )
    with tempfile.TemporaryDirectory(prefix="stored-", dir=work) as temporary:
        temp = Path(temporary)
        results = load_stored(stored, run, artifacts, version, temp / "results")
        viewer = temp / "viewer"
        assemble(results, viewer)
        compress_viewer(viewer, threshold=1_000_000, compress_trial_data=True)
        return build_versioned(
            version="",
            output=output,
            keep=KEEP,
            previous_site=previous_site,
            previous_dir=previous_dir,
            prepared={
                version: (
                    viewer,
                    {
                        "workflow_run": int(run["id"]),
                        "workflow_url": run.get("html_url")
                        or f"https://github.com/{REPOSITORY}/actions/runs/{run['id']}",
                    },
                )
            },
            protect=list(state["versions"]),
            max_site_size_mb=MAX_SIZE_MB,
        )


def initial_workflow_state(stored: Stored) -> dict[str, Any]:
    """Preserve the initial publication of recent versions after restoring protected ones."""
    selected: dict[str, int] = {}
    pending: list[int] = []
    for run in stored.runs():
        if run.get("status") != "completed":
            pending.append(int(run["id"]))
            continue
        if run.get("conclusion") not in ("success", "failure"):
            continue
        if len(selected) >= min(2, KEEP):
            continue
        version = stored.version(run)
        if version is None or version in selected:
            continue
        artifacts = stored.artifacts(int(run["id"]))
        if not any(not a.get("expired") for a in artifacts):
            continue
        selected[version] = int(run["id"])
        pending.append(int(run["id"]))
    highest = max((int(r["id"]) for r in stored.runs()), default=0)
    state: dict[str, Any] = {
        "workflow": f"{REPOSITORY}:{WORKFLOW}",
        "through_run": highest,
    }
    if pending:
        state["pending_runs"] = sorted(set(pending))
    return state


def start_server(directory: Path, work: Path) -> str:
    script = (
        "import functools,http.server,sys,json;"
        "h=functools.partial(http.server.SimpleHTTPRequestHandler,directory=sys.argv[1]);"
        "s=http.server.ThreadingHTTPServer(('127.0.0.1',0),h);"
        "f=open(sys.argv[2],'w');json.dump({'port':s.server_address[1]},f);f.close();"
        "s.serve_forever()"
    )
    ready = work / "server.json"
    ready.unlink(missing_ok=True)
    with open(work / "server.log", "ab") as log:
        process = subprocess.Popen(
            [sys.executable, "-c", script, str(directory), str(ready)],
            stdout=log,
            stderr=log,
            stdin=subprocess.DEVNULL,
            start_new_session=True,
        )
    (work / "server.pid").write_text(str(process.pid), encoding="utf-8")
    for _ in range(100):
        if ready.is_file() and ready.stat().st_size:
            try:
                port = json.loads(ready.read_text(encoding="utf-8"))["port"]
                return f"http://127.0.0.1:{port}/"
            except (ValueError, KeyError):
                pass
        if process.poll() is not None:
            break
        time.sleep(0.05)
    stop_server(work)
    raise PublishError("Could not serve the restored reports to report-action.")


def stop_server(work: Path) -> None:
    pid = work / "server.pid"
    if pid.is_file():
        try:
            os.kill(int(pid.read_text(encoding="utf-8")), signal.SIGTERM)
        except ProcessLookupError:
            pass
        pid.unlink()


def prepare(client: Any, state: dict[str, Any], site: str, work: Path) -> str:
    work.mkdir(parents=True, exist_ok=True)
    previous = read_previous(site)
    existing = set((previous or {}).get("versions") or {})
    missing = [v for v in state["versions"] if v not in existing]
    if not missing:
        print("All protected versions are already published; carrying them forward.")
        return site

    stored = Stored(client)
    current: Path | None = None
    for index, version in enumerate(missing):
        output = work / f"restored-{index}" / "reports"
        publish_stored(
            stored,
            version,
            state,
            output,
            work,
            previous_site=site if index == 0 and previous is not None else None,
            previous_dir=current,
        )
        if current is not None:
            remove_tree(current.parent)
        current = output

    assert current is not None
    catalog_path = current / "index.json"
    catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
    if previous is None:
        catalog.update(initial_workflow_state(stored))
        catalog_path.write_text(
            json.dumps(catalog, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
    else:
        for key in ("workflow", "through_run", "pending_runs"):
            catalog.pop(key, None)
            if key in previous:
                catalog[key] = previous[key]
        catalog_path.write_text(
            json.dumps(catalog, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
    check(state, current)
    server_root = work / "previous-site"
    server_root.mkdir(parents=True, exist_ok=True)
    current.rename(server_root / "reports")
    return start_server(server_root, work)


def check(state: dict[str, Any], reports: Path) -> None:
    catalog_path = reports / "index.json"
    if not catalog_path.is_file():
        raise PublishError(f"Published report catalog is missing: {catalog_path}")
    catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
    versions = catalog.get("versions") or {}
    missing = []
    for version in state["versions"]:
        folder = reports / version
        if version not in versions or not all(
            (folder / name).is_file()
            for name in (
                "index.html",
                "index.json",
                "files.json",
                "evidence-manifest.json",
            )
        ):
            missing.append(version)
    if missing:
        raise PublishError(
            "Protected versions are still missing after publishing: "
            + ", ".join(missing)
            + ". Refusing to deploy."
        )
    print("Protected versions published: " + ", ".join(state["versions"]))


def preview(client: Any, state: dict[str, Any], work: Path) -> str:
    """Prepare a small preview from stored results so the preview does not duplicate the archive."""
    work.mkdir(parents=True, exist_ok=True)
    stored = Stored(client)
    versions = list(state["versions"])
    recent: list[str] = []
    for run in stored.completed():
        version = stored.version(run)
        if version and version not in recent:
            recent.append(version)
        if len(recent) >= KEEP:
            break
    for version in recent:
        if version not in versions:
            versions.append(version)

    current: Path | None = None
    for index, version in enumerate(versions):
        output = work / f"preview-{index}" / "reports"
        if index == len(versions) - 1:
            break
        publish_stored(
            stored, version, state, output, work, previous_dir=current, sample=True
        )
        if current is not None:
            remove_tree(current.parent)
        current = output

    final_version = versions[-1]
    last = state.get("last_passing") or {}
    preferred = last.get("run") if last.get("version") == final_version else None
    run, artifacts = stored.find(final_version, preferred)
    artifacts = preview_sample(artifacts)
    from livingproof_reporter.assemble import assemble

    results = load_stored(
        stored, run, artifacts, final_version, work / "preview-results"
    )
    viewer = work / "preview-viewer"
    assemble(results, viewer)
    github_output(
        {
            "preview-version": final_version,
            "preview-viewer": str(viewer),
        }
    )
    if current is None:
        return ""
    root = work / "preview-site"
    root.mkdir(parents=True, exist_ok=True)
    current.rename(root / "reports")
    return start_server(root, work)


INSTALL_RETRY_DELAYS = (15.0, 30.0, 45.0, 60.0, 60.0, 60.0)


def _normalize_package_name(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def parse_exact_pins(requirements: list[str]) -> dict[str, str]:
    """Return {normalized_package_name: version} for exact '==' pinned requirements."""
    pins: dict[str, str] = {}
    for requirement in requirements:
        spec = requirement.split(";", 1)[0].strip()
        match = re.fullmatch(
            r"([A-Za-z0-9][A-Za-z0-9._-]*)(?:\[[^\]]*\])?\s*==\s*([^=\s,;!~<>]+)",
            spec,
        )
        if match:
            pins[_normalize_package_name(match.group(1))] = match.group(2)
    return pins


def is_missing_pinned_version(requirements: list[str], output: str) -> bool:
    """Return True when uv failed because an exact-pinned version is not yet on the index."""
    pins = parse_exact_pins(requirements)
    if not pins:
        return False
    for pkg, version in re.findall(
        r"there is no version of ([A-Za-z0-9][A-Za-z0-9._-]*)(?:\[[^\]]*\])?==([^\s,;]+)",
        output,
        flags=re.IGNORECASE,
    ):
        pinned = pins.get(_normalize_package_name(pkg))
        if pinned is not None and pinned.lower() == version.rstrip(".)").lower():
            return True
    for pkg in re.findall(
        r"([A-Za-z0-9][A-Za-z0-9._-]*) was not found in the package registry",
        output,
        flags=re.IGNORECASE,
    ):
        if _normalize_package_name(pkg) in pins:
            return True
    return False


def install_packages(
    python: Path,
    requirements: list[str],
    *,
    attempts: int = 7,
    delays: tuple[float, ...] = INSTALL_RETRY_DELAYS,
    runner: Any = subprocess.run,
    sleeper: Any = time.sleep,
) -> None:
    """Install packages with uv while refreshing the index and retrying missing exact pins."""
    if attempts < 1:
        raise ValueError("attempts must be at least 1")
    if not requirements:
        raise ValueError("at least one requirement is needed")

    command = [
        "uv",
        "pip",
        "install",
        "--refresh",
        "--python",
        str(python),
        *requirements,
    ]
    for attempt in range(1, attempts + 1):
        proc = runner(command, capture_output=True, text=True, check=False)
        if proc.returncode == 0:
            if proc.stdout:
                sys.stdout.write(proc.stdout)
            if proc.stderr:
                sys.stderr.write(proc.stderr)
            return

        combined = "\n".join(part for part in (proc.stdout, proc.stderr) if part)
        if attempt < attempts and is_missing_pinned_version(requirements, combined):
            delay = delays[min(attempt - 1, len(delays) - 1)] if delays else 0.0
            print(
                f"Attempt {attempt}/{attempts} failed because a pinned package version "
                f"is not yet visible in the index; refreshing and retrying in {delay:g}s.",
                file=sys.stderr,
                flush=True,
            )
            if delay > 0:
                sleeper(delay)
            continue

        if proc.stdout:
            sys.stdout.write(proc.stdout)
        if proc.stderr:
            sys.stderr.write(proc.stderr)
        raise PublishError(f"Package installation failed (exit code {proc.returncode}).")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    install = sub.add_parser(
        "install",
        help="Install pinned packages with index refresh and bounded retries for newly published versions.",
    )
    install.add_argument("--python", type=Path, required=True)
    install.add_argument("--attempts", type=int, default=7)
    install.add_argument("requirements", nargs="+")

    protect = sub.add_parser(
        "protect", help="Compute the complete protected version list."
    )
    protect.add_argument(
        "--last-passing", type=Path, default=Path("qualification/last-passing.json")
    )
    protect.add_argument("--state", type=Path, required=True)

    prep = sub.add_parser(
        "prepare", help="Publish missing protected versions from stored results."
    )
    prep.add_argument("--state", type=Path, required=True)
    prep.add_argument("--previous-site", default=SITE)
    prep.add_argument("--work", type=Path, required=True)

    prev = sub.add_parser(
        "preview", help="Prepare a reduced preview from stored results."
    )
    prev.add_argument("--state", type=Path, required=True)
    prev.add_argument("--work", type=Path, required=True)

    verify = sub.add_parser("check", help="Fail if any protected version is missing.")
    verify.add_argument("--state", type=Path, required=True)
    verify.add_argument("--reports", type=Path, required=True)

    stop = sub.add_parser("stop", help="Stop the local server for restored reports.")
    stop.add_argument("--work", type=Path, required=True)

    args = parser.parse_args(argv)
    try:
        if args.command == "install":
            install_packages(args.python, args.requirements, attempts=args.attempts)
        elif args.command == "protect":
            state = compute_protected(Client(), args.last_passing)
            args.state.parent.mkdir(parents=True, exist_ok=True)
            args.state.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
            github_output({"versions": ",".join(state["versions"])})
            for version in state["versions"]:
                print(f"Protect {version}: " + ", ".join(state["sources"][version]))
        elif args.command in ("prepare", "preview"):
            state = json.loads(args.state.read_text(encoding="utf-8"))
            if args.command == "prepare":
                url = prepare(Client(), state, args.previous_site, args.work.resolve())
            else:
                url = preview(Client(), state, args.work.resolve())
            github_output({"previous-site": url})
        elif args.command == "check":
            check(json.loads(args.state.read_text(encoding="utf-8")), args.reports)
        elif args.command == "stop":
            stop_server(args.work.resolve())
    except Exception as exc:  # noqa: BLE001 - CLI must fail closed on any publishing error
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
