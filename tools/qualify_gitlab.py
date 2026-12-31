# SPDX-License-Identifier: Apache-2.0
"""Qualify a live GitLab CI verification run and Pages index without copying runs across hosts.

Reads index.json and the selected run.json directly from the GitLab Pages site declared
in a target JSON file (such as gitlab/template.json) and enforces the run contract:
verdict, commit, GitLab CI pipeline or job URL, digest-pinned image reference and matching
digest (plus version), package versions, evaluator verdicts, and optional full artifact
size and SHA-256 verification.

Commands:
  qualify   fetch and validate the live GitLab Pages run, optionally verifying all artifacts
"""

from __future__ import annotations

import argparse
import hashlib
import json
import posixpath
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

sys.path.insert(0, str(Path(__file__).resolve().parent))

import qualify  # noqa: E402

TARGET_FORMAT = "release-qualification-gitlab-target/1"
RECORD_FORMAT = "release-qualification-gitlab-record/1"
TARGET_KEYS = (
    "format",
    "id",
    "gitlab_host",
    "project",
    "ref",
    "pages_url",
    "expected_source_kind",
    "purpose",
)
VALID_PACKAGE_SOURCES = ("image", "installed")
NO_VERDICT_PARTICIPATIONS = ("advisory", "instructional")
TARGET_ID_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*\Z")
HOST_RE = re.compile(
    r"^[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?"
    r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?)*(?::[0-9]+)?\Z"
)
PROJECT_PATH_RE = re.compile(
    r"^(?:(?!\.{1,2}(?:/|$)|-(?:/|$))[A-Za-z0-9_.-]+)"
    r"(?:/(?:(?!\.{1,2}(?:/|$)|-(?:/|$))[A-Za-z0-9_.-]+))+\Z"
)
RUN_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}\Z")
MAX_JSON_BYTES = 10 * 1024 * 1024
MAX_ARTIFACT_BYTES = 128 * 1024 * 1024
MAX_TOTAL_ARTIFACT_BYTES = 256 * 1024 * 1024
FETCH_TIMEOUT_SECONDS = 30
USER_AGENT = "Living-Proof-Labs-Release-Qualification/1"


class GitLabQualifyError(ValueError):
    """A GitLab qualification target or live run failed validation."""


def _validate_https_origin(url: object, what: str) -> str:
    if not isinstance(url, str) or not url.strip():
        raise GitLabQualifyError(f"{what} must be a non-empty https:// URL.")
    value = url.strip().rstrip("/")
    parsed = urlsplit(value)
    if (
        parsed.scheme != "https"
        or not parsed.netloc
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
    ):
        raise GitLabQualifyError(
            f"{what} {url!r} must be an https:// URL without credentials, query, or fragment."
        )
    if parsed.hostname and parsed.hostname.lower() == "github.com":
        raise GitLabQualifyError(f"{what} {url!r} must point at a GitLab Pages host, not github.com.")
    return value


def validate_target(target: object) -> list[str]:
    """Validate a GitLab qualification target configuration document."""
    if not isinstance(target, dict) or target.get("format") != TARGET_FORMAT:
        return [f"GitLab qualification target must be an object with format {TARGET_FORMAT!r}."]
    errors: list[str] = []
    extra = sorted(set(target) - set(TARGET_KEYS))
    if extra:
        errors.append(f"GitLab qualification target has unknown field(s) {extra}; allowed: {list(TARGET_KEYS)}.")
    for key in TARGET_KEYS:
        value = target.get(key)
        if not isinstance(value, str) or not value.strip():
            errors.append(f"GitLab qualification target field {key!r} must be a non-empty string.")
        elif value != value.strip():
            errors.append(f"GitLab qualification target field {key!r} must not have leading or trailing whitespace.")
    if isinstance(target.get("id"), str) and not TARGET_ID_RE.match(target["id"]):
        errors.append(
            f"GitLab qualification target id {target['id']!r} must be lowercase words joined by '-'."
        )
    host = target.get("gitlab_host")
    if isinstance(host, str) and (not HOST_RE.match(host) or host.split(":", 1)[0].lower() == "github.com"):
        errors.append(f"GitLab qualification target gitlab_host {host!r} must be a non-GitHub hostname.")
    project = target.get("project")
    if isinstance(project, str) and not PROJECT_PATH_RE.match(project):
        errors.append(
            f"GitLab qualification target project {project!r} must be a GitLab project path "
            "(for example 'living-proof-labs/templates/verification-report-template')."
        )
    if isinstance(target.get("pages_url"), str):
        try:
            _validate_https_origin(target["pages_url"], "GitLab qualification target pages_url")
        except GitLabQualifyError as exc:
            errors.append(str(exc))
    return errors


