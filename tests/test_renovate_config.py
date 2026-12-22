# SPDX-License-Identifier: Apache-2.0
"""Deterministic checks for the repository Renovate configuration."""

from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class RenovateConfigTests(unittest.TestCase):
    def setUp(self) -> None:
        self.config = json.loads((ROOT / "renovate.json").read_text(encoding="utf-8"))

    def test_proposal_only_disables_automerge_globally_and_in_trailing_rule(self) -> None:
        self.assertIs(self.config.get("automerge"), False)
        self.assertIs(self.config.get("platformAutomerge"), False)
        rules = self.config.get("packageRules", [])
        self.assertTrue(rules, "packageRules must explicitly override inherited major automerge")
        last = rules[-1]
        self.assertEqual(last.get("matchPackageNames"), ["*"])
        self.assertIs(last.get("automerge"), False)
        self.assertIs(last.get("platformAutomerge"), False)

    def test_custom_managers_match_exact_four_runtime_declarations(self) -> None:
        managers = self.config.get("customManagers", [])
        self.assertEqual(len(managers), 2)
        candidates = sorted(
            p
            for folder in (".github/workflows", "qualification", "docs")
            for p in (ROOT / folder).rglob("*")
            if p.is_file()
        )
        found: list[tuple[str, str, str, str]] = []
        for mgr in managers:
            self.assertEqual(mgr.get("customType"), "regex")
            self.assertEqual(mgr.get("datasourceTemplate"), "docker")
            self.assertEqual(mgr.get("versioningTemplate"), "semver")
            for raw_pattern in mgr["managerFilePatterns"]:
                self.assertTrue(raw_pattern.startswith("/") and raw_pattern.endswith("/"), raw_pattern)
            patterns = [re.compile(p[1:-1]) for p in mgr["managerFilePatterns"]]
            matchers = [
                re.compile(re.sub(r"\(\?<([A-Za-z_][A-Za-z0-9_]*)>", r"(?P<\1>", m))
                for m in mgr["matchStrings"]
            ]
            for path in candidates:
                rel = path.relative_to(ROOT).as_posix()
                if not any(p.search(rel) for p in patterns):
                    continue
                text = path.read_text(encoding="utf-8")
                for matcher in matchers:
                    for match in matcher.finditer(text):
                        found.append(
                            (
                                rel,
                                mgr["depNameTemplate"],
                                match.group("currentValue"),
                                match.group("currentDigest"),
                            )
                        )
        summary = sorted((rel, dep) for rel, dep, _, _ in found)
        self.assertEqual(
            summary,
            [
                (".github/workflows/qualify.yml", "ghcr.io/living-proof-labs/livingproof"),
                (".github/workflows/qualify.yml", "ghcr.io/living-proof-labs/livingproof-gazebo"),
                (".github/workflows/verify-and-report.yml", "ghcr.io/living-proof-labs/livingproof"),
                (".github/workflows/verify.yml", "ghcr.io/living-proof-labs/livingproof"),
            ],
        )
        workflow_text = (ROOT / ".github/workflows/renovate.yml").read_text(encoding="utf-8")
        self.assertIn("ref: ${{ steps.preset.outputs.tag }}", workflow_text)
        for _, _, tag, digest in found:
            self.assertRegex(tag, r"^[0-9]+\.[0-9]+\.[0-9]+$")
            self.assertRegex(digest, r"^sha256:[0-9a-f]{64}$")

    def test_custom_regex_docker_rule_excludes_development_tags(self) -> None:
        rules = self.config.get("packageRules", [])
        matching = [
            rule
            for rule in rules
            if rule.get("matchManagers") == ["custom.regex"]
            and rule.get("matchDatasources") == ["docker"]
        ]
        self.assertEqual(len(matching), 1)
        rule = matching[0]
        self.assertEqual(
            sorted(rule["matchPackageNames"]),
            [
                "ghcr.io/living-proof-labs/livingproof",
                "ghcr.io/living-proof-labs/livingproof-gazebo",
            ],
        )
        pattern = re.compile(rule["allowedVersions"][1:-1])
        self.assertIsNotNone(pattern.match("17.8.17"))
        self.assertIsNone(pattern.match("17.8.17-development"))
        self.assertIsNone(pattern.match("17.8.17-rc.1"))


if __name__ == "__main__":
    unittest.main()
