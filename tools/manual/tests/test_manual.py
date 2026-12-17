# SPDX-License-Identifier: Apache-2.0
"""Verify the built release-qualification repository manual."""

from __future__ import annotations

import json
import posixpath
import re
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[3]
HTML = ROOT / "artifacts/manual/html"

REQUIRED_PAGES = (
    "index.html",
    "overview.html",
    "AGENTS.html",
    "tasks.html",
    "docs/contribute.html",
    "docs/qualification-history.html",
    "docs/public-history-qualification.html",
    "docs/release-guidelines.html",
    "docs/reports/index.html",
    "version.html",
    "LICENSE.html",
    "build.json",
    "assets/brand.css",
)


def test_required_pages_and_metadata_exist() -> None:
    for rel in REQUIRED_PAGES:
        assert (HTML / rel).is_file(), f"missing required manual page: {rel}"
    build = json.loads((HTML / "build.json").read_text(encoding="utf-8"))
    assert build["repository"] == "release-qualification"
    assert len(build["source_commit"]) == 40
    assert build["generator"].startswith("zensical==")
    tasks_html = (HTML / "tasks.html").read_text(encoding="utf-8")
    assert "Generated from <code>Taskfile.yml</code>" in tasks_html
    assert "<table>" in tasks_html


def test_report_history_is_published_and_linked() -> None:
    history_page = (HTML / "docs/qualification-history.html").read_text(encoding="utf-8")
    assert 'href="reports/index.html"' in history_page
    assert 'href="public-history-qualification.html"' in history_page
    for page in ("qualification-matrix", "contribute"):
        text = (HTML / f"docs/{page}.html").read_text(encoding="utf-8")
        assert 'href="public-history-qualification.html"' in text, page
    index_page = (HTML / "index.html").read_text(encoding="utf-8")
    assert 'href="docs/reports/index.html"' in index_page
    summary = (HTML / "docs/reports/index.html").read_text(encoding="utf-8")
    assert "Qualification report history" in summary
    if 'href="history/index.html"' in summary:
        for rel in ("index.html", "index.json", ".nojekyll"):
            assert (HTML / "docs/reports/history" / rel).exists(), f"missing viewer file {rel}"


def test_every_local_link_resolves() -> None:
    pages = sorted(HTML.rglob("*.html"))
    expected_html_count = sum(1 for rel in REQUIRED_PAGES if rel.endswith(".html"))
    assert len(pages) >= expected_html_count
    broken = []
    for path in pages:
        rel = path.relative_to(HTML).as_posix()
        for match in re.finditer(r'(?:href|src)="([^"]+)"', path.read_text(encoding="utf-8")):
            url = urlsplit(match[1])
            if url.scheme or url.netloc or not url.path:
                continue
            path_part = unquote(url.path)
            if path_part.startswith("/"):
                prefix = "/release-qualification/"
                if not path_part.startswith(prefix):
                    broken.append(f"{rel} -> {match[1]}")
                    continue
                target = posixpath.normpath(path_part[len(prefix) :] or "index.html")
            else:
                target = posixpath.normpath(posixpath.join(posixpath.dirname(rel), path_part))
            resolved = HTML / target
            if resolved.is_dir():
                resolved = resolved / "index.html"
            if not resolved.exists():
                broken.append(f"{rel} -> {match[1]}")
    assert broken == [], f"broken local links: {broken}"
