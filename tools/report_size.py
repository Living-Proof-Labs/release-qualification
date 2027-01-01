# SPDX-License-Identifier: Apache-2.0
"""Measure published qualification report site sizes and estimate slimming savings.

Reads an assembled GitHub Pages site tree (for example ``artifacts/manual/html``)
without modifying any files. Reports total bytes against the site size limit,
section breakdowns (rolling ``docs/reports/``, each ``reports/<version>/``, and
other manual assets), file categories, JSON size buckets, per-verdict and
per-simulator run totals, optional lossless gzip estimates, and an upper-bound
estimate for slimming videos on passing runs not listed in ``last-passing.json``.
"""

from __future__ import annotations

import argparse
import gzip
import json
import math
import os
import posixpath
import re
import stat
import sys
import urllib.parse
from collections import defaultdict
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

BYTES_PER_MB = 1_000_000
DEFAULT_MAX_SITE_SIZE_MB = 950.0
DEFAULT_GZIP_MIN_BYTES = 16_384
DEFAULT_MAX_GZIP_BYTES = 128_000_000
COMPRESS_THRESHOLD_BYTES = 1_000_000
MAX_JSON_READ_BYTES = 10_000_000
MAX_GZIP_FILE_BYTES = 32_000_000

VIDEO_SUFFIXES = frozenset({".webm", ".mp4", ".mov", ".mkv", ".avi"})
IMAGE_SUFFIXES = frozenset({".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg"})
TEXT_SUFFIXES = frozenset(
    {
        ".html",
        ".js",
        ".mjs",
        ".css",
        ".xml",
        ".sdf",
        ".urdf",
        ".csv",
        ".jsonl",
        ".txt",
        ".log",
        ".feature",
        ".yaml",
        ".yml",
    }
)
COMPRESSIBLE_TEXT_SUFFIXES = frozenset(
    {".svg", ".xml", ".sdf", ".urdf", ".csv", ".jsonl", ".txt", ".log", ".feature"}
)
PUBLIC_ROLES = frozenset(
    {"evaluator-result", "result", "trial", "trial-summary", "summary"}
)
VERSION_DIR_RE = re.compile(
    r"^v?([0-9]+(?:\.[0-9]+)*)(?:-([0-9A-Za-z.-]+))?(?:\+[0-9A-Za-z.-]+)?$"
)
CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f-\x9f]+")
BUCKET_LABELS = {
    "over_1mb": "> 1,000,000 B",
    "64kb_to_1mb": "65,536–1,000,000 B",
    "16kb_to_64kb": "16,384–65,535 B",
    "under_16kb": "< 16,384 B",
}


class ReportSizeError(RuntimeError):
    """Invalid arguments or unreadable site tree."""


