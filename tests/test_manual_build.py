# SPDX-License-Identifier: Apache-2.0
"""Tests for the static passthrough in tools/manual/build.py."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools/manual"))

import build  # noqa: E402


class StaticPassthroughTests(unittest.TestCase):
    def test_reads_build_manual_json_and_plain_lists(self) -> None:
        self.assertEqual(build.static_dirs('["docs/reports", "docs/static"]'), ("docs/reports", "docs/static"))
        self.assertEqual(build.static_dirs("docs/reports  docs/static"), ("docs/reports", "docs/static"))
        self.assertEqual(build.static_dirs(""), build.DEFAULT_STATIC_DIRS)
        self.assertEqual(build.static_dirs("[]"), build.DEFAULT_STATIC_DIRS)

    def test_rejects_directories_outside_docs(self) -> None:
        for value in ('["docs"]', "../docs/reports", "assets", '["docs/reports", 3]'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                build.static_dirs(value)

    def test_matches_paths_inside_static_directories_only(self) -> None:
        dirs = ("docs/reports",)
        self.assertTrue(build.in_static_dir("docs/reports/index.html", dirs))
        self.assertTrue(build.in_static_dir("docs/reports", dirs))
        self.assertFalse(build.in_static_dir("docs/reports-old/index.html", dirs))
        self.assertFalse(build.in_static_dir("docs/index.md", dirs))


if __name__ == "__main__":
    unittest.main()
