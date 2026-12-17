# SPDX-License-Identifier: Apache-2.0
"""Render repository Markdown and Task reference into a Zensical manual."""

from __future__ import annotations

import hashlib
import json
import os
import posixpath
import re
import shutil
import subprocess
import sys
from importlib.metadata import version as installed_version
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "artifacts/manual"
STAGED_BRAND_CSS = OUT / "brand.css"
REPO_NAME = "release-qualification"
REPO_URL = f"https://github.com/Living-Proof-Labs/{REPO_NAME}"
# Generated or pre-built static directories passed through into the built manual.
# build-manual reserves the same directories in MANUAL_STATIC_DIRS and copies them
# again after this build; the bytes are identical, so both copies agree.
DEFAULT_STATIC_DIRS = ("docs/reports", "docs/static")


def static_dirs(value: str | None = None) -> tuple[str, ...]:
    """Read MANUAL_STATIC_DIRS: build-manual's JSON list, or whitespace-separated paths."""
    value = os.environ.get("MANUAL_STATIC_DIRS", "") if value is None else value
    value = value.strip()
    raw = json.loads(value) if value.startswith("[") else value.split()
    if not isinstance(raw, list) or not all(isinstance(d, str) for d in raw):
        raise ValueError(f"MANUAL_STATIC_DIRS must list directories: {value!r}")
    dirs = tuple(posixpath.normpath(d).strip("/") for d in raw) or DEFAULT_STATIC_DIRS
    for rel in dirs:
        if rel.startswith("..") or rel in ("", ".", "docs") or not rel.startswith("docs/"):
            raise ValueError(f"Static directory must be a subdirectory of docs/: {rel!r}")
    return dirs


def in_static_dir(resolved: str, dirs: tuple[str, ...]) -> bool:
    return any(resolved == rel or resolved.startswith(rel + "/") for rel in dirs)


def copy_static_dirs(html: Path, dirs: tuple[str, ...]) -> None:
    for rel in dirs:
        src = ROOT / rel
        if not src.is_dir():
            continue
        for item in src.rglob("*"):
            if item.is_symlink():
                raise ValueError(f"Static directory contains a symlink: {item}")
        shutil.copytree(src, html / rel, dirs_exist_ok=False)


def run(*args: str) -> str:
    return subprocess.check_output(args, cwd=ROOT, text=True).strip()


def load_brand_css() -> bytes:
    staged = Path(os.environ.get("DOCS_BRAND_CSS") or STAGED_BRAND_CSS)
    if not staged.is_file():
        raise FileNotFoundError(
            f"Missing staged brand.css at {staged}; stage it via build-manual or set DOCS_BRAND_CSS"
        )
    data = staged.read_bytes()
    if not data.strip():
        raise ValueError(f"Staged brand.css at {staged} is empty")
    return data


def render_tasks() -> str:
    if not (ROOT / "Taskfile.yml").exists():
        return "# Tasks\n\nNo `Taskfile.yml` is configured in this repository.\n"
    raw = run("task", "--list", "--json")
    tasks = json.loads(raw).get("tasks", [])
    lines = [
        "# Tasks",
        "",
        "Generated from `Taskfile.yml` using `task --list --json`.",
        "",
        "| Task | Description |",
        "| --- | --- |",
    ]
    for item in tasks:
        name = item.get("name", "")
        desc = (item.get("desc") or "").replace("|", "\\|").replace("\n", " ")
        lines.append(f"| `{name}` | {desc} |")
    lines.append("")
    return "\n".join(lines)


