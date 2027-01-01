# SPDX-License-Identifier: Apache-2.0
"""Plan qualification runs, overlay one candidate library and record the last passing set.

The Qualify workflow calls this tool; every comparison and decision lives here, with
tests, so the workflow only passes values. Commands:

  plan               print the matrix, observations, stack and candidate overlay as GitHub outputs
  resolve-config     materialize a packaged:<robot>/<scenario> config using installed package versions
  evidence           write one combination's evidence from its run.json
  check-observation  verify an observation run recorded PASS/FAIL with passing run integrity, or UNSUPPORTED with an unmet required precondition
  record             assemble the last passing set from a green baseline run's evidence
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import importlib.metadata
import json
import re
import sys
from pathlib import Path
from typing import Callable
from urllib.request import urlopen

MATRIX_PATH = "qualification/matrix.json"
CANDIDATE_PATH = "qualification/candidate.json"
LAST_PASSING_PATH = "qualification/last-passing.json"
CANDIDATE_FORMAT = "release-qualification-candidate/1"
EVIDENCE_FORMAT = "release-qualification-evidence/1"
RECORD_FORMAT = "release-qualification-last-passing/1"
VERIFIER_CONFIG_FORMAT = "livingproof-verifier-config/2.0.0"
PACKAGED_CONFIG_PREFIX = "packaged:"
PACKAGED_CONFIG_RE = re.compile(r"^packaged:([a-z][a-z0-9-]*)/([a-z][a-z0-9-]*)$")
ROBOT_ENTRY_POINT_GROUP = "livingproof.robots"
SIM_ENTRY_POINT_GROUP = "livingproof.sims"
CANDIDATE_KEYS = ("format", "package", "version", "wheel", "reason")
WHEEL_KEYS = ("filename", "sha256")
VERIFIER_PACKAGE = "livingproof-verifier"
NAME_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?$")
VERSION_RE = re.compile(r"^[0-9][0-9A-Za-z.!+_-]*$")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
COMMIT_RE = re.compile(r"^[0-9a-f]{40}$")
IMAGE_REF_RE = re.compile(r"^[^\s@]+@(sha256:[0-9a-f]{64})$")
GITHUB_RUN_URL_RE = re.compile(
    r"^https://github\.com/[^/\s?#]+/[^/\s?#]+/actions/runs/([0-9]+)\Z"
)
GITLAB_RUN_URL_RE = re.compile(
    r"^https://"
    r"(?P<host>[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?"
    r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?)*(?::[0-9]+)?)"
    r"/(?P<project>(?:(?!\.{1,2}(?:/|$)|-(?:/|$))[^/\s?#]+)"
    r"(?:/(?:(?!\.{1,2}(?:/|$)|-(?:/|$))[^/\s?#]+))+)"
    r"/-/(?P<kind>pipelines|jobs)/(?P<id>[0-9]+)\Z"
)


def parse_ci_run_url(url: str) -> tuple[str, str, str] | None:
    """Parse a supported GitHub Actions or GitLab CI run URL into (provider, host, run_id)."""
    gh_match = GITHUB_RUN_URL_RE.match(url)
    if gh_match:
        return ("github", "github.com", gh_match[1])
    gl_match = GITLAB_RUN_URL_RE.match(url)
    if gl_match:
        host = gl_match.group("host")
        if host.split(":", 1)[0].lower() == "github.com":
            return None
        return ("gitlab", host, gl_match.group("id"))
    return None
USES_RE = re.compile(r"^\s*(?:-\s*)?uses:\s*([^\s@#]+)@([0-9a-f]{40})\s+#\s*(v\d+\.\d+\.\d+)\s*$")
PYPI_RELEASE_URL = "https://pypi.org/pypi/{package}/{version}/json"


class QualifyError(ValueError):
    """An input the tool refuses, with a message that says what to change."""


def canonical_name(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def parse_spec(spec: str) -> tuple[str, str]:
    """Split an exact NAME=VERSION spec, the only form livingproof install takes."""
    name, equals, version = spec.partition("=")
    if not equals or not NAME_RE.match(name) or not VERSION_RE.match(version):
        raise QualifyError(
            f"Package spec {spec!r} must be NAME=VERSION with an exact version, "
            "for example livingproof-evaluator-run=3.1.14."
        )
    return name, version


def parse_packages(packages: str) -> list[str]:
    specs = packages.split()
    seen: set[str] = set()
    for spec in specs:
        name = canonical_name(parse_spec(spec)[0])
        if name in seen:
            raise QualifyError(f"Package {name} is named more than once in {packages!r}.")
        seen.add(name)
    return specs


def load_json(path: Path, what: str) -> object:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise QualifyError(f"Missing {what}: {path}.") from exc
    except OSError as exc:
        raise QualifyError(f"Could not read {what} {path}: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise QualifyError(f"{what} {path} is not valid JSON: {exc}") from exc


def load_combinations(root: Path) -> list[dict]:
    matrix = load_json(root / MATRIX_PATH, "qualification matrix")
    combinations = matrix.get("combinations") if isinstance(matrix, dict) else None
    if not isinstance(combinations, list) or not combinations:
        raise QualifyError(f"{MATRIX_PATH} lists no combinations; run task check for details.")
    return combinations


def load_observations(root: Path) -> list[dict]:
    matrix = load_json(root / MATRIX_PATH, "qualification matrix")
    if not isinstance(matrix, dict) or "observations" not in matrix:
        return []
    observations = matrix["observations"]
    if not isinstance(observations, list):
        raise QualifyError(f"{MATRIX_PATH} 'observations' must be a list; run task check for details.")
    return observations


def parse_packaged_config(config_ref: object) -> tuple[str, str] | None:
    """Parse a 'packaged:<robot>/<scenario>' config ref, or return None for a file path."""
    if not isinstance(config_ref, str) or not config_ref.startswith(PACKAGED_CONFIG_PREFIX):
        return None
    match = PACKAGED_CONFIG_RE.fullmatch(config_ref)
    if match is None:
        raise QualifyError(
            f"Packaged config ref {config_ref!r} must use the form "
            "'packaged:<robot>/<scenario>' with lowercase letters, digits, and hyphens "
            "(for example 'packaged:unitree-g1/walk-hallway')."
        )
    return match.group(1), match.group(2)


def load_evaluators(root: Path) -> list[str]:
    """Return the optional top-level evaluator package names declared in matrix.json."""
    matrix = load_json(root / MATRIX_PATH, "qualification matrix")
    if not isinstance(matrix, dict) or "evaluators" not in matrix:
        return []
    raw = matrix["evaluators"]
    if not isinstance(raw, list) or not raw:
        raise QualifyError(
            f"{MATRIX_PATH} 'evaluators' must be a non-empty list of distribution names "
            "(without versions)."
        )
    seen: set[str] = set()
    out: list[str] = []
    for item in raw:
        if not isinstance(item, str) or not NAME_RE.fullmatch(item):
            raise QualifyError(
                f"{MATRIX_PATH} 'evaluators' entries must be valid distribution names "
                f"(for example 'livingproof-evaluator-run'); found {item!r}."
            )
        canon = canonical_name(item)
        if canon in seen:
            raise QualifyError(f"{MATRIX_PATH} 'evaluators' repeats package {item!r}.")
        seen.add(canon)
        out.append(item)
    return out


def _robot_profile_id(dist: object) -> str | None:
    """Read a robot distribution's bundled robot.json id without importing its modules."""
    files = getattr(dist, "files", None) or ()
    candidates = sorted(
        (f for f in files if getattr(f, "name", None) == "robot.json"),
        key=lambda f: (len(f.parts), f.as_posix()),
    )
    for rel in candidates:
        try:
            path = Path(str(dist.locate_file(rel)))
            if not path.is_file():
                continue
            doc = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(doc, dict) and isinstance(doc.get("id"), str) and doc["id"]:
            return doc["id"]
    return None


def _entry_point_version(entry: object, label: str) -> str:
    dist = getattr(entry, "dist", None)
    version = getattr(dist, "version", None) if dist is not None else None
    if not isinstance(version, str) or not version.strip():
        raise QualifyError(f"{label} entry point {getattr(entry, 'name', '?')!r} has no installed distribution version.")
    return version


