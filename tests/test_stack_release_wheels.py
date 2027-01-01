# SPDX-License-Identifier: Apache-2.0
"""Tests for installing the default qualification stack from GitHub release wheels."""

import hashlib
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import qualify  # noqa: E402

PACKAGES = "livingproof-worlds=2.7.0 livingproof-scenario-parameters=5.8.0"
FILES = {
    "https://github.com/Living-Proof-Labs/livingproof-worlds/releases/download/v2.7.0/livingproof_worlds-2.7.0-py3-none-any.whl": b"worlds",
    "https://github.com/Living-Proof-Labs/robot-capability-specs/releases/download/v5.8.0/livingproof_scenario_parameters-5.8.0-py3-none-any.whl": b"scenarios",
}


class StackReleaseWheelTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.directory = Path(self.tmp.name) / "stack"
        self.requested = []
        self.releases = []
        for spec, url in zip(PACKAGES.split(), FILES):
            rest = url.removeprefix("https://github.com/")
            repo, tail = rest.split("/releases/download/")
            tag, wheel = tail.split("/")
            digest = hashlib.sha256(FILES[url]).hexdigest()
            self.releases.append(f"{spec},{repo},{tag},{wheel},{digest}")

    def fetch(self, url):
        self.requested.append(url)
        return FILES[url]

    def prepare(self, packages=PACKAGES, label="baseline", verifier="", fetch=None):
        return qualify.prepare_stack(
            packages, label, verifier, self.releases, self.directory, fetch or self.fetch
        )

    def test_baseline_installs_verified_release_wheels_without_pypi(self):
        prepared = self.prepare()
        self.assertEqual(prepared["offline"], "true")
        self.assertEqual(prepared["packages"], "")
        self.assertEqual(self.requested, list(FILES))
        installed = qualify.stack_install(self.directory, prepared["wheels"], True, PACKAGES)
        wheels = [
            str(self.directory.resolve() / "livingproof_worlds-2.7.0-py3-none-any.whl"),
            str(self.directory.resolve() / "livingproof_scenario_parameters-5.8.0-py3-none-any.whl"),
        ]
        sums = str(self.directory.resolve() / "SHA256SUMS")
        self.assertEqual(installed["artifacts"].split(), wheels)
        self.assertEqual(installed["checksums"], sums)
        self.assertEqual(
            installed["arguments"].split(),
            ["--artifact", wheels[0], "--artifact", wheels[1], "--checksums", sums],
        )

    def test_rejects_corrupt_download_and_changed_transferred_wheel(self):
        with self.assertRaisesRegex(qualify.QualifyError, "sha256"):
            self.prepare(fetch=lambda url: b"corrupt")
        prepared = self.prepare()
        wheel = self.directory / prepared["wheels"].split()[0]
        wheel.write_bytes(b"changed")
        with self.assertRaisesRegex(qualify.QualifyError, "sha256"):
            qualify.stack_install(self.directory, prepared["wheels"], True, PACKAGES)

    def test_rejects_wheels_that_do_not_match_requested_packages(self):
        with self.assertRaisesRegex(qualify.QualifyError, "No checksum-pinned"):
            self.prepare(packages="livingproof-worlds=2.6.0")
        prepared = self.prepare()
        with self.assertRaisesRegex(qualify.QualifyError, "plan requests"):
            qualify.stack_install(self.directory, prepared["wheels"], True, "livingproof-worlds=2.7.0")

    def test_candidate_and_verifier_overrides_keep_online_installation(self):
        for label, verifier in (("candidate", ""), ("baseline", "20.25.2")):
            with self.subTest(label=label, verifier=verifier):
                prepared = self.prepare(label=label, verifier=verifier)
                self.assertEqual(prepared, {"offline": "false", "packages": PACKAGES, "wheels": ""})
                installed = qualify.stack_install(self.directory, "", False, PACKAGES)
                self.assertEqual(installed, {"artifacts": "", "checksums": "", "arguments": PACKAGES})
        self.assertEqual(self.requested, [])
