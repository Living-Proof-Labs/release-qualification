# SPDX-License-Identifier: Apache-2.0
"""Run unittest suite and emit a JUnit XML report using the Python standard library."""

from __future__ import annotations

import argparse
import io
import sys
import time
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path


class _WritelnStream:
    def __init__(self, stream: io.TextIOBase) -> None:
        self._stream = stream

    def write(self, text: str) -> int:
        return self._stream.write(text)

    def writeln(self, text: str = "") -> None:
        self._stream.write(text + "\n")

    def flush(self) -> None:
        self._stream.flush()


class _JUnitResult(unittest.TextTestResult):
    def __init__(self, stream: io.TextIOBase, descriptions: bool, verbosity: int) -> None:
        super().__init__(_WritelnStream(stream), descriptions, verbosity)
        self._starts: dict[str, float] = {}
        self.cases: list[dict[str, str | float | None]] = []

    def startTest(self, test: unittest.TestCase) -> None:
        super().startTest(test)
        self._starts[test.id()] = time.monotonic()

    def _elapsed(self, test: unittest.TestCase) -> float:
        started = self._starts.pop(test.id(), time.monotonic())
        return max(0.0, time.monotonic() - started)

    @staticmethod
    def _split_id(test: unittest.TestCase) -> tuple[str, str]:
        full = test.id()
        if "." in full:
            cls, name = full.rsplit(".", 1)
            return cls, name
        return "unittest", full

    def addSuccess(self, test: unittest.TestCase) -> None:
        super().addSuccess(test)
        cls, name = self._split_id(test)
        self.cases.append(
            {
                "classname": cls,
                "name": name,
                "time": self._elapsed(test),
                "status": "passed",
                "message": None,
                "detail": None,
            }
        )

    def addFailure(self, test: unittest.TestCase, err) -> None:
        super().addFailure(test, err)
        cls, name = self._split_id(test)
        self.cases.append(
            {
                "classname": cls,
                "name": name,
                "time": self._elapsed(test),
                "status": "failure",
                "message": str(err[1]),
                "detail": self._exc_info_to_string(err, test),
            }
        )

    def addError(self, test: unittest.TestCase, err) -> None:
        super().addError(test, err)
        cls, name = self._split_id(test)
        self.cases.append(
            {
                "classname": cls,
                "name": name,
                "time": self._elapsed(test),
                "status": "error",
                "message": str(err[1]),
                "detail": self._exc_info_to_string(err, test),
            }
        )

    def addSkip(self, test: unittest.TestCase, reason: str) -> None:
        super().addSkip(test, reason)
        cls, name = self._split_id(test)
        self.cases.append(
            {
                "classname": cls,
                "name": name,
                "time": self._elapsed(test),
                "status": "skipped",
                "message": reason,
                "detail": None,
            }
        )

    def addExpectedFailure(self, test: unittest.TestCase, err) -> None:
        super().addExpectedFailure(test, err)
        cls, name = self._split_id(test)
        self.cases.append(
            {
                "classname": cls,
                "name": name,
                "time": self._elapsed(test),
                "status": "passed",
                "message": None,
                "detail": None,
            }
        )

    def addUnexpectedSuccess(self, test: unittest.TestCase) -> None:
        super().addUnexpectedSuccess(test)
        cls, name = self._split_id(test)
        self.cases.append(
            {
                "classname": cls,
                "name": name,
                "time": self._elapsed(test),
                "status": "failure",
                "message": "Unexpected success",
                "detail": "Test decorated with @expectedFailure unexpectedly passed.",
            }
        )

    def addSubTest(self, test: unittest.TestCase, subtest: unittest.TestCase, err) -> None:
        super().addSubTest(test, subtest, err)
        cls, name = self._split_id(subtest)
        if err is None:
            self.cases.append(
                {
                    "classname": cls,
                    "name": name,
                    "time": 0.0,
                    "status": "passed",
                    "message": None,
                    "detail": None,
                }
            )
            return
        status = "failure" if issubclass(err[0], test.failureException) else "error"
        self.cases.append(
            {
                "classname": cls,
                "name": name,
                "time": 0.0,
                "status": status,
                "message": str(err[1]),
                "detail": self._exc_info_to_string(err, subtest),
            }
        )


def write_junit_xml(path: Path, cases: list[dict[str, str | float | None]], total_time: float) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    failures = sum(1 for c in cases if c["status"] == "failure")
    errors = sum(1 for c in cases if c["status"] == "error")
    skipped = sum(1 for c in cases if c["status"] == "skipped")

    suites = ET.Element("testsuites")
    suite = ET.SubElement(
        suites,
        "testsuite",
        attrib={
            "name": "release-qualification",
            "tests": str(len(cases)),
            "failures": str(failures),
            "errors": str(errors),
            "skipped": str(skipped),
            "time": f"{total_time:.6f}",
        },
    )
    for case in cases:
        node = ET.SubElement(
            suite,
            "testcase",
            attrib={
                "classname": str(case["classname"]),
                "name": str(case["name"]),
                "time": f"{float(case['time'] or 0.0):.6f}",
            },
        )
        status = case["status"]
        if status == "failure":
            fail = ET.SubElement(node, "failure", attrib={"message": str(case["message"] or "")})
            fail.text = str(case["detail"] or "")
        elif status == "error":
            err = ET.SubElement(node, "error", attrib={"message": str(case["message"] or "")})
            err.text = str(case["detail"] or "")
        elif status == "skipped":
            ET.SubElement(node, "skipped", attrib={"message": str(case["message"] or "")})

    tree = ET.ElementTree(suites)
    ET.indent(tree, space="  ")
    tree.write(path, encoding="utf-8", xml_declaration=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run repository unit tests with optional JUnit XML output.")
    parser.add_argument("--junit-xml", type=Path, default=None, help="Output JUnit XML file path.")
    parser.add_argument("patterns", nargs="*", help="Optional test name substrings or modules.")
    args = parser.parse_args(argv)

    root = Path(__file__).resolve().parents[1]
    tests_dir = root / "tests"
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    loader = unittest.TestLoader()
    suite = loader.discover(start_dir=str(tests_dir), pattern="test_*.py", top_level_dir=str(tests_dir))

    if args.patterns:
        filtered = unittest.TestSuite()

        def _collect(item):
            if isinstance(item, unittest.TestSuite):
                for sub in item:
                    _collect(sub)
            elif any(p in item.id() for p in args.patterns):
                filtered.addTest(item)

        _collect(suite)
        suite = filtered

    stream = sys.stderr
    result = _JUnitResult(stream, descriptions=True, verbosity=2)
    started = time.monotonic()
    suite.run(result)
    total_time = max(0.0, time.monotonic() - started)
    result.printErrors()
    stream.write(
        f"\nRan {result.testsRun} test(s) in {total_time:.3f}s "
        f"(failures={len(result.failures)}, errors={len(result.errors)}, skipped={len(result.skipped)})\n"
    )

    if args.junit_xml is not None:
        write_junit_xml(args.junit_xml, result.cases, total_time)

    return 0 if result.wasSuccessful() and result.testsRun > 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