def _find_robot_entry_point(robot_id: str, entry_points_fn: Callable[..., object]) -> object:
    entries = list(entry_points_fn(group=ROBOT_ENTRY_POINT_GROUP))
    exact = [ep for ep in entries if ep.name == robot_id]
    if len(exact) == 1:
        return exact[0]
    if len(exact) > 1:
        raise QualifyError(f"Multiple {ROBOT_ENTRY_POINT_GROUP!r} entry points match {robot_id!r}.")
    by_profile = [
        ep for ep in entries if ep.dist is not None and _robot_profile_id(ep.dist) == robot_id
    ]
    if len(by_profile) == 1:
        return by_profile[0]
    if len(by_profile) > 1:
        raise QualifyError(
            f"Multiple {ROBOT_ENTRY_POINT_GROUP!r} distributions declare robot.json id {robot_id!r}."
        )
    available = sorted(ep.name for ep in entries)
    raise QualifyError(
        f"No installed {ROBOT_ENTRY_POINT_GROUP!r} entry point matches robot {robot_id!r}; "
        f"installed entry points: {available}."
    )


def _find_sim_entry_point(sim_id: str, entry_points_fn: Callable[..., object]) -> object:
    entries = [ep for ep in entry_points_fn(group=SIM_ENTRY_POINT_GROUP) if ep.name == sim_id]
    if len(entries) == 1:
        return entries[0]
    if len(entries) > 1:
        raise QualifyError(f"Multiple {SIM_ENTRY_POINT_GROUP!r} entry points match {sim_id!r}.")
    available = sorted(ep.name for ep in entry_points_fn(group=SIM_ENTRY_POINT_GROUP))
    raise QualifyError(
        f"No installed {SIM_ENTRY_POINT_GROUP!r} entry point matches simulator {sim_id!r}; "
        f"installed entry points: {available}."
    )


def _default_load_scenario(robot_ep_name: str, scenario_id: str) -> dict:
    try:
        from livingproof_robot import load_scenario_config
    except ImportError as exc:
        raise QualifyError(
            "Resolving packaged robot scenario configs requires 'livingproof-robot' to be installed; "
            "run 'tools/qualify.py resolve-config' inside the pinned runtime image."
        ) from exc
    try:
        return load_scenario_config(robot_ep_name, scenario_id)
    except LookupError as exc:
        raise QualifyError(str(exc)) from exc


def catalog_files(root: Path, combination: dict) -> dict[str, Path] | None:
    """Return the private scenario and world files a checked-in config delivers, if any."""
    config_ref = combination.get("config")
    if not isinstance(config_ref, str) or config_ref.startswith(PACKAGED_CONFIG_PREFIX):
        return None
    doc = load_json(root / config_ref, f"config {config_ref}")
    if not isinstance(doc, dict) or "catalog" not in doc:
        return None
    catalog = doc["catalog"]
    if not isinstance(catalog, dict) or set(catalog) != {"scenarios", "worlds"}:
        raise QualifyError(f"Config {config_ref} catalog must name 'scenarios' and 'worlds'.")
    found: dict[str, Path] = {}
    for kind, filename in (("scenarios", "parameters.json"), ("worlds", "world.json")):
        entries = catalog[kind]
        if not isinstance(entries, list) or len(entries) != 1 or not isinstance(entries[0], str):
            raise QualifyError(f"Config {config_ref} catalog.{kind} must list one repository file.")
        relative = Path(entries[0])
        path = (root / relative).resolve()
        if (relative.is_absolute() or not path.is_relative_to((root / "qualification").resolve())
                or path.name != filename or not path.is_file()):
            raise QualifyError(
                f"Config {config_ref} catalog.{kind} must name an existing {filename} under qualification/; "
                f"found {entries[0]!r}."
            )
        found[kind] = path
    return found


def select_config(root: Path, combination: dict, out: str) -> str:
    """Return the config path for a checked-in combination, giving the verifier absolute catalog paths."""
    root = root.resolve()
    config_ref = combination.get("config")
    if not isinstance(config_ref, str) or not config_ref:
        raise QualifyError("Combination must specify a non-empty 'config' value.")
    files = catalog_files(root, combination)
    if files is None:
        return config_ref
    doc = resolve_config(root, combination)
    doc["catalog"] = {kind: [str(path)] for kind, path in files.items()}
    target = Path(out)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    return str(target)


def check_catalog_evidence(root: Path, run_json: Path, run: dict, combination: dict) -> dict | None:
    """Confirm a private-catalog run recorded the delivered files and the scenario evaluator graded it."""
    files = catalog_files(root.resolve(), combination)
    if files is None:
        return None
    config = load_json(root / combination["config"], "combination config")
    trial = config["trial"]
    scenario_id, scenario_version = trial["scenario"].rsplit("@", 1)
    expected = {
        "scenarios": ("scenario", "parameters.json", scenario_id, scenario_version),
        "worlds": ("world", "world.json", trial["world"]["id"], trial["world"]["version"]),
    }
    recorded = {}
    for kind, (name, filename, ident, version) in expected.items():
        delivered = files[kind].read_bytes()
        digest = hashlib.sha256(delivered).hexdigest()
        copy_path = run_json.parent / name / filename
        try:
            actual = copy_path.read_bytes()
        except OSError as exc:
            raise QualifyError(f"Private catalog run has no recorded {name} copy {copy_path}: {exc}") from exc
        entry = run.get(name) if isinstance(run.get(name), dict) else {}
        if actual != delivered or (entry.get("id"), entry.get("version"), entry.get("sha256")) != (
                ident, version, digest):
            raise QualifyError(
                f"Private catalog run did not record the delivered {name} {ident}@{version} "
                f"(sha256 {digest}); run recorded {entry}."
            )
        recorded[name] = {"id": ident, "version": version, "sha256": digest}
    evaluators = run.get("evaluators") if isinstance(run.get("evaluators"), list) else []
    if not any(isinstance(e, dict) and e.get("id") == "livingproof-scenario"
               and e.get("verdict") == "PASS" for e in evaluators):
        raise QualifyError("Private catalog run was not graded PASS by livingproof-scenario.")
    return recorded


def world_override_files(root: Path, combination: dict) -> tuple[dict, Path]:
    """Validate a packaged combination's selected world and its scenario binding."""
    override = combination.get("world_override")
    if not isinstance(override, dict) or set(override) != {"id", "version", "scenario"} or not all(
        isinstance(override[key], str) and override[key].strip() for key in override
    ):
        raise QualifyError("world_override must contain non-empty string fields id, version and scenario.")
    relative = Path(override["scenario"])
    path = (root / relative).resolve()
    if (relative.is_absolute() or not path.is_relative_to((root / "qualification").resolve())
            or path.name != "parameters.json" or not path.is_file()):
        raise QualifyError(
            f"world_override scenario must name an existing parameters.json under qualification/; "
            f"found {override['scenario']!r}."
        )
    doc = load_json(path, "world override scenario")
    if not isinstance(doc, dict):
        raise QualifyError(f"{override['scenario']} must contain a JSON object.")
    scenario = doc.get("scenario")
    if not isinstance(scenario, dict) or scenario.get("id") != combination.get("scenario"):
        raise QualifyError(f"{override['scenario']} does not describe scenario {combination.get('scenario')!r}.")
    if doc.get("world") != {"id": override["id"], "content_version": override["version"]}:
        raise QualifyError(f"{override['scenario']} must be bound to world {override['id']}@{override['version']}.")
    return {"id": override["id"], "version": override["version"]}, path