class _HtmlLinks(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.links: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        for name, value in attrs:
            if name in ("href", "src") and value:
                self.links.append(value)


def _version_sort_key(name: str) -> tuple[int, tuple[int, ...], int, tuple[tuple[int, int, str], ...], str]:
    """Order version dirs before non-version dirs, finals before prereleases (for reverse=True)."""
    match = VERSION_DIR_RE.fullmatch(name)
    if not match:
        return (0, (), 0, (), name)
    parts = tuple(int(part) for part in match.group(1).split("."))
    pre = match.group(2)
    pre_key = tuple(
        (0, int(part), "") if part.isdigit() else (1, 0, part)
        for part in (pre.split(".") if pre else ())
    )
    return (1, parts, 0 if pre else 1, pre_key, name)


def _format_mb(size_bytes: int) -> str:
    return f"{size_bytes / BYTES_PER_MB:.2f} MB"


def _escape_md_code(value: str) -> str:
    """Render arbitrary text safely inside a Markdown table cell code span."""
    cleaned = " ".join(CONTROL_CHARS_RE.sub(" ", str(value)).split())
    escaped = cleaned.replace("|", "&#124;")
    runs = [len(m.group(0)) for m in re.finditer(r"`+", escaped)]
    fence = "`" * (max(runs, default=0) + 1)
    if escaped.startswith("`") or escaped.endswith("`"):
        return f"{fence} {escaped} {fence}"
    return f"{fence}{escaped}{fence}"


def _classify_category(path: Path) -> str:
    name = path.name.lower()
    if name.endswith(".report-gz"):
        return "compressed_json"
    suffix = path.suffix.lower()
    if suffix in VIDEO_SUFFIXES:
        return "video"
    if suffix == ".json":
        return "json"
    if suffix == ".mcap":
        return "mcap"
    if suffix in IMAGE_SUFFIXES:
        return "image"
    if suffix in TEXT_SUFFIXES:
        return "text"
    return "other"


def _json_bucket(size_bytes: int) -> str:
    if size_bytes > COMPRESS_THRESHOLD_BYTES:
        return "over_1mb"
    if size_bytes >= 65_536:
        return "64kb_to_1mb"
    if size_bytes >= DEFAULT_GZIP_MIN_BYTES:
        return "16kb_to_64kb"
    return "under_16kb"


def _is_summary_or_result(rel_in_viewer: Path) -> bool:
    name = rel_in_viewer.name.lower()
    parts = rel_in_viewer.parts[2:]
    if name in ("run.json", "result.json", "trial.json", "summary.json") or "summary" in name:
        return True
    if name.endswith(("-result.json", "_result.json", ".result.json")):
        return True
    return len(parts) >= 2 and parts[0] == "evidence-manifest" and parts[1] == "trials"


def _is_trial_data(rel_in_viewer: Path, roles_by_rel: dict[str, str]) -> bool:
    name = rel_in_viewer.name.lower()
    parts = rel_in_viewer.parts[2:]
    role = roles_by_rel.get(rel_in_viewer.as_posix(), "")
    if (
        name in ("run.json", "result.json", "summary.json")
        or "summary" in name
        or name.endswith(("-result.json", "_result.json", ".result.json"))
        or role in (PUBLIC_ROLES - {"trial"})
    ):
        return False
    return (
        role == "trial"
        or name == "trial.json"
        or (len(parts) >= 2 and parts[0] == "evidence-manifest" and parts[1] == "trials")
    )


def _iter_strings(value: Any):
    stack = [value]
    while stack:
        current = stack.pop()
        if isinstance(current, str):
            yield current
        elif isinstance(current, list):
            stack.extend(current)
        elif isinstance(current, dict):
            stack.extend(current.values())


def _safe_read_bounded(path: Path, max_bytes: int) -> bytes | None:
    try:
        st = path.lstat()
        if not stat.S_ISREG(st.st_mode) or st.st_size > max_bytes:
            return None
        with path.open("rb") as handle:
            data = handle.read(max_bytes + 1)
    except OSError:
        return None
    if len(data) > max_bytes:
        return None
    return data


def _safe_load_json(path: Path) -> tuple[Any | None, str | None]:
    raw = _safe_read_bounded(path, MAX_JSON_READ_BYTES)
    if raw is None:
        return None, "missing, non-regular, unreadable, or exceeds size cap"
    try:
        return json.loads(raw.decode("utf-8")), None
    except (UnicodeDecodeError, ValueError, RecursionError) as exc:
        return None, f"invalid JSON ({exc})"


def _collect_direct_links(viewer: Path) -> set[str]:
    """Collect run file paths directly referenced by index.json or any *.html outside runs/."""
    direct: set[str] = set()
    index, _ = _safe_load_json(viewer / "index.json")
    if index is not None:
        for value in _iter_strings(index):
            normalized = posixpath.normpath(urllib.parse.unquote(value.split("#", 1)[0]))
            if normalized.startswith("runs/"):
                direct.add(normalized)
                direct.add(value)

    if not viewer.is_dir() or viewer.is_symlink():
        return direct
    for current, dirs, files in os.walk(viewer, followlinks=False):
        base = Path(current)
        rel_dir = base.relative_to(viewer)
        kept_dirs: list[str] = []
        for name in sorted(dirs):
            if rel_dir.parts == () and name == "runs":
                continue
            candidate = base / name
            if not candidate.is_symlink():
                kept_dirs.append(name)
        dirs[:] = kept_dirs
        for name in sorted(files):
            if not name.lower().endswith(".html"):
                continue
            page = base / name
            raw = _safe_read_bounded(page, MAX_JSON_READ_BYTES)
            if raw is None:
                continue
            try:
                text = raw.decode("utf-8")
            except UnicodeDecodeError:
                continue
            relative = page.relative_to(viewer)
            parser = _HtmlLinks()
            try:
                parser.feed(text)
            except Exception:  # noqa: BLE001 - best-effort HTML parsing
                continue
            for link in parser.links:
                parsed = urllib.parse.urlsplit(link)
                if parsed.scheme or parsed.netloc or not parsed.path:
                    continue
                decoded = urllib.parse.unquote(parsed.path)
                if decoded.startswith("/"):
                    marker = decoded.find("/runs/")
                    if marker >= 0:
                        direct.add(posixpath.normpath(decoded[marker + 1 :]))
                    continue
                normalized = posixpath.normpath(
                    posixpath.join(relative.parent.as_posix(), decoded)
                )
                direct.add(normalized)
    return direct


@dataclass
class RunInfo:
    viewer: str
    run_id: str
    verdict: str = "unknown"
    automated_verdict: str | None = None
    simulator: str = "unknown"
    cited: bool = False
    size_bytes: int = 0
    video_bytes: int = 0
    json_bytes: int = 0
    compressed_json_bytes: int = 0
    file_count: int = 0

    def retains_video(self) -> bool:
        if self.cited or self.verdict != "PASS":
            return True
        if self.automated_verdict is not None and self.automated_verdict != "PASS":
            return True
        return False


@dataclass
class GzipEstimate:
    eligible_bytes: int = 0
    eligible_files: int = 0
    measured_bytes: int = 0
    measured_files: int = 0
    compressed_bytes: int = 0
    saved_bytes: int = 0
    truncated: bool = False
    truncation_reasons: set[str] = field(default_factory=set)


@dataclass
class ViewerStats:
    name: str
    path: str
    kind: str  # "rolling" or "version"
    protected: bool = False
    size_bytes: int = 0
    file_count: int = 0
    categories: dict[str, int] = field(default_factory=lambda: defaultdict(int))
    json_buckets: dict[str, int] = field(default_factory=lambda: defaultdict(int))
    runs: dict[str, RunInfo] = field(default_factory=dict)
    gzip_json_non_trial: GzipEstimate = field(default_factory=GzipEstimate)
    gzip_json_trial: GzipEstimate = field(default_factory=GzipEstimate)
    gzip_text: GzipEstimate = field(default_factory=GzipEstimate)
    passing_uncited_video_bytes: int = 0
    passing_uncited_video_runs: int = 0
    retained_video_bytes: int = 0
    retained_video_runs: int = 0


def _load_cited_runs(
    last_passing_path: Path | None, warnings: list[str]
) -> tuple[set[str], list[str]]:
    cited: set[str] = set()
    sources: list[str] = []
    if last_passing_path is None:
        return cited, sources
    data, err = _safe_load_json(last_passing_path)
    if err is not None:
        warnings.append(f"Could not read --last-passing {last_passing_path}: {err}.")
        return cited, sources
    if not isinstance(data, dict):
        warnings.append(f"--last-passing {last_passing_path} must be a JSON object.")
        return cited, sources
    combos = data.get("combinations")
    if combos is None:
        return cited, sources
    if not isinstance(combos, list):
        warnings.append(f"--last-passing {last_passing_path} field 'combinations' is not a list.")
        return cited, sources
    for combo in combos:
        if isinstance(combo, dict) and isinstance(combo.get("run_id"), str):
            cited.add(combo["run_id"])
    if cited:
        sources.append(str(last_passing_path))
    return cited, sources


def _load_protected_versions(state_path: Path | None, warnings: list[str]) -> set[str]:
    if state_path is None:
        return set()
    data, err = _safe_load_json(state_path)
    if err is not None:
        warnings.append(f"Could not read --state {state_path}: {err}.")
        return set()
    if not isinstance(data, dict):
        warnings.append(f"--state {state_path} must be a JSON object.")
        return set()
    versions = data.get("versions")
    if versions is None:
        return set()
    if not isinstance(versions, list):
        warnings.append(f"--state {state_path} field 'versions' is not a list.")
        return set()
    return {str(v) for v in versions if isinstance(v, str)}


def _read_run_metadata(
    run_dir: Path,
) -> tuple[str, str | None, str, dict[str, str], set[str]]:
    """Return (verdict, automated_verdict, simulator, role_by_rel_path, video_rel_paths)."""
    manifest, err = _safe_load_json(run_dir / "run.json")
    if err is not None or not isinstance(manifest, dict):
        return "unknown", None, "unknown", {}, set()
    verdict = str(manifest.get("verdict") or "unknown").upper()
    if verdict not in ("PASS", "FAIL", "INCONCLUSIVE"):
        verdict = "unknown"
    raw_auto = manifest.get("automated_verdict")
    automated_verdict: str | None = None
    if raw_auto is not None:
        candidate = str(raw_auto).upper()
        automated_verdict = candidate if candidate in ("PASS", "FAIL", "INCONCLUSIVE") else "unknown"
    provenance = manifest.get("provenance")
    simulator = "unknown"
    if isinstance(provenance, dict):
        sim_obj = provenance.get("simulator")
        if isinstance(sim_obj, dict) and isinstance(sim_obj.get("name"), str) and sim_obj["name"]:
            simulator = sim_obj["name"]
    roles: dict[str, str] = {}
    videos: set[str] = set()
    artifacts = manifest.get("artifacts")
    run_prefix = f"runs/{run_dir.name}/"
    if isinstance(artifacts, list):
        for artifact in artifacts:
            if not isinstance(artifact, dict):
                continue
            rel = artifact.get("path")
            if not isinstance(rel, str) or not rel or "\\" in rel or posixpath.isabs(rel):
                continue
            full_rel = posixpath.normpath(run_prefix + rel)
            if not full_rel.startswith(run_prefix):
                continue
            role = artifact.get("role")
            if isinstance(role, str):
                roles[full_rel] = role
            media_type = str(artifact.get("media_type") or "").lower()
            if media_type.startswith("video/"):
                videos.add(full_rel)
    return verdict, automated_verdict, simulator, roles, videos


def _walk_files(root: Path, skipped_symlinks: list[str]) -> list[tuple[Path, Path, int]]:
    """Return (abs_path, rel_path, size_bytes) for regular files, skipping symlinks."""
    entries: list[tuple[Path, Path, int]] = []
    if not root.is_dir() or root.is_symlink():
        return entries
    for current, dirs, files in os.walk(root, followlinks=False):
        base = Path(current)
        kept_dirs: list[str] = []
        for name in sorted(dirs):
            candidate = base / name
            if candidate.is_symlink():
                skipped_symlinks.append(candidate.relative_to(root).as_posix())
            else:
                kept_dirs.append(name)
        dirs[:] = kept_dirs
        for name in sorted(files):
            candidate = base / name
            try:
                st = candidate.lstat()
            except OSError:
                continue
            if stat.S_ISLNK(st.st_mode):
                skipped_symlinks.append(candidate.relative_to(root).as_posix())
                continue
            if not stat.S_ISREG(st.st_mode):
                continue
            entries.append((candidate, candidate.relative_to(root), st.st_size))
    return entries


def _measure_gzip_candidate(
    abs_path: Path,
    size_bytes: int,
    bucket: GzipEstimate,
    budget_remaining: int,
) -> int:
    bucket.eligible_bytes += size_bytes
    bucket.eligible_files += 1
    if size_bytes > MAX_GZIP_FILE_BYTES:
        bucket.truncated = True
        bucket.truncation_reasons.add("single-file cap")
        return budget_remaining
    if size_bytes > budget_remaining:
        bucket.truncated = True
        bucket.truncation_reasons.add("size budget")
        return budget_remaining
    raw = _safe_read_bounded(abs_path, min(MAX_GZIP_FILE_BYTES, budget_remaining))
    if raw is None:
        bucket.truncated = True
        bucket.truncation_reasons.add("read error or growth")
        return budget_remaining
    packed = gzip.compress(raw, compresslevel=6, mtime=0)
    bucket.measured_bytes += len(raw)
    bucket.measured_files += 1
    effective = min(len(packed), len(raw))
    bucket.compressed_bytes += effective
    bucket.saved_bytes += len(raw) - effective
    return budget_remaining - len(raw)


def _discover_viewers(
    site: Path, protected_versions: set[str]
) -> list[tuple[str, str, Path, bool]]:
    """Return (label, kind, path, protected) for rolling and versioned report viewers."""
    found: list[tuple[str, str, Path, bool]] = []
    rolling = site / "docs" / "reports"
    if rolling.is_dir() and not rolling.is_symlink():
        found.append(("docs/reports", "rolling", rolling, False))
    reports = site / "reports"
    if reports.is_dir() and not reports.is_symlink():
        candidates = [
            child
            for child in reports.iterdir()
            if not child.is_symlink()
            and child.is_dir()
            and (
                (not (child / "index.json").is_symlink() and (child / "index.json").is_file())
                or (not (child / "runs").is_symlink() and (child / "runs").is_dir())
            )
        ]
        for child in sorted(candidates, key=lambda p: _version_sort_key(p.name), reverse=True):
            found.append(
                (f"reports/{child.name}", "version", child, child.name in protected_versions)
            )
    return found


def measure_site(
    site: Path,
    *,
    state_path: Path | None = None,
    last_passing_path: Path | None = None,
    max_site_size_mb: float = DEFAULT_MAX_SITE_SIZE_MB,
    measure_gzip: bool = False,
    gzip_min_bytes: int = DEFAULT_GZIP_MIN_BYTES,
    max_gzip_bytes: int = DEFAULT_MAX_GZIP_BYTES,
    top: int = 10,
) -> dict[str, Any]:
    if not math.isfinite(max_site_size_mb) or max_site_size_mb <= 0:
        raise ReportSizeError("--max-site-size-mb must be a positive finite number.")
    if gzip_min_bytes < 0:
        raise ReportSizeError("--gzip-min-bytes must be a non-negative integer.")
    if max_gzip_bytes < 0:
        raise ReportSizeError("--max-gzip-bytes must be a non-negative integer.")
    if top < 1:
        raise ReportSizeError("--top must be at least 1.")
    if not site.is_dir() or site.is_symlink():
        raise ReportSizeError(f"Site directory does not exist: {site}")

    warnings: list[str] = []
    protected_versions = _load_protected_versions(state_path, warnings)
    cited_runs, cited_sources = _load_cited_runs(last_passing_path, warnings)
    skipped_symlinks: list[str] = []
    all_files = _walk_files(site, skipped_symlinks)
    all_rel_paths = {rel.as_posix() for _, rel, _ in all_files}

    viewers = _discover_viewers(site, protected_versions)
    viewer_prefixes: list[tuple[str, ViewerStats, Path]] = [
        (label, ViewerStats(name=label, path=label, kind=kind, protected=prot), vpath)
        for label, kind, vpath, prot in viewers
    ]
    prefix_lookup = {label: stats for label, stats, _ in viewer_prefixes}
    direct_links_by_viewer: dict[str, set[str]] = {}
    roles_by_viewer: dict[str, dict[str, str]] = {}
    videos_by_viewer: dict[str, set[str]] = {}

    for label, stats, vpath in viewer_prefixes:
        direct_links_by_viewer[label] = _collect_direct_links(vpath) if measure_gzip else set()
        roles: dict[str, str] = {}
        videos: set[str] = set()
        runs_dir = vpath / "runs"
        if runs_dir.is_dir() and not runs_dir.is_symlink():
            for child in sorted(runs_dir.iterdir()):
                if child.is_symlink() or not child.is_dir():
                    continue
                verdict, auto_verdict, simulator, run_roles, run_videos = _read_run_metadata(child)
                stats.runs[child.name] = RunInfo(
                    viewer=label,
                    run_id=child.name,
                    verdict=verdict,
                    automated_verdict=auto_verdict,
                    simulator=simulator,
                    cited=child.name in cited_runs,
                )
                roles.update(run_roles)
                videos.update(run_videos)
        roles_by_viewer[label] = roles
        videos_by_viewer[label] = videos

    total_bytes = 0
    total_files = 0
    site_categories: dict[str, int] = defaultdict(int)
    site_json_buckets: dict[str, int] = defaultdict(int)
    other_bytes = 0
    other_files = 0
    largest_files: list[tuple[int, str, str]] = []
    gzip_budget_by_viewer: dict[str, int] = {
        label: max_gzip_bytes for label, _, _ in viewer_prefixes
    }

    for abs_path, rel_path, size_bytes in all_files:
        rel_posix = rel_path.as_posix()
        total_bytes += size_bytes
        total_files += 1

        matched_label: str | None = None
        for label, _, _ in viewer_prefixes:
            if rel_posix.startswith(label + "/"):
                matched_label = label
                break

        category = _classify_category(rel_path)
        if matched_label is None:
            site_categories[category] += size_bytes
            if category == "json":
                site_json_buckets[_json_bucket(size_bytes)] += size_bytes
            largest_files.append((size_bytes, rel_posix, category))
            other_bytes += size_bytes
            other_files += 1
            continue

        rel_in_viewer = Path(rel_posix[len(matched_label) + 1 :])
        rel_in_viewer_posix = rel_in_viewer.as_posix()
        parts = rel_in_viewer.parts
        in_known_run = len(parts) >= 3 and parts[0] == "runs" and parts[1] in prefix_lookup[matched_label].runs
        is_video = category == "video" or (
            in_known_run and rel_in_viewer_posix in videos_by_viewer[matched_label]
        )
        if is_video:
            category = "video"

        site_categories[category] += size_bytes
        if category == "json":
            site_json_buckets[_json_bucket(size_bytes)] += size_bytes
        largest_files.append((size_bytes, rel_posix, category))

        stats = prefix_lookup[matched_label]
        stats.size_bytes += size_bytes
        stats.file_count += 1
        stats.categories[category] += size_bytes
        if category == "json":
            stats.json_buckets[_json_bucket(size_bytes)] += size_bytes

        if not in_known_run:
            continue

        run_id = parts[1]
        info = stats.runs[run_id]
        info.size_bytes += size_bytes
        info.file_count += 1
        if is_video:
            info.video_bytes += size_bytes
        elif category == "json":
            info.json_bytes += size_bytes
        elif category == "compressed_json":
            info.compressed_json_bytes += size_bytes

        if measure_gzip and not is_video and size_bytes >= gzip_min_bytes:
            name_lower = rel_in_viewer.name.lower()
            has_sibling_gz = f"{rel_posix}.report-gz" in all_rel_paths
            if not name_lower.endswith(".report-gz") and not has_sibling_gz:
                direct = direct_links_by_viewer[matched_label]
                roles = roles_by_viewer[matched_label]
                suffix = rel_in_viewer.suffix.lower()
                budget = gzip_budget_by_viewer[matched_label]
                if suffix == ".json" and not (len(parts) == 3 and name_lower == "run.json"):
                    role = roles.get(rel_in_viewer_posix, "")
                    if _is_trial_data(rel_in_viewer, roles):
                        if rel_in_viewer_posix not in direct:
                            gzip_budget_by_viewer[matched_label] = _measure_gzip_candidate(
                                abs_path, size_bytes, stats.gzip_json_trial, budget
                            )
                    elif not _is_summary_or_result(rel_in_viewer) and role not in PUBLIC_ROLES:
                        if rel_in_viewer_posix not in direct:
                            gzip_budget_by_viewer[matched_label] = _measure_gzip_candidate(
                                abs_path,
                                size_bytes,
                                stats.gzip_json_non_trial,
                                budget,
                            )
                elif suffix in COMPRESSIBLE_TEXT_SUFFIXES and rel_in_viewer_posix not in direct:
                    gzip_budget_by_viewer[matched_label] = _measure_gzip_candidate(
                        abs_path, size_bytes, stats.gzip_text, budget
                    )

    by_verdict: dict[str, dict[str, int]] = defaultdict(
        lambda: {"runs": 0, "size_bytes": 0, "video_bytes": 0}
    )
    by_simulator: dict[str, dict[str, int]] = defaultdict(
        lambda: {"runs": 0, "size_bytes": 0, "video_bytes": 0}
    )
    all_runs: list[RunInfo] = []

    for _, stats, _ in viewer_prefixes:
        for info in stats.runs.values():
            all_runs.append(info)
            v_bucket = by_verdict[info.verdict]
            v_bucket["runs"] += 1
            v_bucket["size_bytes"] += info.size_bytes
            v_bucket["video_bytes"] += info.video_bytes

            s_bucket = by_simulator[info.simulator]
            s_bucket["runs"] += 1
            s_bucket["size_bytes"] += info.size_bytes
            s_bucket["video_bytes"] += info.video_bytes

            if info.video_bytes > 0:
                if info.retains_video():
                    stats.retained_video_bytes += info.video_bytes
                    stats.retained_video_runs += 1
                else:
                    stats.passing_uncited_video_bytes += info.video_bytes
                    stats.passing_uncited_video_runs += 1

    limit_bytes = int(max_site_size_mb * BYTES_PER_MB)
    rolling_stats = prefix_lookup.get("docs/reports")
    version_stats = [stats for _, stats, _ in viewer_prefixes if stats.kind == "version"]
    rolling_bytes = rolling_stats.size_bytes if rolling_stats else 0
    versioned_total_bytes = sum(s.size_bytes for s in version_stats)
    fixed_bytes = rolling_bytes + other_bytes

    def _gzip_dict(est: GzipEstimate) -> dict[str, Any]:
        return {
            "eligible_bytes": est.eligible_bytes,
            "eligible_files": est.eligible_files,
            "measured_bytes": est.measured_bytes,
            "measured_files": est.measured_files,
            "compressed_bytes": est.compressed_bytes,
            "saved_bytes": est.saved_bytes,
            "truncated": est.truncated,
            "truncation_reasons": sorted(est.truncation_reasons),
        }

    def _viewer_dict(stats: ViewerStats) -> dict[str, Any]:
        return {
            "name": stats.name,
            "kind": stats.kind,
            "protected": stats.protected,
            "size_bytes": stats.size_bytes,
            "file_count": stats.file_count,
            "run_count": len(stats.runs),
            "categories": dict(sorted(stats.categories.items())),
            "json_buckets": dict(sorted(stats.json_buckets.items())),
            "video_slimming": {
                "passing_uncited_video_bytes": stats.passing_uncited_video_bytes,
                "passing_uncited_video_runs": stats.passing_uncited_video_runs,
                "retained_video_bytes": stats.retained_video_bytes,
                "retained_video_runs": stats.retained_video_runs,
            },
            "gzip_estimates": {
                "json_non_trial": _gzip_dict(stats.gzip_json_non_trial),
                "json_trial": _gzip_dict(stats.gzip_json_trial),
                "text": _gzip_dict(stats.gzip_text),
                "total_saved_bytes": (
                    stats.gzip_json_non_trial.saved_bytes
                    + stats.gzip_json_trial.saved_bytes
                    + stats.gzip_text.saved_bytes
                ),
            },
        }

    avg_version_bytes = (
        versioned_total_bytes // len(version_stats) if version_stats else None
    )
    avg_version_gzip_saved = (
        sum(
            s.gzip_json_non_trial.saved_bytes
            + s.gzip_json_trial.saved_bytes
            + s.gzip_text.saved_bytes
            for s in version_stats
        )
        // len(version_stats)
        if version_stats and measure_gzip
        else None
    )
    avg_version_video_saved = (
        sum(s.passing_uncited_video_bytes for s in version_stats) // len(version_stats)
        if version_stats
        else None
    )
    available_for_versions = max(0, limit_bytes - fixed_bytes)
    rolling_gzip_saved = (
        (
            rolling_stats.gzip_json_non_trial.saved_bytes
            + rolling_stats.gzip_json_trial.saved_bytes
            + rolling_stats.gzip_text.saved_bytes
        )
        if rolling_stats and measure_gzip
        else 0
    )
    rolling_video_saved = (
        rolling_stats.passing_uncited_video_bytes if rolling_stats else 0
    )
    gzip_truncated = any(
        getattr(s, attr).truncated
        for _, s, _ in viewer_prefixes
        for attr in ("gzip_json_non_trial", "gzip_json_trial", "gzip_text")
    )

    def _fit_count(available: int, per_version: int | None) -> int | None:
        if per_version is None or per_version <= 0:
            return None
        return available // per_version

    largest_files.sort(key=lambda item: (-item[0], item[1]))
    all_runs.sort(key=lambda item: (-item.size_bytes, item.viewer, item.run_id))

    total_gzip_json_non_trial = sum(s.gzip_json_non_trial.saved_bytes for _, s, _ in viewer_prefixes)
    total_gzip_json_trial = sum(s.gzip_json_trial.saved_bytes for _, s, _ in viewer_prefixes)
    total_gzip_text = sum(s.gzip_text.saved_bytes for _, s, _ in viewer_prefixes)
    total_gzip_saved = total_gzip_json_non_trial + total_gzip_json_trial + total_gzip_text
    total_passing_uncited_video = sum(
        s.passing_uncited_video_bytes for _, s, _ in viewer_prefixes
    )
    total_retained_video = sum(s.retained_video_bytes for _, s, _ in viewer_prefixes)

    return {
        "format": "release-qualification-report-size/1",
        "site": str(site),
        "limit_bytes": limit_bytes,
        "max_site_size_mb": max_site_size_mb,
        "total_bytes": total_bytes,
        "total_files": total_files,
        "headroom_bytes": limit_bytes - total_bytes,
        "rolling_bytes": rolling_bytes,
        "versioned_total_bytes": versioned_total_bytes,
        "version_count": len(version_stats),
        "other_bytes": other_bytes,
        "other_files": other_files,
        "skipped_symlinks": sorted(skipped_symlinks),
        "warnings": warnings,
        "measure_gzip": measure_gzip,
        "gzip_min_bytes": gzip_min_bytes,
        "max_gzip_bytes": max_gzip_bytes,
        "cited_runs_count": len(cited_runs),
        "cited_sources": cited_sources,
        "categories": dict(sorted(site_categories.items())),
        "json_buckets": dict(sorted(site_json_buckets.items())),
        "by_verdict": dict(sorted(by_verdict.items())),
        "by_simulator": dict(sorted(by_simulator.items())),
        "savings_estimates": {
            "gzip_json_non_trial_saved_bytes": total_gzip_json_non_trial,
            "gzip_json_trial_saved_bytes": total_gzip_json_trial,
            "gzip_text_saved_bytes": total_gzip_text,
            "gzip_total_saved_bytes": total_gzip_saved,
            "passing_uncited_video_bytes": total_passing_uncited_video,
            "retained_video_bytes": total_retained_video,
            "note": (
                "Passing-uncited video bytes exclude FAIL, INCONCLUSIVE, unknown-verdict, "
                "non-PASS automated_verdict runs, and runs listed in qualification/last-passing.json. "
                "Template release citations are not expanded, and protected immutable versions are "
                "still included in the sum. It is an upper bound before subtracting any replacement "
                "thumbnail bytes. Note that livingproof-reporter currently compresses .json only "
                "(not text/SVG suffixes)."
            ),
        },
        "capacity_estimate": {
            "fixed_bytes": fixed_bytes,
            "avg_version_bytes": avg_version_bytes,
            "gzip_truncated": gzip_truncated,
            "versions_fit_current": _fit_count(available_for_versions, avg_version_bytes),
            "versions_fit_after_gzip": _fit_count(
                max(0, limit_bytes - max(0, fixed_bytes - rolling_gzip_saved)),
                (
                    max(1, avg_version_bytes - avg_version_gzip_saved)
                    if avg_version_bytes is not None and avg_version_gzip_saved is not None
                    else None
                ),
            ),
            "versions_fit_after_video_slimming": _fit_count(
                max(0, limit_bytes - max(0, fixed_bytes - rolling_video_saved)),
                (
                    max(1, avg_version_bytes - avg_version_video_saved)
                    if avg_version_bytes is not None and avg_version_video_saved is not None
                    else None
                ),
            ),
        },
        "viewers": [_viewer_dict(stats) for _, stats, _ in viewer_prefixes],
        "top_files": [
            {"path": path, "size_bytes": size, "category": cat}
            for size, path, cat in largest_files[:top]
        ],
        "top_runs": [
            {
                "viewer": info.viewer,
                "run_id": info.run_id,
                "verdict": info.verdict,
                "automated_verdict": info.automated_verdict,
                "simulator": info.simulator,
                "cited": info.cited,
                "size_bytes": info.size_bytes,
                "video_bytes": info.video_bytes,
                "json_bytes": info.json_bytes,
                "compressed_json_bytes": info.compressed_json_bytes,
                "file_count": info.file_count,
            }
            for info in all_runs[:top]
        ],
    }


def render_markdown(report: dict[str, Any], title: str = "Qualification report site size") -> str:
    headroom = int(report["headroom_bytes"])
    status = (
        f"{_format_mb(headroom)} under limit"
        if headroom >= 0
        else f"{_format_mb(-headroom)} OVER limit"
    )
    safe_title = " ".join(CONTROL_CHARS_RE.sub(" ", str(title)).split())
    lines = [
        f"### {safe_title}",
        "",
        f"- Total site: **{_format_mb(report['total_bytes'])}** (`{report['total_bytes']:,}` bytes, {report['total_files']} files) vs **{_format_mb(report['limit_bytes'])}** limit — **{status}**.",
        f"- Rolling `docs/reports/`: {_format_mb(report['rolling_bytes'])} | Versioned `reports/*` ({report['version_count']}): {_format_mb(report['versioned_total_bytes'])} | Other manual assets: {_format_mb(report['other_bytes'])}.",
    ]
    if report["skipped_symlinks"]:
        lines.append(
            f"- Skipped symlinks: {len(report['skipped_symlinks'])} (not traversed)."
        )
    for warning in report.get("warnings") or []:
        lines.append(f"- Warning: {_escape_md_code(warning)}")

    viewers = report["viewers"]
    if viewers:
        lines.extend(
            [
                "",
                "| Viewer | Protected | Runs | Total | Video | JSON (uncompressed) | `.report-gz` | Est. gzip saved | Est. pass-uncited video |",
                "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
            ]
        )
        for v in viewers:
            cats = v["categories"]
            gz_saved = v["gzip_estimates"]["total_saved_bytes"]
            gz_cell = _format_mb(gz_saved) if report["measure_gzip"] else "n/a"
            pass_vid = v["video_slimming"]["passing_uncited_video_bytes"]
            lines.append(
                f"| {_escape_md_code(v['name'])} | {'yes' if v['protected'] else 'no'} | {v['run_count']} | "
                f"{_format_mb(v['size_bytes'])} | {_format_mb(cats.get('video', 0))} | "
                f"{_format_mb(cats.get('json', 0))} | {_format_mb(cats.get('compressed_json', 0))} | "
                f"{gz_cell} | {_format_mb(pass_vid)} |"
            )

    lines.extend(["", "| Category | Bytes |", "| --- | ---: |"])
    for cat, size in sorted(report["categories"].items(), key=lambda kv: (-kv[1], kv[0])):
        lines.append(f"| {_escape_md_code(cat)} | {_format_mb(size)} (`{size:,}`) |")

    if report["json_buckets"]:
        lines.extend(["", "| Uncompressed JSON bucket | Bytes |", "| --- | ---: |"])
        for bucket in ("over_1mb", "64kb_to_1mb", "16kb_to_64kb", "under_16kb"):
            if bucket in report["json_buckets"]:
                size = report["json_buckets"][bucket]
                label = f"{bucket} ({BUCKET_LABELS[bucket]})"
                lines.append(f"| {_escape_md_code(label)} | {_format_mb(size)} (`{size:,}`) |")

    if report["by_verdict"]:
        lines.extend(
            ["", "| Verdict | Runs | Total | Video |", "| --- | ---: | ---: | ---: |"]
        )
        for verdict, data in sorted(report["by_verdict"].items()):
            lines.append(
                f"| {_escape_md_code(verdict)} | {data['runs']} | {_format_mb(data['size_bytes'])} | {_format_mb(data['video_bytes'])} |"
            )

    if report["by_simulator"]:
        lines.extend(
            ["", "| Simulator | Runs | Total | Video |", "| --- | ---: | ---: | ---: |"]
        )
        for sim, data in sorted(report["by_simulator"].items()):
            lines.append(
                f"| {_escape_md_code(sim)} | {data['runs']} | {_format_mb(data['size_bytes'])} | {_format_mb(data['video_bytes'])} |"
            )

    savings = report["savings_estimates"]
    lines.extend(["", "#### Estimated savings (no files modified)"])
    if report["measure_gzip"]:
        lines.append(
            f"- Lossless gzip (`>= {report['gzip_min_bytes']:,}` B, excluding `run.json`/summaries/results/direct links): "
            f"**{_format_mb(savings['gzip_total_saved_bytes'])}** "
            f"(non-trial JSON: {_format_mb(savings['gzip_json_non_trial_saved_bytes'])}; "
            f"trial JSON: {_format_mb(savings['gzip_json_trial_saved_bytes'])}; "
            f"text/SVG, not yet compressed by `livingproof-reporter`: {_format_mb(savings['gzip_text_saved_bytes'])})."
        )
        truncated = []
        for v in viewers:
            for k in ("json_non_trial", "json_trial", "text"):
                entry = v["gzip_estimates"][k]
                if entry["truncated"]:
                    reasons = ", ".join(entry.get("truncation_reasons") or ["cap"])
                    truncated.append(f"{v['name']} ({k}: {reasons})")
        if truncated:
            lines.append(
                f"- Gzip measurement incomplete (partial lower bound) on: {_escape_md_code('; '.join(truncated))}."
            )
    else:
        lines.append("- Lossless gzip: not measured (pass `--measure-gzip`).")
    lines.append(
        f"- Passing, uncited trial videos (upper bound before thumbnails): **{_format_mb(savings['passing_uncited_video_bytes'])}** "
        f"(retained failing/inconclusive/unknown/non-PASS automated/cited videos: {_format_mb(savings['retained_video_bytes'])}; "
        f"cited run IDs from `last-passing.json`: {report['cited_runs_count']})."
    )

    cap = report["capacity_estimate"]
    if cap["avg_version_bytes"] is not None:
        parts = [f"current ~{cap['versions_fit_current']} version(s)"]
        if cap["versions_fit_after_gzip"] is not None:
            suffix = " (partial lower bound)" if cap.get("gzip_truncated") else ""
            parts.append(f"after gzip ~{cap['versions_fit_after_gzip']}{suffix}")
        if cap["versions_fit_after_video_slimming"] is not None:
            parts.append(
                f"after passing-uncited video slimming ~{cap['versions_fit_after_video_slimming']}"
            )
        lines.append(
            f"- Capacity estimate (avg {_format_mb(cap['avg_version_bytes'])}/version, fixed {_format_mb(cap['fixed_bytes'])}): {', '.join(parts)}."
        )

    if report["top_files"]:
        lines.extend(["", "| Largest files | Category | Bytes |", "| --- | --- | ---: |"])
        for item in report["top_files"]:
            lines.append(
                f"| {_escape_md_code(item['path'])} | {_escape_md_code(item['category'])} | {_format_mb(item['size_bytes'])} |"
            )

    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--site", type=Path, required=True, help="Assembled site root directory.")
    parser.add_argument("--state", type=Path, default=None, help="Optional protected-reports.json path.")
    parser.add_argument(
        "--last-passing",
        type=Path,
        default=None,
        help="Optional qualification/last-passing.json path.",
    )
    parser.add_argument(
        "--max-site-size-mb",
        type=float,
        default=DEFAULT_MAX_SITE_SIZE_MB,
        help="Site size limit in decimal MB (1,000,000 bytes).",
    )
    parser.add_argument(
        "--measure-gzip",
        action="store_true",
        help="Measure lossless gzip savings on eligible uncompressed JSON and text evidence.",
    )
    parser.add_argument(
        "--gzip-min-bytes",
        type=int,
        default=DEFAULT_GZIP_MIN_BYTES,
        help="Minimum file size in bytes for --measure-gzip.",
    )
    parser.add_argument(
        "--max-gzip-bytes",
        type=int,
        default=DEFAULT_MAX_GZIP_BYTES,
        help="Maximum total bytes compressed per viewer by --measure-gzip.",
    )
    parser.add_argument(
        "--top",
        type=int,
        default=10,
        help="Number of largest files and runs to record.",
    )
    parser.add_argument(
        "--title",
        default="Qualification report site size",
        help="Heading for Markdown output.",
    )
    parser.add_argument("--json-out", type=Path, default=None, help="Optional JSON output path.")
    parser.add_argument(
        "--summary-file",
        type=Path,
        default=None,
        help="Optional Markdown summary file to append to (for example $GITHUB_STEP_SUMMARY).",
    )
    parser.add_argument(
        "--best-effort",
        action="store_true",
        help="Warn and exit 0 if --site is missing or unreadable (CLI flags are still validated).",
    )
    args = parser.parse_args(argv)

    # Validate numeric arguments even in --best-effort mode.
    if not math.isfinite(args.max_site_size_mb) or args.max_site_size_mb <= 0:
        print("Error: --max-site-size-mb must be a positive finite number.", file=sys.stderr)
        return 1
    if args.gzip_min_bytes < 0 or args.max_gzip_bytes < 0 or args.top < 1:
        print("Error: numeric bounds must be valid (--gzip-min-bytes >= 0, --max-gzip-bytes >= 0, --top >= 1).", file=sys.stderr)
        return 1

    try:
        report = measure_site(
            args.site,
            state_path=args.state,
            last_passing_path=args.last_passing,
            max_site_size_mb=args.max_site_size_mb,
            measure_gzip=args.measure_gzip,
            gzip_min_bytes=args.gzip_min_bytes,
            max_gzip_bytes=args.max_gzip_bytes,
            top=args.top,
        )
    except (ReportSizeError, OSError) as exc:
        if args.best_effort:
            print(f"Warning: report size measurement skipped: {exc}", file=sys.stderr)
            return 0
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    for warning in report["warnings"]:
        print(f"Warning: {warning}", file=sys.stderr)

    markdown = render_markdown(report, title=args.title)
    try:
        if args.json_out is not None:
            args.json_out.parent.mkdir(parents=True, exist_ok=True)
            args.json_out.write_text(
                json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8"
            )
        if args.summary_file is not None:
            args.summary_file.parent.mkdir(parents=True, exist_ok=True)
            with args.summary_file.open("a", encoding="utf-8") as handle:
                handle.write(markdown + "\n")
    except OSError as exc:
        if args.best_effort:
            print(f"Warning: could not write report size output: {exc}", file=sys.stderr)
            return 0
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    sys.stdout.write(markdown)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