def load_target(path: Path) -> dict[str, str]:
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise GitLabQualifyError(f"Missing GitLab qualification target file: {path}.") from exc
    except OSError as exc:
        raise GitLabQualifyError(f"Could not read GitLab qualification target {path}: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise GitLabQualifyError(f"GitLab qualification target {path} is not valid JSON: {exc}") from exc
    errors = validate_target(doc)
    if errors:
        raise GitLabQualifyError(" ".join(errors))
    return {key: doc[key].rstrip("/") if key == "pages_url" else doc[key] for key in TARGET_KEYS}


def _safe_relative_path(raw: object, what: str) -> str:
    if not isinstance(raw, str) or not raw or raw.startswith("/") or "\\" in raw:
        raise GitLabQualifyError(f"{what} {raw!r} must be a safe relative POSIX path.")
    if "?" in raw or "#" in raw or "\x00" in raw:
        raise GitLabQualifyError(f"{what} {raw!r} must not contain query, fragment, or null characters.")
    parts = raw.split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise GitLabQualifyError(f"{what} {raw!r} must not contain empty, '.', or '..' path segments.")
    normalized = posixpath.normpath(raw)
    if normalized != raw or normalized.startswith("..") or normalized.startswith("/"):
        raise GitLabQualifyError(f"{what} {raw!r} must be normalized without parent traversal.")
    return normalized


def _validate_run_id(raw: object, what: str) -> str:
    if not isinstance(raw, str) or not raw or ".." in raw or not RUN_ID_RE.match(raw):
        raise GitLabQualifyError(f"{what} {raw!r} must be a safe run ID (1-128 chars, no '..').")
    return raw


def _join_pages_url(base_url: str, rel_path: str) -> str:
    encoded = "/".join(quote(part, safe="") for part in rel_path.split("/"))
    return f"{base_url.rstrip('/')}/{encoded}"


class _SameOriginRedirectHandler(HTTPRedirectHandler):
    def __init__(self, expected_scheme: str, expected_netloc: str) -> None:
        super().__init__()
        self._scheme = expected_scheme.lower()
        self._netloc = expected_netloc.lower()

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[no-untyped-def]
        parsed = urlsplit(newurl)
        if parsed.scheme.lower() != self._scheme or parsed.netloc.lower() != self._netloc:
            raise GitLabQualifyError(
                f"Refusing cross-origin redirect from {req.full_url!r} to {newurl!r}."
            )
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch_bytes(url: str, *, max_bytes: int = MAX_JSON_BYTES, allowed_origin: str | None = None) -> bytes:
    """Fetch HTTPS bytes from one origin with bounded size and timeout."""
    parsed = urlsplit(url)
    if (
        parsed.scheme.lower() != "https"
        or not parsed.netloc
        or parsed.username is not None
        or parsed.password is not None
    ):
        raise GitLabQualifyError(f"Refusing non-HTTPS or credentialed URL {url!r}.")
    if allowed_origin is not None:
        origin = urlsplit(allowed_origin)
        if parsed.scheme.lower() != origin.scheme.lower() or parsed.netloc.lower() != origin.netloc.lower():
            raise GitLabQualifyError(
                f"URL {url!r} does not match expected origin {origin.scheme}://{origin.netloc}."
            )
    opener = build_opener(_SameOriginRedirectHandler(parsed.scheme, parsed.netloc))
    request = Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with opener.open(request, timeout=FETCH_TIMEOUT_SECONDS) as response:
            chunks: list[bytes] = []
            total = 0
            while True:
                chunk = response.read(65536)
                if not chunk:
                    break
                total += len(chunk)
                if total > max_bytes:
                    raise GitLabQualifyError(
                        f"Response from {url!r} exceeded maximum allowed size ({max_bytes} bytes)."
                    )
                chunks.append(chunk)
            return b"".join(chunks)
    except GitLabQualifyError:
        raise
    except HTTPError as exc:
        raise GitLabQualifyError(f"Could not read {url}: HTTP {exc.code}.") from exc
    except (URLError, TimeoutError, OSError) as exc:
        raise GitLabQualifyError(f"Could not read {url}: {exc}.") from exc


def _parse_json_bytes(data: bytes, what: str) -> object:
    try:
        return json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise GitLabQualifyError(f"{what} is not valid UTF-8 JSON: {exc}.") from exc


def _parse_iso_timestamp(raw: object, what: str) -> datetime:
    if not isinstance(raw, str) or not raw.strip():
        raise GitLabQualifyError(f"{what} must be a non-empty ISO-8601 timestamp.")
    try:
        dt = datetime.fromisoformat(raw.strip())
    except ValueError as exc:
        raise GitLabQualifyError(f"{what} {raw!r} is not a valid ISO-8601 timestamp.") from exc
    if dt.tzinfo is None:
        raise GitLabQualifyError(f"{what} {raw!r} must include a timezone offset or trailing 'Z'.")
    return dt.astimezone(timezone.utc)


def _require_str(doc: dict, field: str, what: str) -> str:
    value = doc.get(field)
    if not isinstance(value, str) or not value.strip():
        raise GitLabQualifyError(f"{what} field {field!r} must be a non-empty string.")
    return value.strip()


def validate_index(index: object, target: dict[str, str]) -> list[dict]:
    """Validate the GitLab Pages index.json and return its normalized run rows."""
    if not isinstance(index, dict):
        raise GitLabQualifyError("index.json must be a JSON object.")
    source = index.get("source")
    if not isinstance(source, dict):
        raise GitLabQualifyError("index.json must contain a 'source' object.")
    expected_source = {
        "kind": target["expected_source_kind"],
        "location": target["project"],
        "ref": target["ref"],
    }
    for key, expected in expected_source.items():
        actual = source.get(key)
        if actual != expected:
            raise GitLabQualifyError(
                f"index.json source.{key} is {actual!r}; expected {expected!r} for {target['id']}."
            )
    runs = index.get("runs")
    if not isinstance(runs, list) or not runs:
        raise GitLabQualifyError("index.json must list at least one run under 'runs'.")
    count = index.get("count")
    if type(count) is not int or count != len(runs):
        raise GitLabQualifyError(
            f"index.json count ({count!r}) does not match number of listed runs ({len(runs)})."
        )
    more_available = index.get("more_available", False)
    if type(more_available) is not bool:
        raise GitLabQualifyError(
            f"index.json more_available ({more_available!r}) must be a boolean."
        )
    limit = index.get("limit")
    if limit is not None and (type(limit) is not int or limit < 1):
        raise GitLabQualifyError(f"index.json limit ({limit!r}) must be a positive integer when set.")
    if more_available:
        if limit is None:
            raise GitLabQualifyError("index.json must set a positive integer 'limit' when more_available is true.")
        if count < limit:
            raise GitLabQualifyError(
                f"index.json reports more_available=true with count ({count}) < limit ({limit})."
            )
    seen_ids: set[str] = set()
    rows: list[dict] = []
    for idx, row in enumerate(runs):
        where = f"index.json runs[{idx}]"
        if not isinstance(row, dict):
            raise GitLabQualifyError(f"{where} must be a JSON object.")
        run_id = _validate_run_id(_require_str(row, "id", where), f"{where} id")
        if run_id in seen_ids:
            raise GitLabQualifyError(f"index.json repeats run id {run_id!r}.")
        seen_ids.add(run_id)
        manifest = _safe_relative_path(row.get("manifest"), f"{where} manifest")
        expected_manifest = f"runs/{run_id}/run.json"
        if manifest != expected_manifest:
            raise GitLabQualifyError(
                f"{where} manifest is {manifest!r}; expected {expected_manifest!r}."
            )
        started_at = _require_str(row, "started_at", where)
        started_dt = _parse_iso_timestamp(started_at, f"{where} started_at")
        rows.append(
            {
                "id": run_id,
                "verdict": row.get("verdict"),
                "manifest": manifest,
                "started_at": started_at,
                "started_dt": started_dt,
            }
        )
    return rows


def select_run(rows: list[dict], run_id: str | None = None) -> dict:
    """Select an explicitly requested run or the most recent run in index.json."""
    if run_id is not None and run_id.strip():
        wanted = _validate_run_id(run_id.strip(), "Requested run id")
        for row in rows:
            if row["id"] == wanted:
                return row
        raise GitLabQualifyError(
            f"Requested run id {wanted!r} was not found in index.json; "
            f"available: {sorted(row['id'] for row in rows)}."
        )
    return max(rows, key=lambda row: (row["started_dt"], row["id"]))


def validate_gitlab_run(run: object, selected: dict, target: dict[str, str]) -> dict:
    """Validate a GitLab template run.json against the qualification contract."""
    if not isinstance(run, dict):
        raise GitLabQualifyError("run.json must be a JSON object.")
    run_id = _require_str(run, "id", "run.json")
    if run_id != selected["id"]:
        raise GitLabQualifyError(
            f"run.json id is {run_id!r}, expected {selected['id']!r} from index.json."
        )
    verdict = run.get("verdict")
    if verdict != "PASS":
        raise GitLabQualifyError(
            f"GitLab run {run_id} recorded verdict {verdict!r}; only a PASS run passes qualification."
        )
    if selected.get("verdict") is not None and selected["verdict"] != verdict:
        raise GitLabQualifyError(
            f"index.json verdict for {run_id} is {selected['verdict']!r}, but run.json reports {verdict!r}."
        )
    started_at = _require_str(run, "started_at", "run.json")
    started_dt = _parse_iso_timestamp(started_at, "run.json started_at")
    if started_dt != selected["started_dt"]:
        raise GitLabQualifyError(
            f"index.json started_at ({selected['started_at']!r}) disagrees with run.json ({started_at!r})."
        )

    prov = run.get("provenance")
    if not isinstance(prov, dict):
        raise GitLabQualifyError("run.json must contain a 'provenance' object.")
    verifier_version = _require_str(prov, "verifier_version", "run.json provenance")
    if not qualify.VERSION_RE.match(verifier_version):
        raise GitLabQualifyError(
            f"run.json provenance.verifier_version {verifier_version!r} is not a valid version."
        )
    commit = _require_str(prov, "commit", "run.json provenance")
    if not qualify.COMMIT_RE.match(commit):
        raise GitLabQualifyError(
            f"run.json provenance.commit {commit!r} must be a 40-character lowercase hex commit."
        )
    ci_run_url = _require_str(prov, "ci_run_url", "run.json provenance")
    ci_match = qualify.GITLAB_RUN_URL_RE.match(ci_run_url)
    if ci_match is None or ci_match.group("host").split(":", 1)[0].lower() == "github.com":
        raise GitLabQualifyError(
            f"run.json provenance.ci_run_url {ci_run_url!r} must be a GitLab CI pipeline or job URL "
            "(https://<host>/<project>/-/pipelines/ID or /-/jobs/ID)."
        )
    ci_provider = "gitlab"
    ci_host = ci_match.group("host")
    ci_project = ci_match.group("project")
    ci_kind = ci_match.group("kind")
    ci_run_id = ci_match.group("id")
    if ci_host.lower() != target["gitlab_host"].lower():
        raise GitLabQualifyError(
            f"run.json provenance.ci_run_url host is {ci_host!r}; expected {target['gitlab_host']!r}."
        )
    if ci_project != target["project"]:
        raise GitLabQualifyError(
            f"run.json provenance.ci_run_url project is {ci_project!r}; expected {target['project']!r}."
        )

    image = prov.get("image")
    if not isinstance(image, dict):
        raise GitLabQualifyError(
            "run.json provenance.image must be an object containing 'version', a digest-pinned 'ref', and matching 'digest'."
        )
    image_version = _require_str(image, "version", "run.json provenance.image")
    if not qualify.VERSION_RE.match(image_version):
        raise GitLabQualifyError(
            f"run.json provenance.image.version {image_version!r} is not a valid version."
        )
    image_ref = image.get("ref")
    image_digest = image.get("digest")
    if not isinstance(image_ref, str) or not image_ref.strip():
        raise GitLabQualifyError(
            "run.json provenance.image.ref is missing; the GitLab verify step must pass "
            "LIVINGPROOF_IMAGE_REF with a digest-pinned image reference (name:tag@sha256:...)."
        )
    ref_match = qualify.IMAGE_REF_RE.match(image_ref.strip())
    if not ref_match:
        raise GitLabQualifyError(
            f"run.json provenance.image.ref {image_ref!r} must be pinned by digest (IMAGE@sha256:<64 hex>)."
        )
    if image_digest != ref_match.group(1):
        raise GitLabQualifyError(
            f"run.json provenance.image.digest ({image_digest!r}) does not match ref digest ({ref_match.group(1)!r})."
        )
    image_summary: dict[str, str] = {
        "version": image_version,
        "ref": image_ref.strip(),
        "digest": image_digest,
    }

    packages_raw = prov.get("packages")
    if not isinstance(packages_raw, list) or not packages_raw:
        raise GitLabQualifyError("run.json provenance.packages must be a non-empty list.")
    packages: list[dict[str, str]] = []
    seen_packages: set[str] = set()
    for idx, pkg in enumerate(packages_raw):
        where = f"run.json provenance.packages[{idx}]"
        if not isinstance(pkg, dict):
            raise GitLabQualifyError(f"{where} must be an object.")
        dist = _require_str(pkg, "distribution", where)
        if not qualify.NAME_RE.match(dist):
            raise GitLabQualifyError(f"{where} distribution {dist!r} is not a valid package name.")
        canon = qualify.canonical_name(dist)
        if canon in seen_packages:
            raise GitLabQualifyError(f"run.json provenance.packages repeats distribution {dist!r}.")
        seen_packages.add(canon)
        version = _require_str(pkg, "version", where)
        if not qualify.VERSION_RE.match(version):
            raise GitLabQualifyError(f"{where} version {version!r} is not a valid version.")
        source = _require_str(pkg, "source", where)
        if source not in VALID_PACKAGE_SOURCES:
            raise GitLabQualifyError(
                f"{where} source {source!r} must be one of {list(VALID_PACKAGE_SOURCES)}."
            )
        if canon == qualify.VERIFIER_PACKAGE and version != verifier_version:
            raise GitLabQualifyError(
                f"run.json provenance.packages lists {dist}=={version}, "
                f"which conflicts with provenance.verifier_version {verifier_version!r}."
            )
        packages.append({"distribution": dist, "version": version, "source": source})

    evaluators_raw = run.get("evaluators")
    if not isinstance(evaluators_raw, list) or not evaluators_raw:
        raise GitLabQualifyError("run.json evaluators must be a non-empty list.")
    evaluators: list[dict[str, str | None]] = []
    seen_evals: set[str] = set()
    graded_count = 0
    for idx, ev in enumerate(evaluators_raw):
        where = f"run.json evaluators[{idx}]"
        if not isinstance(ev, dict):
            raise GitLabQualifyError(f"{where} must be an object.")
        ev_id = _require_str(ev, "id", where)
        if ev_id in seen_evals:
            raise GitLabQualifyError(f"run.json repeats evaluator id {ev_id!r}.")
        seen_evals.add(ev_id)
        ev_version = _require_str(ev, "version", where)
        if not qualify.VERSION_RE.match(ev_version):
            raise GitLabQualifyError(f"{where} version {ev_version!r} is not a valid version.")
        participation = ev.get("participation")
        ev_verdict = ev.get("verdict")
        if participation in NO_VERDICT_PARTICIPATIONS:
            if ev_verdict is not None:
                raise GitLabQualifyError(
                    f"{participation.capitalize()} evaluator {ev_id!r} recorded verdict {ev_verdict!r}; expected null."
                )
            evaluators.append(
                {
                    "id": ev_id,
                    "version": ev_version,
                    "participation": participation,
                    "verdict": None,
                }
            )
        else:
            if ev_verdict != "PASS":
                raise GitLabQualifyError(
                    f"Evaluator {ev_id!r} recorded verdict {ev_verdict!r}; expected 'PASS'."
                )
            graded_count += 1
            evaluators.append({"id": ev_id, "version": ev_version, "verdict": ev_verdict})
    if graded_count == 0:
        raise GitLabQualifyError("run.json must include at least one non-advisory PASS evaluator.")

    completed_at = prov.get("completed_at")
    if completed_at is not None:
        _parse_iso_timestamp(completed_at, "run.json provenance.completed_at")

    return {
        "id": run_id,
        "verdict": verdict,
        "started_at": started_at,
        "completed_at": completed_at,
        "commit": commit,
        "ci_provider": ci_provider,
        "ci_run_kind": ci_kind,
        "ci_run_id": ci_run_id,
        "ci_run_url": ci_run_url,
        "image": image_summary,
        "verifier_version": verifier_version,
        "packages": packages,
        "evaluators": evaluators,
    }


def verify_run_artifacts(
    run: dict,
    pages_url: str,
    run_id: str,
    fetcher: Callable[..., bytes],
) -> dict[str, int]:
    """Verify every artifact declared in run.json matches its live size and SHA-256."""
    artifacts = run.get("artifacts")
    if not isinstance(artifacts, list) or not artifacts:
        raise GitLabQualifyError("run.json must declare a non-empty 'artifacts' list.")
    seen_paths: set[str] = set()
    total_bytes = 0
    for idx, entry in enumerate(artifacts):
        where = f"run.json artifacts[{idx}]"
        if not isinstance(entry, dict):
            raise GitLabQualifyError(f"{where} must be an object.")
        rel = _safe_relative_path(entry.get("path"), f"{where} path")
        if rel == "run.json":
            raise GitLabQualifyError(f"{where} path must not be 'run.json'.")
        if rel in seen_paths:
            raise GitLabQualifyError(f"run.json repeats artifact path {rel!r}.")
        seen_paths.add(rel)
        expected_sha = entry.get("sha256")
        if not isinstance(expected_sha, str) or not qualify.SHA256_RE.match(expected_sha):
            raise GitLabQualifyError(
                f"{where} sha256 {expected_sha!r} must be a 64-character lowercase hex digest."
            )
        expected_size = entry.get("size_bytes")
        if type(expected_size) is not int or expected_size < 0:
            raise GitLabQualifyError(f"{where} size_bytes must be a non-negative integer.")
        if expected_size > MAX_ARTIFACT_BYTES:
            raise GitLabQualifyError(
                f"Artifact {rel!r} declares {expected_size} bytes, exceeding per-artifact cap ({MAX_ARTIFACT_BYTES} bytes)."
            )
        if total_bytes + expected_size > MAX_TOTAL_ARTIFACT_BYTES:
            raise GitLabQualifyError(
                f"Declared artifacts exceed aggregate download cap ({MAX_TOTAL_ARTIFACT_BYTES} bytes)."
            )
        url = _join_pages_url(pages_url, f"runs/{run_id}/{rel}")
        try:
            data = fetcher(url, max_bytes=expected_size, allowed_origin=pages_url)
        except GitLabQualifyError as exc:
            raise GitLabQualifyError(
                f"Failed to verify artifact {rel!r}: {exc} "
                "(if evidence compression is enabled on this site, evidence-manifest.json decoding is required)."
            ) from exc
        if len(data) != expected_size:
            raise GitLabQualifyError(
                f"Artifact {rel!r} size mismatch: expected {expected_size} bytes, got {len(data)}."
            )
        actual_sha = hashlib.sha256(data).hexdigest()
        if actual_sha != expected_sha:
            raise GitLabQualifyError(
                f"Artifact {rel!r} SHA-256 mismatch: expected {expected_sha}, got {actual_sha}."
            )
        total_bytes += len(data)
    return {"count": len(artifacts), "total_bytes": total_bytes}


def qualify_gitlab(
    target: dict[str, str],
    *,
    run_id: str | None = None,
    verify_artifacts: bool = False,
    fetcher: Callable[..., bytes] | None = None,
) -> dict:
    """Fetch, verify, and build the qualification record for a live GitLab template site."""
    fetch = fetch_bytes if fetcher is None else fetcher
    target_errors = validate_target(target)
    if target_errors:
        raise GitLabQualifyError(" ".join(target_errors))
    pages_url = target["pages_url"].rstrip("/")
    index_url = _join_pages_url(pages_url, "index.json")
    index = _parse_json_bytes(
        fetch(index_url, max_bytes=MAX_JSON_BYTES, allowed_origin=pages_url),
        "index.json",
    )
    rows = validate_index(index, target)
    selected = select_run(rows, run_id=run_id)
    run_manifest_url = _join_pages_url(pages_url, selected["manifest"])
    run_doc = _parse_json_bytes(
        fetch(run_manifest_url, max_bytes=MAX_JSON_BYTES, allowed_origin=pages_url),
        "run.json",
    )
    checked = validate_gitlab_run(run_doc, selected, target)
    assert isinstance(run_doc, dict)
    artifacts_verified = (
        verify_run_artifacts(run_doc, pages_url, checked["id"], fetch) if verify_artifacts else None
    )
    assert isinstance(index, dict)
    more_available = index.get("more_available", False)
    record = {
        "format": RECORD_FORMAT,
        "target_id": target["id"],
        "gitlab_host": target["gitlab_host"],
        "project": target["project"],
        "ref": target["ref"],
        "pages_url": pages_url,
        "report_url": f"{pages_url}/#run={checked['id']}",
        "index_url": index_url,
        "run_manifest_url": run_manifest_url,
        "run": {
            "id": checked["id"],
            "verdict": checked["verdict"],
            "started_at": checked["started_at"],
            "completed_at": checked["completed_at"],
            "commit": checked["commit"],
            "ci_provider": checked["ci_provider"],
            "ci_run_kind": checked["ci_run_kind"],
            "ci_run_id": checked["ci_run_id"],
            "ci_run_url": checked["ci_run_url"],
        },
        "image": checked["image"],
        "verifier_version": checked["verifier_version"],
        "packages": checked["packages"],
        "evaluators": checked["evaluators"],
        "history": {
            "count": len(rows),
            "run_ids": [row["id"] for row in rows],
            "more_available": more_available,
        },
        "artifacts_verified": artifacts_verified,
    }
    record_errors = validate_record(record)
    if record_errors:
        raise GitLabQualifyError(" ".join(record_errors))
    return record


def validate_record(record: object) -> list[str]:
    """Validate a generated GitLab qualification record."""
    if not isinstance(record, dict) or record.get("format") != RECORD_FORMAT:
        return [f"GitLab qualification record must be an object with format {RECORD_FORMAT!r}."]
    errors: list[str] = []
    pages_url = record.get("pages_url")
    if isinstance(pages_url, str):
        try:
            pages_url = _validate_https_origin(pages_url, "GitLab qualification record pages_url")
        except GitLabQualifyError as exc:
            errors.append(str(exc))
            pages_url = None
    else:
        errors.append("GitLab qualification record pages_url must be a non-empty https:// URL.")
        pages_url = None
    run = record.get("run")
    if not isinstance(run, dict):
        errors.append("GitLab qualification record must contain a 'run' object.")
    else:
        if run.get("verdict") != "PASS":
            errors.append(f"GitLab qualification record verdict must be PASS, got {run.get('verdict')!r}.")
        ci_url = run.get("ci_run_url")
        parsed_ci = qualify.parse_ci_run_url(ci_url) if isinstance(ci_url, str) else None
        if (
            not parsed_ci
            or parsed_ci[0] != "gitlab"
            or not isinstance(run.get("ci_run_id"), str)
            or run["ci_run_id"] != parsed_ci[2]
        ):
            errors.append("GitLab qualification record run.ci_run_url must be a matching GitLab CI URL.")
        if not isinstance(run.get("commit"), str) or not qualify.COMMIT_RE.match(run["commit"]):
            errors.append("GitLab qualification record run.commit must be a 40-char lowercase hex commit.")
        run_id = run.get("id")
        if pages_url is not None and isinstance(run_id, str) and run_id:
            expected_report = f"{pages_url}/#run={run_id}"
            if record.get("report_url") != expected_report:
                errors.append(
                    f"GitLab qualification record report_url must equal {expected_report!r}."
                )
    image = record.get("image")
    ref_match = (
        qualify.IMAGE_REF_RE.match(image.get("ref", ""))
        if isinstance(image, dict) and isinstance(image.get("ref"), str)
        else None
    )
    if (
        not ref_match
        or image.get("digest") != ref_match.group(1)
        or not isinstance(image.get("version"), str)
        or not qualify.VERSION_RE.match(image["version"])
    ):
        errors.append(
            "GitLab qualification record image must include a valid version, digest-pinned ref, and matching digest."
        )
    history = record.get("history")
    if (
        not isinstance(history, dict)
        or type(history.get("count")) is not int
        or history["count"] < 1
        or not isinstance(history.get("run_ids"), list)
        or len(history["run_ids"]) != history["count"]
        or type(history.get("more_available")) is not bool
    ):
        errors.append(
            "GitLab qualification record history must record a positive count matching run_ids and a boolean more_available."
        )
    return errors


def render_summary_markdown(record: dict) -> str:
    """Render a concise Markdown summary for GitHub step summaries or PR notes."""
    run = record["run"]
    image = record["image"]
    history = record["history"]
    lines = [
        "### GitLab path qualification",
        "",
        f"- Target: `{record['target_id']}` (`{record['project']}` @ `{record['ref']}`)",
        f"- Verdict: `{run['verdict']}`",
        f"- Run ID: `{run['id']}`",
        f"- Report: {record['report_url']}",
        f"- GitLab CI {run['ci_run_kind'].rstrip('s')}: {run['ci_run_url']}",
        f"- Commit: `{run['commit']}`",
        f"- Image: `{image['ref']}` (version `{image['version']}`)",
        f"- Verifier: `{record['verifier_version']}`",
        f"- Packages recorded: {len(record['packages'])}",
        f"- History entries in index.json: {history['count']}",
    ]
    artifacts = record.get("artifacts_verified")
    if artifacts is not None:
        lines.append(
            f"- Artifacts verified (size + SHA-256): {artifacts['count']} ({artifacts['total_bytes']} bytes)"
        )
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Qualify a live GitLab CI verification run and its Pages index.",
        epilog="Example: python3 tools/qualify_gitlab.py qualify --config gitlab/template.json --verify-artifacts --out artifacts/gitlab-record.json",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    p_qual = sub.add_parser("qualify", help="Fetch and validate the live GitLab Pages run.")
    p_qual.add_argument("--config", type=Path, required=True, help="Path to the GitLab target JSON.")
    p_qual.add_argument("--run-id", default="", help="Optional specific run ID (defaults to latest).")
    p_qual.add_argument(
        "--verify-artifacts",
        action="store_true",
        help="Download every artifact declared in run.json and verify size_bytes and SHA-256.",
    )
    p_qual.add_argument("--out", type=Path, required=True, help="Path to write the qualification record JSON.")
    p_qual.add_argument(
        "--summary-md",
        type=Path,
        default=None,
        help="Optional path to append a Markdown summary (for example GITHUB_STEP_SUMMARY).",
    )
    args = parser.parse_args(argv)
    try:
        target = load_target(args.config)
        record = qualify_gitlab(
            target,
            run_id=args.run_id or None,
            verify_artifacts=args.verify_artifacts,
        )
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
        summary = render_summary_markdown(record)
        if args.summary_md is not None:
            args.summary_md.parent.mkdir(parents=True, exist_ok=True)
            with args.summary_md.open("a", encoding="utf-8") as handle:
                handle.write(summary)
        sys.stdout.write(summary)
    except GitLabQualifyError as exc:
        print(f"qualify_gitlab {args.command}: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