def apply_world_override(root: Path, combination: dict, doc: dict) -> dict:
    """Select another installed world version while keeping the packaged robot trial."""
    if "world_override" not in combination:
        return doc
    world, path = world_override_files(root, combination)
    trial = doc.get("trial")
    current = trial.get("world") if isinstance(trial, dict) else None
    if not isinstance(current, dict) or current.get("id") != world["id"]:
        raise QualifyError(
            f"{combination.get('id')}: world_override {world['id']!r} must select another version of the packaged world."
        )
    scenario = load_json(path, "world override scenario")["scenario"]
    ref = f"{scenario.get('id')}@{scenario.get('revision')}"
    if trial.get("scenario") != ref:
        raise QualifyError(
            f"{combination.get('id')}: world_override scenario {ref} does not match packaged {trial.get('scenario')}."
        )
    if "catalog" in doc:
        raise QualifyError(f"{combination.get('id')}: packaged config already defines a catalog.")
    trial["world"] = world
    doc["catalog"] = {"scenarios": [{"path": str(path), "override": True}]}
    return doc


def resolve_config(
    root: Path,
    combination: dict,
    *,
    entry_points_fn: Callable[..., object] | None = None,
    load_scenario_fn: Callable[[str, str], dict] | None = None,
    dist_version_fn: Callable[[str], str] | None = None,
) -> dict:
    """Resolve a matrix entry and apply any world override declared for it."""
    doc = _resolve_config(
        root,
        combination,
        entry_points_fn=entry_points_fn,
        load_scenario_fn=load_scenario_fn,
        dist_version_fn=dist_version_fn,
    )
    return apply_world_override(root, combination, doc)


def _resolve_config(
    root: Path,
    combination: dict,
    *,
    entry_points_fn: Callable[..., object] | None = None,
    load_scenario_fn: Callable[[str, str], dict] | None = None,
    dist_version_fn: Callable[[str], str] | None = None,
) -> dict:
    """Return a complete verifier config for a matrix entry (file or packaged:<robot>/<scenario>)."""
    config_ref = combination.get("config")
    if not isinstance(config_ref, str) or not config_ref.strip():
        raise QualifyError("Combination must specify a non-empty 'config' value.")
    parsed = parse_packaged_config(config_ref)
    if parsed is None:
        config_path = root / config_ref
        if not config_path.is_file():
            raise QualifyError(f"Missing config file: {config_ref}.")
        doc = load_json(config_path, f"config {config_ref}")
        if not isinstance(doc, dict):
            raise QualifyError(f"Config {config_ref} must be a JSON object.")
        return doc

    cfg_robot, cfg_scenario = parsed
    combo_id = combination.get("id")
    combo_robot = combination.get("robot")
    combo_sim = combination.get("sim")
    combo_scenario = combination.get("scenario")
    if not isinstance(combo_id, str) or not combo_id.strip():
        raise QualifyError("Matrix entry must specify a non-empty 'id'.")
    if cfg_robot != combo_robot:
        raise QualifyError(
            f"Packaged config ref {config_ref!r} names robot {cfg_robot!r}, "
            f"but matrix entry {combo_id!r} sets robot {combo_robot!r}."
        )
    if combo_scenario == "none" or cfg_scenario != combo_scenario:
        raise QualifyError(
            f"Packaged config ref {config_ref!r} names scenario {cfg_scenario!r}, "
            f"but matrix entry {combo_id!r} sets scenario {combo_scenario!r}."
        )
    if not isinstance(combo_sim, str) or not combo_sim.strip():
        raise QualifyError(f"Matrix entry {combo_id!r} must specify a non-empty 'sim'.")

    ep_fn = entry_points_fn or importlib.metadata.entry_points
    scen_fn = load_scenario_fn or _default_load_scenario
    ver_fn = dist_version_fn or importlib.metadata.version

    robot_ep = _find_robot_entry_point(cfg_robot, ep_fn)
    robot_version = _entry_point_version(robot_ep, "Robot")
    sim_ep = _find_sim_entry_point(combo_sim, ep_fn)
    sim_version = _entry_point_version(sim_ep, "Simulator")

    raw_doc = scen_fn(robot_ep.name, cfg_scenario)
    if not isinstance(raw_doc, dict):
        raise QualifyError(f"Packaged config {config_ref!r} must decode to a JSON object.")
    doc = copy.deepcopy(raw_doc)
    if doc.get("format") != VERIFIER_CONFIG_FORMAT:
        raise QualifyError(
            f"Packaged config {config_ref!r} must use format {VERIFIER_CONFIG_FORMAT!r}; "
            f"found {doc.get('format')!r}."
        )
    trial = doc.get("trial")
    if not isinstance(trial, dict):
        raise QualifyError(f"Packaged config {config_ref!r} must contain a 'trial' object.")
    if "name" in trial and trial["name"] != combo_id:
        # Packaged robot configs currently bake "-mujoco-<scenario>" into trial.name;
        # rewrite only when resolving that exact same slice for another simulator.
        sim_suffix = f"-{combo_sim}-{cfg_scenario}"
        same_slice_other_sim = (
            combo_sim != "mujoco"
            and combo_id.endswith(sim_suffix)
            and trial["name"] == f"{combo_id[: -len(sim_suffix)]}-mujoco-{cfg_scenario}"
        )
        if not same_slice_other_sim:
            raise QualifyError(
                f"Packaged config {config_ref!r} sets trial.name {trial['name']!r}, "
                f"expected {combo_id!r}."
            )
        trial["name"] = combo_id
    scenario_ref = trial.get("scenario")
    if (
        not isinstance(scenario_ref, str)
        or scenario_ref.count("@") != 1
        or scenario_ref.split("@")[0] != cfg_scenario
        or not scenario_ref.split("@")[1].strip()
    ):
        raise QualifyError(
            f"Packaged config {config_ref!r} trial.scenario must be '{cfg_scenario}@<version>'; "
            f"found {scenario_ref!r}."
        )

    expected_robot = f"{cfg_robot}@{robot_version}"
    if "robot" in trial and trial["robot"] != expected_robot:
        raise QualifyError(
            f"Packaged config {config_ref!r} sets trial.robot {trial['robot']!r}, "
            f"which conflicts with installed {expected_robot!r}."
        )
    trial["robot"] = expected_robot

    expected_sim = f"{combo_sim}@{sim_version}"
    if "sim" in trial and trial["sim"] != expected_sim:
        raise QualifyError(
            f"Packaged config {config_ref!r} sets trial.sim {trial['sim']!r}, "
            f"which conflicts with installed {expected_sim!r}."
        )
    trial["sim"] = expected_sim

    if "evaluators" not in doc:
        eval_pkgs = load_evaluators(root)
        if not eval_pkgs:
            raise QualifyError(
                f"Packaged config {config_ref!r} omits 'evaluators' and {MATRIX_PATH} declares "
                "no top-level 'evaluators' package list."
            )
        evaluators: list[dict[str, str]] = []
        for pkg in eval_pkgs:
            try:
                version = ver_fn(pkg)
            except importlib.metadata.PackageNotFoundError as exc:
                raise QualifyError(
                    f"Evaluator package {pkg!r} listed in {MATRIX_PATH} is not installed in the runtime image."
                ) from exc
            if not isinstance(version, str) or not version.strip():
                raise QualifyError(f"Evaluator package {pkg!r} has no valid installed version.")
            evaluators.append({"package": pkg, "version": version})
        doc["evaluators"] = evaluators
    else:
        existing = doc["evaluators"]
        if not isinstance(existing, list) or not existing:
            raise QualifyError(f"Packaged config {config_ref!r} 'evaluators' must be a non-empty list.")
        seen_evals: set[str] = set()
        for ev in existing:
            if (
                not isinstance(ev, dict)
                or not isinstance(ev.get("package"), str)
                or not ev["package"].strip()
                or not isinstance(ev.get("version"), str)
                or not ev["version"].strip()
            ):
                raise QualifyError(
                    f"Packaged config {config_ref!r} must name each evaluator by package and exact version."
                )
            canon = canonical_name(ev["package"])
            if canon in seen_evals:
                raise QualifyError(
                    f"Packaged config {config_ref!r} repeats evaluator package {ev['package']!r}."
                )
            seen_evals.add(canon)
            try:
                installed = ver_fn(ev["package"])
            except importlib.metadata.PackageNotFoundError as exc:
                raise QualifyError(
                    f"Evaluator package {ev['package']!r} in {config_ref!r} is not installed."
                ) from exc
            if installed != ev["version"]:
                raise QualifyError(
                    f"Packaged config {config_ref!r} pins {ev['package']}=={ev['version']}, "
                    f"but {installed} is installed."
                )
    return doc