def build() -> None:
    commit = os.environ.get("SOURCE_COMMIT") or run("git", "rev-parse", "HEAD")
    dirty = bool(run("git", "status", "--porcelain"))
    version = os.environ.get("MANUAL_VERSION") or None
    edition = "release" if version else "development"
    docs_label = f"Docs: v{version}" if version else "Docs: development"

    source = OUT / "source"
    if source.exists():
        shutil.rmtree(source)
    source.mkdir(parents=True)

    paths = ["README.md"]
    if (ROOT / "AGENTS.md").exists():
        paths.append("AGENTS.md")
    if (ROOT / "LICENSE").exists():
        paths.append("LICENSE")
    paths += [p.relative_to(ROOT).as_posix() for p in sorted((ROOT / "docs").glob("*.md"))]

    mapping = {p: p for p in paths}
    mapping["README.md"] = "overview.md"
    mapping["docs/index.md"] = "index.md"
    if "LICENSE" in mapping:
        mapping["LICENSE"] = "LICENSE.md"

    record = {
        "repository": REPO_NAME,
        "source_commit": commit,
        "source_dirty": dirty,
        "version": version,
        "edition": edition,
        "docs_label": docs_label,
        "generator": "zensical==" + installed_version("zensical"),
        "sources": {},
    }

    passthrough = static_dirs()
    link_re = re.compile(r'\]\(([^)\s]+)((?:\s+(?:"[^"]*"|\'[^\']*\'))?)\)')

    for path, destination in mapping.items():
        text = (ROOT / path).read_text(encoding="utf-8")
        record["sources"][path] = hashlib.sha256(text.encode("utf-8")).hexdigest()
        dest_file = source / destination
        dest_file.parent.mkdir(parents=True, exist_ok=True)
        if path == "LICENSE":
            dest_file.write_text(f"# License\n\n```text\n{text.rstrip()}\n```\n", encoding="utf-8")
            continue

        def rewrite(match: re.Match[str], path: str = path, destination: str = destination) -> str:
            target = match[1]
            title = match[2]
            url = urlsplit(target)
            if url.scheme or url.netloc or url.path.startswith("/"):
                return match[0]
            if not url.path:
                if path == "README.md" and destination != "overview.md" and url.fragment:
                    return f"](overview.md#{url.fragment}{title})"
                return match[0]
            resolved = posixpath.normpath(posixpath.join(posixpath.dirname(path), url.path))
            if in_static_dir(resolved, passthrough):
                # Keep links into passed-through static directories local to the manual.
                relative = posixpath.relpath(resolved, posixpath.dirname(destination) or ".")
                return "](" + urlunsplit(("", "", relative, url.query, url.fragment)) + title + ")"
            if resolved in mapping:
                relative = posixpath.relpath(
                    mapping[resolved], posixpath.dirname(destination) or "."
                )
                return "](" + urlunsplit(("", "", relative, url.query, url.fragment)) + title + ")"
            return (
                "]("
                + REPO_URL
                + "/blob/"
                + commit
                + "/"
                + resolved
                + (("#" + url.fragment) if url.fragment else "")
                + title
                + ")"
            )

        rendered = link_re.sub(rewrite, text)
        dest_file.write_text(rendered, encoding="utf-8")

    (source / "tasks.md").write_text(render_tasks(), encoding="utf-8")
    (source / "version.md").write_text(
        "\n".join(
            [
                "# Version and source",
                "",
                f"- Repository: [{REPO_NAME}]({REPO_URL})",
                f"- Source commit: `{commit}`",
                f"- Edition: `{edition}` ({docs_label})",
                f"- Generator: `{record['generator']}`",
                "",
            ]
        ),
        encoding="utf-8",
    )

    assets = source / "assets"
    assets.mkdir(parents=True, exist_ok=True)
    (assets / "brand.css").write_bytes(load_brand_css())

    mkdocs_yml = (ROOT / "tools/manual/mkdocs.yml").read_text(encoding="utf-8")
    if "LICENSE" not in mapping:
        mkdocs_yml = mkdocs_yml.replace("  - License: LICENSE.md\n", "")
    config_file = OUT / "mkdocs.yml"
    config_file.write_text(mkdocs_yml, encoding="utf-8")

    html = OUT / "html"
    if html.exists():
        shutil.rmtree(html)

    zensical_bin = Path(sys.executable).parent / "zensical"
    subprocess.run(
        [
            str(zensical_bin),
            "build",
            "-f",
            str(config_file),
            "--clean",
        ],
        cwd=OUT,
        check=True,
    )
    site_dir = OUT / "site"
    if site_dir.exists() and not html.exists():
        site_dir.rename(html)
    copy_static_dirs(html, passthrough)
    (html / "build.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    build()