# Candidate overlay -----------------------------------------------------------


def validate_candidate(candidate: object) -> list[str]:
    """Return the problems with a candidate document (empty means valid)."""
    where = CANDIDATE_PATH
    if isinstance(candidate, list) or (isinstance(candidate, dict) and "packages" in candidate):
        return [f"{where} names more than one library; a run overlays exactly one candidate."]
    if not isinstance(candidate, dict):
        return [f"{where} must be a JSON object."]
    errors: list[str] = []
    if candidate.get("format") != CANDIDATE_FORMAT:
        errors.append(f"{where} must set format {CANDIDATE_FORMAT!r}.")
    extra = sorted(set(candidate) - set(CANDIDATE_KEYS))
    if extra:
        errors.append(f"{where} has unknown field(s) {extra}; allowed: {list(CANDIDATE_KEYS)}.")
    package = candidate.get("package")
    version = candidate.get("version")
    if not isinstance(package, str) or not NAME_RE.match(package):
        errors.append(f"{where} package must be a distribution name, for example livingproof-evaluator-run.")
    if not isinstance(version, str) or not VERSION_RE.match(version):
        errors.append(f"{where} version must be one exact released version without a 'v' prefix, for example 3.2.0.")
    reason = candidate.get("reason")
    if not isinstance(reason, str) or not reason.strip():
        errors.append(f"{where} reason must say why this candidate is being qualified.")
    wheel = candidate.get("wheel")
    if not isinstance(wheel, dict) or sorted(wheel) != sorted(WHEEL_KEYS):
        errors.append(f"{where} wheel must be an object with exactly {list(WHEEL_KEYS)}.")
        return errors
    filename = wheel.get("filename")
    if not isinstance(wheel.get("sha256"), str) or not SHA256_RE.match(wheel["sha256"]):
        errors.append(f"{where} wheel.sha256 must be the 64-character lowercase SHA-256 PyPI lists for the wheel.")
    parts = filename[:-4].split("-") if isinstance(filename, str) and filename.endswith(".whl") else []
    if len(parts) not in (5, 6):
        errors.append(f"{where} wheel.filename {filename!r} must be a wheel file name, NAME-VERSION-PY-ABI-PLATFORM.whl.")
    elif isinstance(package, str) and isinstance(version, str):
        if canonical_name(parts[0]) != canonical_name(package) or parts[1] != version:
            errors.append(f"{where} wheel.filename {filename!r} is not {package} {version}.")
    return errors


def read_candidate(root: Path) -> dict | None:
    path = root / CANDIDATE_PATH
    if not path.exists():
        return None
    candidate = load_json(path, "candidate overlay")
    errors = validate_candidate(candidate)
    if errors:
        raise QualifyError(" ".join(errors))
    return candidate  # type: ignore[return-value]


def candidate_allowed(event_name: str) -> bool:
    """A candidate overlay runs only on a pull request, never as the baseline."""
    return event_name == "pull_request"


def overlay(verifier_version: str, packages: str, candidate: dict | None) -> tuple[str, list[str]]:
    """Return the verifier version and package specs with the candidate overlaid."""
    specs = parse_packages(packages)
    if verifier_version and not VERSION_RE.match(verifier_version):
        raise QualifyError(f"Verifier version {verifier_version!r} must be one exact version.")
    if candidate is None:
        return verifier_version, specs
    name = canonical_name(candidate["package"])
    version = candidate["version"]
    if name == VERIFIER_PACKAGE:
        if version == verifier_version:
            raise QualifyError(f"Candidate {name}={version} is already the baseline verifier version.")
        return version, specs
    out: list[str] = []
    replaced = False
    for spec in specs:
        spec_name, spec_version = parse_spec(spec)
        if canonical_name(spec_name) == name:
            if spec_version == version:
                raise QualifyError(f"Candidate {name}={version} is already in the baseline packages.")
            out.append(f"{candidate['package']}={version}")
            replaced = True
        else:
            out.append(spec)
    if not replaced:
        out.append(f"{candidate['package']}={version}")
    return verifier_version, out


def verify_candidate_on_pypi(candidate: dict, fetch: Callable[[str], bytes]) -> None:
    """Check that PyPI serves the candidate wheel with the recorded SHA-256."""
    url = PYPI_RELEASE_URL.format(package=candidate["package"], version=candidate["version"])
    try:
        release = json.loads(fetch(url))
    except Exception as exc:  # noqa: BLE001 - any fetch failure means unverified
        raise QualifyError(
            f"Could not read {candidate['package']} {candidate['version']} from PyPI ({url}): {exc}. "
            "livingproof install only installs released PyPI wheels; publish the candidate first."
        ) from exc
    wheel = candidate["wheel"]
    for item in release.get("urls", []):
        if item.get("filename") != wheel["filename"]:
            continue
        if item.get("yanked"):
            raise QualifyError(f"PyPI marks {wheel['filename']} as yanked; choose another candidate.")
        listed = (item.get("digests") or {}).get("sha256")
        if listed != wheel["sha256"]:
            raise QualifyError(
                f"PyPI lists sha256 {listed} for {wheel['filename']}, but {CANDIDATE_PATH} records {wheel['sha256']}."
            )
        return
    names = sorted(item.get("filename", "?") for item in release.get("urls", []))
    raise QualifyError(f"PyPI has no file {wheel['filename']} for this release; it has {names}.")


def _fetch(url: str) -> bytes:
    with urlopen(url, timeout=30) as response:  # noqa: S310 - fixed https PyPI URL
        return response.read()


def prepare_stack(
    packages: str,
    label: str,
    verifier_version: str,
    releases: list[str],
    directory: Path,
    fetch: Callable[[str], bytes] = _fetch,
) -> dict[str, str]:
    """Download checksum-pinned release wheels so baseline runs do not depend on PyPI index timing.

    Each release is NAME=VERSION,OWNER/REPO,TAG,WHEEL,SHA256. Candidate runs and
    verifier overrides use the existing PyPI installation, because livingproof
    install cannot mix online packages with local wheels.
    """
    specs = parse_packages(packages)
    online = {"offline": "false", "packages": " ".join(specs), "wheels": ""}
    if not specs or label != "baseline" or verifier_version:
        return online

    available: dict[str, tuple[str, str, str, str]] = {}
    for release in releases:
        parts = release.split(",")
        if len(parts) != 5:
            raise QualifyError(f"Release wheel {release!r} must be NAME=VERSION,OWNER/REPO,TAG,WHEEL,SHA256.")
        spec, repo, tag, wheel, digest = parts
        parse_spec(spec)
        if (not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo)
                or not re.fullmatch(r"[A-Za-z0-9_.+-]+", tag)
                or not re.fullmatch(r"[A-Za-z0-9_.+-]+\.whl", wheel)
                or not SHA256_RE.fullmatch(digest)):
            raise QualifyError(f"Invalid release wheel {release!r}.")
        if spec in available:
            raise QualifyError(f"Release wheel for {spec} is listed more than once.")
        available[spec] = (repo, tag, wheel, digest)

    missing = [spec for spec in specs if spec not in available]
    if missing:
        raise QualifyError(f"No checksum-pinned GitHub release wheel for {', '.join(missing)}.")

    directory.mkdir(parents=True, exist_ok=True)
    wheels: list[str] = []
    checksums: list[str] = []
    for spec in specs:
        repo, tag, wheel, digest = available[spec]
        url = f"https://github.com/{repo}/releases/download/{tag}/{wheel}"
        try:
            data = fetch(url)
        except Exception as exc:  # noqa: BLE001 - report any download failure
            raise QualifyError(f"Could not download {url}: {exc}.") from exc
        actual = hashlib.sha256(data).hexdigest()
        if actual != digest:
            raise QualifyError(f"{wheel} has sha256 {actual}, expected {digest}.")
        path = directory / wheel
        path.write_bytes(data)
        path.chmod(0o644)
        wheels.append(wheel)
        checksums.append(f"{digest}  {wheel}\n")
    directory.chmod(0o755)
    sums = directory / "SHA256SUMS"
    sums.write_text("".join(checksums), encoding="utf-8")
    sums.chmod(0o644)
    return {"offline": "true", "packages": "", "wheels": " ".join(wheels)}


def stack_install(directory: Path, wheels: str, offline: bool, packages: str) -> dict[str, str]:
    """Return verified local installation inputs, or the original online packages."""
    if not offline:
        return {"artifacts": "", "checksums": "", "arguments": " ".join(parse_packages(packages))}
    directory = directory.resolve()
    sums = directory / "SHA256SUMS"
    try:
        lines = sums.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        raise QualifyError(f"Could not read {sums}: {exc}.") from exc
    expected: dict[str, str] = {}
    for line in lines:
        digest, _, name = line.partition("  ")
        if not SHA256_RE.fullmatch(digest) or not name:
            raise QualifyError(f"Malformed checksum entry in {sums}.")
        expected[name] = digest
    names = wheels.split()
    if not names or len(set(names)) != len(names) or set(names) != set(expected):
        raise QualifyError(f"{sums} does not list exactly the planned stack wheels.")
    paths: list[str] = []
    installed: list[str] = []
    for name in names:
        if Path(name).name != name or not name.endswith(".whl"):
            raise QualifyError(f"Invalid stack wheel name {name!r}.")
        path = directory / name
        try:
            actual = hashlib.sha256(path.read_bytes()).hexdigest()
        except OSError as exc:
            raise QualifyError(f"Could not read {path}: {exc}.") from exc
        if actual != expected[name]:
            raise QualifyError(f"{name} has sha256 {actual}, expected {expected[name]}.")
        parts = name.split("-")
        installed.append(f"{canonical_name(parts[0])}={parts[1]}")
        paths.append(str(path))
    requested = [
        f"{canonical_name(parse_spec(spec)[0])}={parse_spec(spec)[1]}"
        for spec in parse_packages(packages)
    ]
    if sorted(installed) != sorted(requested):
        raise QualifyError(f"Stack wheels provide {installed}, but the plan requests {requested}.")
    args: list[str] = []
    for path in paths:
        args.extend(["--artifact", path])
    args.extend(["--checksums", str(sums)])
    return {"artifacts": " ".join(paths), "checksums": str(sums), "arguments": " ".join(args)}


GAZEBO_SIM = "gazebo"


def split_observations(observations: list[dict], *, sim: str = GAZEBO_SIM) -> tuple[list[dict], list[dict]]:
    """Partition observations into default-runtime entries and entries for a dedicated simulator runtime."""
    default_obs = [obs for obs in observations if obs.get("sim") != sim]
    matched_obs = [obs for obs in observations if obs.get("sim") == sim]
    return default_obs, matched_obs


def plan(root: Path, event_name: str, verifier_version: str, packages: str,
         fetch: Callable[[str], bytes] = _fetch) -> dict[str, str]:
    """Return the GitHub outputs for one Qualify run."""
    combinations = load_combinations(root)
    observations = load_observations(root)
    default_observations, gazebo_observations = split_observations(observations)
    candidate = read_candidate(root)
    if candidate is not None and not candidate_allowed(event_name):
        raise QualifyError(
            f"{CANDIDATE_PATH} is present on a {event_name or 'unknown'} run. A candidate overlay runs only "
            "on a pull request and never as the baseline; remove the file to qualify the baseline."
        )
    if candidate is not None:
        verify_candidate_on_pypi(candidate, fetch)
    version, specs = overlay(verifier_version, packages, candidate)
    return {
        "combinations": json.dumps(combinations, separators=(",", ":")),
        "observations": json.dumps(default_observations, separators=(",", ":")),
        "gazebo-observations": json.dumps(gazebo_observations, separators=(",", ":")),
        "label": "candidate" if candidate else "baseline",
        "candidate": f"{candidate['package']}={candidate['version']}" if candidate else "",
        "candidate-wheel": (
            f"{candidate['wheel']['filename']}@sha256:{candidate['wheel']['sha256']}" if candidate else ""
        ),
        "verifier-version": version,
        "packages": " ".join(specs),
    }


# Evidence and the last passing set ------------------------------------------

VALID_LANES = ("baseline", "observation")
VALID_OBSERVATION_VERDICTS = ("PASS", "FAIL")
DEFAULT_INTEGRITY_EVALUATOR = "livingproof-run-integrity"


def _require(doc: dict, path: str) -> object:
    value: object = doc
    for key in path.split("."):
        if not isinstance(value, dict) or key not in value:
            raise QualifyError(f"run.json has no {path}; is it a livingproof-verifier run?")
        value = value[key]
    return value


def _require_nonempty_str(doc: dict, path: str) -> str:
    value = _require(doc, path)
    if not isinstance(value, str) or not value.strip():
        raise QualifyError(f"run.json {path} must be a non-empty string.")
    return value


def _check_digest_ref(doc: dict, field: str, expected_id: str, expected_version: str | None) -> None:
    item = doc.get(field)
    if not isinstance(item, dict):
        raise QualifyError(f"run.json has no {field} object matching {expected_id!r}.")
    if item.get("id") != expected_id:
        raise QualifyError(f"run.json {field}.id is {item.get('id')!r}, expected {expected_id!r}.")
    version = item.get("version")
    if not isinstance(version, str) or not version.strip():
        raise QualifyError(f"run.json {field}.version must be a non-empty string.")
    if expected_version is not None and version != expected_version:
        raise QualifyError(
            f"run.json {field}.version is {version!r}, expected {expected_version!r}."
        )
    digest = item.get("sha256")
    if not isinstance(digest, str) or not SHA256_RE.match(digest):
        raise QualifyError(f"run.json {field}.sha256 must be a 64-character lowercase hex digest.")


UNSUPPORTED_VERDICT = "UNSUPPORTED"


def _unmet_required_preconditions(run: dict) -> list[dict]:
    """Validate run.json preconditions and return required entries whose met is False."""
    raw = run.get("preconditions")
    if not isinstance(raw, list):
        raise QualifyError(
            "Observation verdict 'UNSUPPORTED' requires a run.json 'preconditions' list naming "
            "at least one unmet required precondition."
        )
    unmet: list[dict] = []
    for item in raw:
        if not isinstance(item, dict):
            raise QualifyError("run.json preconditions entries must be JSON objects.")
        name = item.get("name")
        if not isinstance(name, str) or not name.strip():
            raise QualifyError("run.json preconditions entries must have a non-empty 'name'.")
        met = item.get("met")
        if not isinstance(met, bool):
            raise QualifyError(f"run.json precondition {name!r} 'met' must be a boolean.")
        required = item.get("required", True)
        if not isinstance(required, bool):
            raise QualifyError(f"run.json precondition {name!r} 'required' must be a boolean.")
        if "detail" in item and (not isinstance(item["detail"], str) or not item["detail"].strip()):
            raise QualifyError(f"run.json precondition {name!r} 'detail' must be a non-empty string.")
        if required and met is False:
            entry: dict = {"name": name, "met": False}
            if "detail" in item:
                entry["detail"] = item["detail"]
            unmet.append(entry)
    if not unmet:
        raise QualifyError(
            "Observation verdict 'UNSUPPORTED' requires at least one unmet required precondition "
            "(met: false, required omitted or true)."
        )
    return unmet


def check_observation(
    root: Path,
    run: object,
    combination: dict,
    integrity_evaluator: str = DEFAULT_INTEGRITY_EVALUATOR,
    config_file: Path | None = None,
) -> dict:
    """Confirm an observation run recorded PASS/FAIL with passing integrity, or UNSUPPORTED with an unmet precondition."""
    if not isinstance(run, dict):
        raise QualifyError("run.json must be a JSON object.")
    run_id = _require_nonempty_str(run, "id")
    verdict = run.get("verdict")
    allowed = (*VALID_OBSERVATION_VERDICTS, UNSUPPORTED_VERDICT)
    if verdict not in allowed:
        raise QualifyError(
            f"Observation verdict is {verdict!r}; expected one of {list(allowed)} "
            "(missing, INCONCLUSIVE, or errored results stay distinct from measured PASS/FAIL "
            "verdicts or pre-trial UNSUPPORTED results)."
        )
    _require_nonempty_str(run, "provenance.verifier_version")
    commit = _require_nonempty_str(run, "provenance.commit")
    if not COMMIT_RE.match(commit):
        raise QualifyError(f"run.json provenance.commit {commit!r} must be a 40-character lowercase hex commit.")
    run_url = _require_nonempty_str(run, "provenance.ci_run_url")
    if parse_ci_run_url(run_url) is None:
        raise QualifyError(
            f"run.json provenance.ci_run_url {run_url!r} must be a GitHub Actions run URL "
            "or a GitLab CI pipeline or job URL."
        )
    _require_nonempty_str(run, "provenance.image.ref")
    image_digest = _require_nonempty_str(run, "provenance.image.digest")
    if not re.match(r"^sha256:[0-9a-f]{64}$", image_digest):
        raise QualifyError(
            f"run.json provenance.image.digest {image_digest!r} must be a sha256:<64 hex> digest."
        )

    if config_file is not None:
        if not config_file.is_file():
            raise QualifyError(f"Missing observation config: {config_file}.")
        config = load_json(config_file, f"observation config {config_file}")
        if not isinstance(config, dict):
            raise QualifyError(f"Observation config {config_file} must be a JSON object.")
        trial = config.get("trial")
        if not isinstance(trial, dict):
            raise QualifyError(f"Observation config {config_file} must contain a 'trial' object.")
        combo_id = combination.get("id")
        if "name" in trial and combo_id is not None and trial.get("name") != combo_id:
            raise QualifyError(
                f"Observation config {config_file} trial.name is {trial.get('name')!r}, expected {combo_id!r}."
            )
        for field in ("robot", "sim"):
            expected_id = combination.get(field)
            actual = trial.get(field)
            if isinstance(expected_id, str) and expected_id:
                actual_id = actual.split("@", 1)[0] if isinstance(actual, str) and actual.count("@") == 1 else None
                if actual_id != expected_id:
                    raise QualifyError(
                        f"Observation config {config_file} trial.{field} is {actual!r}, expected '{expected_id}@<version>'."
                    )
    else:
        config_rel = combination.get("config")
        if not isinstance(config_rel, str) or not config_rel.strip():
            raise QualifyError("Observation combination must specify a non-empty 'config' path.")
        if parse_packaged_config(config_rel) is not None:
            raise QualifyError(
                f"Observation config {config_rel!r} is a packaged robot scenario ref; "
                "pass --config-file with the JSON written by 'tools/qualify.py resolve-config'."
            )
        config_path = root / config_rel
        if not config_path.is_file():
            raise QualifyError(f"Missing observation config: {config_rel}.")
        config = load_json(config_path, f"observation config {config_rel}")
        if not isinstance(config, dict):
            raise QualifyError(f"Observation config {config_rel} must be a JSON object.")
        trial = config.get("trial") if isinstance(config.get("trial"), dict) else {}
    scenario_ref = trial.get("scenario")
    if isinstance(scenario_ref, str) and scenario_ref.count("@") == 1:
        scen_id, scen_ver = scenario_ref.split("@")
        _check_digest_ref(run, "scenario", scen_id, scen_ver)
    elif isinstance(combination.get("scenario"), str) and combination["scenario"] != "none":
        _check_digest_ref(run, "scenario", combination["scenario"], None)
    world_ref = trial.get("world")
    if isinstance(world_ref, dict) and isinstance(world_ref.get("id"), str):
        _check_digest_ref(run, "world", world_ref["id"], world_ref.get("version"))

    evaluators = run.get("evaluators")
    if verdict == UNSUPPORTED_VERDICT:
        if not isinstance(evaluators, list) or evaluators:
            raise QualifyError(
                "Observation verdict 'UNSUPPORTED' must record no evaluator results (evaluators: [])."
            )
        unmet = _unmet_required_preconditions(run)
        return {
            "id": run_id,
            "verdict": UNSUPPORTED_VERDICT,
            "integrity_verdict": None,
            "evaluators": [],
            "preconditions": unmet,
        }

    if not isinstance(evaluators, list) or not evaluators:
        raise QualifyError("run.json must record at least one evaluator result.")
    parsed: list[dict] = []
    by_id: dict[str, dict] = {}
    for ev in evaluators:
        if not isinstance(ev, dict) or not isinstance(ev.get("id"), str) or not ev["id"].strip():
            raise QualifyError("run.json evaluator entries must be objects with a non-empty id.")
        if ev["id"] in by_id:
            raise QualifyError(f"run.json repeats evaluator id {ev['id']!r}.")
        ev_version = ev.get("version")
        if not isinstance(ev_version, str) or not ev_version.strip():
            raise QualifyError(f"Evaluator {ev['id']!r} must record a non-empty version.")
        ev_participation = ev.get("participation")
        ev_verdict = ev.get("verdict")
        if ev_participation == "advisory":
            if ev_verdict is not None:
                raise QualifyError(
                    f"Advisory evaluator {ev['id']!r} recorded verdict {ev_verdict!r}; expected None."
                )
            summary = {
                "id": ev["id"],
                "version": ev_version,
                "participation": "advisory",
                "verdict": None,
            }
        else:
            if ev_verdict not in VALID_OBSERVATION_VERDICTS:
                raise QualifyError(
                    f"Evaluator {ev['id']!r} recorded verdict {ev_verdict!r}; expected one of "
                    f"{list(VALID_OBSERVATION_VERDICTS)}."
                )
            summary = {"id": ev["id"], "version": ev_version, "verdict": ev_verdict}
        parsed.append(summary)
        by_id[ev["id"]] = summary

    integrity = by_id.get(integrity_evaluator)
    if integrity is None or integrity["verdict"] != "PASS":
        found = integrity["verdict"] if integrity is not None else "missing"
        raise QualifyError(
            f"Integrity evaluator {integrity_evaluator!r} must report PASS for an observation to count "
            f"as valid evidence; found {found!r}."
        )
    graded = [ev for ev in parsed if ev.get("participation") != "advisory"]
    others = [ev for ev in graded if ev["id"] != integrity_evaluator]
    if not others:
        raise QualifyError(
            f"run.json recorded only {integrity_evaluator!r}; at least one other evaluator verdict is required."
        )
    expected_verdict = "FAIL" if any(ev["verdict"] == "FAIL" for ev in graded) else "PASS"
    if verdict != expected_verdict:
        raise QualifyError(
            f"Top-level verdict {verdict!r} is inconsistent with evaluator verdicts (expected {expected_verdict!r})."
        )
    return {
        "id": run_id,
        "verdict": verdict,
        "integrity_verdict": integrity["verdict"],
        "evaluators": parsed,
    }


def build_evidence(run: dict, combination: dict, label: str, candidate: str, candidate_wheel: str,
                   verifier_version: str, packages: str, lane: str = "baseline") -> dict:
    """Describe one combination's run, as the record command reads it."""
    if label not in ("baseline", "candidate"):
        raise QualifyError(f"Label {label!r} must be 'baseline' or 'candidate'.")
    if lane not in VALID_LANES:
        raise QualifyError(f"Lane {lane!r} must be one of {list(VALID_LANES)}.")
    if lane == "observation" and label != "baseline":
        raise QualifyError("Observation-lane evidence is recorded for baseline runs only.")
    if (label == "candidate") != bool(candidate):
        raise QualifyError("A candidate label needs the candidate spec, and a baseline label must not have one.")
    ci_run_url = _require_nonempty_str(run, "provenance.ci_run_url")
    if parse_ci_run_url(ci_run_url) is None:
        raise QualifyError(
            f"run.json provenance.ci_run_url {ci_run_url!r} must be a GitHub Actions run URL "
            "or a GitLab CI pipeline or job URL."
        )
    evaluators = run.get("evaluators") if isinstance(run.get("evaluators"), list) else []
    return {
        "format": EVIDENCE_FORMAT,
        "lane": lane,
        "combination": {key: combination.get(key) for key in ("id", "robot", "sim", "scenario", "config")},
        "label": label,
        "candidate": {"spec": candidate, "wheel": candidate_wheel} if candidate else None,
        "requested": {"verifier_version": verifier_version, "packages": parse_packages(packages)},
        "run": {
            "id": _require(run, "id"),
            "verdict": _require(run, "verdict"),
            "verifier_version": _require(run, "provenance.verifier_version"),
            "config_sha256": run.get("provenance", {}).get("config_sha256"),
            "commit": _require(run, "provenance.commit"),
            "ci_run_url": ci_run_url,
            "image": {
                "ref": _require(run, "provenance.image.ref"),
                "digest": _require(run, "provenance.image.digest"),
            },
            "simulator_version": (run.get("provenance", {}).get("simulator") or {}).get("version"),
            "evaluators": [
                {key: ev.get(key) for key in ("id", "version", "verdict")}
                for ev in evaluators
                if isinstance(ev, dict)
            ],
        },
    }


def action_pins(workflow_text: str) -> list[dict]:
    pins = {}
    for line in workflow_text.splitlines():
        match = USES_RE.match(line)
        if match:
            pins[(match[1], match[2])] = {"action": match[1], "sha": match[2], "tag": match[3]}
    return [pins[key] for key in sorted(pins)]


def build_record(root: Path, evidence: list[dict], workflow_text: str, runtime: str, commit: str,
                 run_id: str, run_url: str) -> dict:
    """Assemble the last passing set; refuse anything that is not a complete green baseline."""
    image = IMAGE_REF_RE.match(runtime)
    if not image:
        raise QualifyError(f"Runtime {runtime!r} must be pinned by digest (IMAGE@sha256:...).")
    expected_ids = [combo.get("id") for combo in load_combinations(root)]
    by_id: dict[str, dict] = {}
    for item in evidence:
        if item.get("format") != EVIDENCE_FORMAT:
            raise QualifyError(f"Evidence must use format {EVIDENCE_FORMAT!r}.")
        if item.get("label") != "baseline" or item.get("candidate"):
            raise QualifyError("A candidate run is never recorded as the last passing set; qualify the baseline.")
        if item.get("lane", "baseline") != "baseline":
            raise QualifyError("Observation evidence is never recorded in the last passing set.")
        combo_id = item["combination"]["id"]
        if combo_id in by_id:
            raise QualifyError(f"Evidence for {combo_id} appears more than once.")
        by_id[combo_id] = item
    missing = [combo_id for combo_id in expected_ids if combo_id not in by_id]
    unknown = sorted(set(by_id) - set(expected_ids))
    if missing or unknown:
        raise QualifyError(
            f"Evidence must cover exactly the matrix: missing {missing}, not in the matrix {unknown}."
        )
    requested = {json.dumps(item["requested"], sort_keys=True) for item in by_id.values()}
    if len(requested) != 1:
        raise QualifyError("Combinations ran with different verifier or package versions.")
    combinations = []
    for combo_id in expected_ids:
        item = by_id[combo_id]
        run = item["run"]
        if run["verdict"] != "PASS":
            raise QualifyError(f"{combo_id} has verdict {run['verdict']}; only an all-PASS run is recorded.")
        if run["commit"] != commit:
            raise QualifyError(f"{combo_id} ran at {run['commit']}, not {commit}.")
        if run["ci_run_url"] != run_url:
            raise QualifyError(f"{combo_id} belongs to {run['ci_run_url']}, not {run_url}.")
        if run["image"]["digest"] != image[1]:
            raise QualifyError(f"{combo_id} ran in {run['image']['digest']}, not {image[1]}.")
        combinations.append({**item["combination"], **{
            "run_id": run["id"],
            "verdict": run["verdict"],
            "verifier_version": run["verifier_version"],
            "config_sha256": run["config_sha256"],
            "simulator_version": run["simulator_version"],
            "evaluators": run["evaluators"],
        }})
    first = next(iter(by_id.values()))["requested"]
    # The version the runs report is the truth; a requested override must match it.
    run_versions = {item["run"]["verifier_version"] for item in by_id.values()}
    if len(run_versions) != 1:
        raise QualifyError(f"Combinations ran with different verifier versions: {sorted(map(str, run_versions))}.")
    verifier_version = run_versions.pop()
    if first["verifier_version"] and first["verifier_version"] != verifier_version:
        raise QualifyError(
            f"Verifier override {first['verifier_version']} was requested, but the runs report {verifier_version}."
        )
    record = {
        "format": RECORD_FORMAT,
        "commit": commit,
        "run": {"id": run_id, "url": run_url},
        "image": {"ref": runtime, "digest": image[1]},
        "verifier_version": verifier_version,
        "packages": first["packages"],
        "actions": action_pins(workflow_text),
        "combinations": combinations,
    }
    errors = validate_record(record)
    if errors:
        raise QualifyError(" ".join(errors))
    return record


def validate_record(record: object) -> list[str]:
    """Return the problems with a last passing set document (empty means valid)."""
    where = LAST_PASSING_PATH
    if not isinstance(record, dict) or record.get("format") != RECORD_FORMAT:
        return [f"{where} must be an object with format {RECORD_FORMAT!r}."]
    errors: list[str] = []
    allowed = {"format", "commit", "run", "image", "verifier_version", "packages", "actions", "combinations"}
    extra = sorted(set(record) - allowed)
    if extra:
        errors.append(f"{where} has unknown field(s) {extra}; a candidate is never part of the last passing set.")
    if not isinstance(record.get("commit"), str) or not COMMIT_RE.match(record["commit"]):
        errors.append(f"{where} commit must be the full 40-character commit the run qualified.")
    run = record.get("run")
    parsed_run = (
        parse_ci_run_url(run.get("url", ""))
        if isinstance(run, dict) and isinstance(run.get("url"), str)
        else None
    )
    if not parsed_run or str(run.get("id")) != parsed_run[2]:
        errors.append(
            f"{where} run must give the workflow run id and its GitHub Actions run URL "
            "(https://github.com/.../actions/runs/ID) or GitLab CI pipeline/job URL "
            "(https://<host>/<project>/-/pipelines/ID or /-/jobs/ID)."
        )
    image = record.get("image")
    ref_match = IMAGE_REF_RE.match(image.get("ref", "")) if isinstance(image, dict) and isinstance(image.get("ref"), str) else None
    if not ref_match or image.get("digest") != ref_match[1]:
        errors.append(f"{where} image must give a digest-pinned ref and the same digest.")
    if not isinstance(record.get("verifier_version"), str) or not VERSION_RE.match(record["verifier_version"]):
        errors.append(f"{where} verifier_version must be the exact verifier version the runs report.")
    packages = record.get("packages")
    if not isinstance(packages, list) or not all(isinstance(spec, str) for spec in packages):
        errors.append(f"{where} packages must be a list of NAME=VERSION specs.")
    else:
        try:
            parse_packages(" ".join(packages))
        except QualifyError as exc:
            errors.append(f"{where} packages: {exc}")
    actions = record.get("actions")
    if not isinstance(actions, list) or not actions or not all(
        isinstance(pin, dict)
        and isinstance(pin.get("action"), str)
        and COMMIT_RE.match(str(pin.get("sha", "")))
        and re.match(r"^v\d+\.\d+\.\d+$", str(pin.get("tag", "")))
        for pin in actions
    ):
        errors.append(f"{where} actions must list every Action pin as action, 40-character sha and vX.Y.Z tag.")
    combinations = record.get("combinations")
    if not isinstance(combinations, list) or not combinations:
        errors.append(f"{where} combinations must list every combination the run qualified.")
    else:
        ids = [combo.get("id") if isinstance(combo, dict) else None for combo in combinations]
        if len(set(ids)) != len(ids) or None in ids:
            errors.append(f"{where} combinations must have unique ids.")
        for combo in combinations:
            if isinstance(combo, dict) and (combo.get("verdict") != "PASS" or not combo.get("run_id")):
                errors.append(f"{where} combination {combo.get('id')!r} must have verdict PASS and a run_id.")
    return errors


# Command line ----------------------------------------------------------------


def _github_outputs(values: dict[str, str]) -> str:
    return "".join(f"{key}={value}\n" for key, value in values.items())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Plan Qualify runs, write per-combination evidence and assemble the last passing set.",
        epilog="Example: python3 tools/qualify.py plan --event pull_request",
    )
    parser.add_argument("--root", default=str(Path(__file__).resolve().parents[1]),
                        help="Repository root (defaults to this repository).")
    sub = parser.add_subparsers(dest="command", required=True)

    p_plan = sub.add_parser("plan", help="Print GitHub outputs: combinations, observations, label, candidate, versions.")
    p_plan.add_argument("--event", required=True, help="GITHUB_EVENT_NAME of the run.")
    p_plan.add_argument("--verifier-version", default="", help="livingproof-verifier version to install on top of the image (default: none, the image's version).")
    p_plan.add_argument("--packages", default="", help="Space-separated NAME=VERSION specs to install on top of the image (default: none).")

    p_prepare = sub.add_parser("prepare-stack", help="Download and verify GitHub release wheels for the default runtime.")
    p_prepare.add_argument("--packages", default="")
    p_prepare.add_argument("--label", choices=("baseline", "candidate"), required=True)
    p_prepare.add_argument("--verifier-version", default="")
    p_prepare.add_argument("--release-wheel", action="append", default=[])
    p_prepare.add_argument("--dir", required=True)

    p_install = sub.add_parser("stack-install", help="Print verified installation inputs for the default runtime.")
    p_install.add_argument("--packages", default="")
    p_install.add_argument("--offline", choices=("true", "false"), required=True)
    p_install.add_argument("--wheels", default="")
    p_install.add_argument("--dir", required=True)

    p_res = sub.add_parser(
        "resolve-config",
        help="Materialize a verifier config for a matrix entry (reading packaged:<robot>/<scenario> from installed packages).",
    )
    p_res.add_argument("--combination", required=True, help="The matrix entry as JSON.")
    p_res.add_argument("--out", required=True, help="Output JSON path, or '-' to write to stdout.")

    p_sel = sub.add_parser("select-config", help="Print the GitHub output naming the config for a checked-in matrix entry.")
    p_sel.add_argument("--combination", required=True, help="The matrix entry as JSON.")
    p_sel.add_argument("--out", required=True, help="Output path if the checked-in config needs absolute catalog paths.")

    p_ev = sub.add_parser("evidence", help="Write one combination's evidence JSON from its run.json.")
    p_ev.add_argument("--run-json", required=True)
    p_ev.add_argument("--combination", required=True, help="The matrix entry as JSON.")
    p_ev.add_argument("--label", required=True, choices=["baseline", "candidate"])
    p_ev.add_argument("--lane", default="baseline", choices=list(VALID_LANES),
                      help="Which matrix lane produced this run (defaults to baseline).")
    p_ev.add_argument("--candidate", default="")
    p_ev.add_argument("--candidate-wheel", default="")
    p_ev.add_argument("--verifier-version", default="")
    p_ev.add_argument("--packages", default="")
    p_ev.add_argument("--out", required=True)

    p_obs = sub.add_parser(
        "check-observation",
        help="Confirm an observation run recorded PASS/FAIL with passing run integrity, or UNSUPPORTED with an unmet required precondition.",
    )
    p_obs.add_argument("--run-json", required=True)
    p_obs.add_argument("--combination", required=True, help="The observation matrix entry as JSON.")
    p_obs.add_argument(
        "--config-file",
        default="",
        help="Path to the resolved verifier config JSON (required for packaged:<robot>/<scenario> entries).",
    )
    p_obs.add_argument(
        "--integrity-evaluator",
        default=DEFAULT_INTEGRITY_EVALUATOR,
        help="Evaluator ID that must report PASS for the observation to count as valid evidence.",
    )

    p_rec = sub.add_parser("record", help="Assemble the last passing set from a green baseline run.")
    p_rec.add_argument("--evidence-dir", required=True)
    p_rec.add_argument("--workflow", default=".github/workflows/qualify.yml")
    p_rec.add_argument("--runtime", required=True, help="The digest-pinned image the run used.")
    p_rec.add_argument("--commit", required=True)
    p_rec.add_argument("--run-id", required=True)
    p_rec.add_argument("--run-url", required=True)
    p_rec.add_argument("--out", required=True)

    args = parser.parse_args(argv)
    root = Path(args.root).resolve()
    try:
        if args.command == "plan":
            sys.stdout.write(_github_outputs(plan(root, args.event, args.verifier_version, args.packages)))
        elif args.command == "prepare-stack":
            sys.stdout.write(_github_outputs(prepare_stack(
                args.packages, args.label, args.verifier_version, args.release_wheel, Path(args.dir)
            )))
        elif args.command == "stack-install":
            sys.stdout.write(_github_outputs(stack_install(
                Path(args.dir), args.wheels, args.offline == "true", args.packages
            )))
        elif args.command == "select-config":
            try:
                combination = json.loads(args.combination)
            except json.JSONDecodeError as exc:
                raise QualifyError(f"Combination is not valid JSON: {exc}") from exc
            if not isinstance(combination, dict):
                raise QualifyError("Combination must be a JSON object.")
            sys.stdout.write(_github_outputs({"path": select_config(root, combination, args.out)}))
        elif args.command == "resolve-config":
            try:
                combination = json.loads(args.combination)
            except json.JSONDecodeError as exc:
                raise QualifyError(f"Combination is not valid JSON: {exc}") from exc
            if not isinstance(combination, dict):
                raise QualifyError("Combination must be a JSON object.")
            resolved = resolve_config(root, combination)
            rendered = json.dumps(resolved, indent=2) + "\n"
            if args.out == "-":
                sys.stdout.write(rendered)
            else:
                out = Path(args.out)
                out.parent.mkdir(parents=True, exist_ok=True)
                out.write_text(rendered, encoding="utf-8")
        elif args.command == "evidence":
            if not args.run_json.strip():
                raise QualifyError("Missing run.json path; the verifier did not record a run.")
            run = load_json(Path(args.run_json), "run.json")
            try:
                combination = json.loads(args.combination)
            except json.JSONDecodeError as exc:
                raise QualifyError(f"Combination is not valid JSON: {exc}") from exc
            if not isinstance(combination, dict):
                raise QualifyError("Combination must be a JSON object.")
            evidence = build_evidence(run, combination, args.label, args.candidate,
                                      args.candidate_wheel, args.verifier_version, args.packages,
                                      lane=args.lane)
            catalog = check_catalog_evidence(root, Path(args.run_json), run, combination)
            if catalog is not None:
                evidence["run"]["catalog"] = catalog
            out = Path(args.out)
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")
        elif args.command == "check-observation":
            if not args.run_json.strip():
                raise QualifyError(
                    "No run.json was produced; the run ended with a system error or missing result."
                )
            run = load_json(Path(args.run_json), "run.json")
            try:
                combination = json.loads(args.combination)
            except json.JSONDecodeError as exc:
                raise QualifyError(f"Observation combination is not valid JSON: {exc}") from exc
            if not isinstance(combination, dict):
                raise QualifyError("Observation combination must be a JSON object.")
            cfg_file = Path(args.config_file) if args.config_file.strip() else None
            summary = check_observation(
                root, run, combination, args.integrity_evaluator, config_file=cfg_file
            )
            sys.stdout.write(json.dumps(summary, indent=2) + "\n")
        else:
            files = sorted(Path(args.evidence_dir).glob("*.json"))
            if not files:
                raise QualifyError(f"No evidence files in {args.evidence_dir}.")
            evidence = [load_json(path, "evidence") for path in files]
            workflow_text = (root / args.workflow).read_text(encoding="utf-8")
            record = build_record(root, evidence, workflow_text, args.runtime, args.commit,
                                  args.run_id, args.run_url)
            out = Path(args.out)
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    except QualifyError as exc:
        print(f"qualify {args.command}: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
