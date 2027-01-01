# SPDX-License-Identifier: Apache-2.0
"""Fast deterministic checks for the release-qualification repository."""

from __future__ import annotations

import argparse
import json
import os
import posixpath
import re
import sys
from pathlib import Path
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))

import qualify  # noqa: E402

FORBIDDEN_PYTHON_PACKAGING = ("pyproject.toml", "setup.py", "setup.cfg")
SHA_USE_RE = re.compile(
    r"^\s*(?:-\s*)?uses:\s*([^\s@#]+)@([0-9a-f]{40})\s+#\s*(v\d+\.\d+\.\d+)\s*$"
)
ANY_USE_RE = re.compile(r"^\s*(?:-\s*)?uses:\s*(\S+)")
IMAGE_KEY_RE = re.compile(
    r"^\s*(?:-\s*)?(?:image|image-ref|RUNTIME|GAZEBO_RUNTIME):\s*['\"]?([^\s'\"]+)['\"]?\s*$"
)
GHCR_REF_RE = re.compile(r"ghcr\.io/[^\s'\"]+")
DIGEST_SUFFIX_RE = re.compile(r"@sha256:[0-9a-f]{64}$")
AGENTS_GUIDELINES_RE = re.compile(
    r"<!--\s*renovate:\s*guidelines\s*-->\s*\n\[collaboration-guidelines\s+(v\d+\.\d+\.\d+)\]"
    r"\(https://github\.com/Living-Proof-Labs/collaboration-guidelines/blob/\1/AGENTS\.md\)"
)
TASKFILE_GUIDELINES_RE = re.compile(
    r"#\s*renovate:\s*guidelines\s*\n\s*GUIDELINES_VERSION:\s*'(v\d+\.\d+\.\d+)'"
)
MD_LINK_RE = re.compile(r'\]\(([^)\s]+)(?:\s+(?:"[^"]*"|\'[^\']*\'))?\)')
HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
NON_SKIPPABLE_GATE_JOBS = ("check", "smoke", "manual")
# Built by tools/manual/prepare_reports.py at manual build time (git-ignored);
# Markdown may link into it although it is absent from a fresh checkout.
GENERATED_DOC_DIRS = ("docs/reports",)
PAGES_DEPLOYER = ".github/workflows/pages.yml"
# Callers grant the deployer's permissions; a reusable workflow cannot exceed its caller.
PAGES_CALLERS = (".github/workflows/release.yml", ".github/workflows/manual-previews.yml")
PAGES_DEPLOY_TOKENS = (
    "actions/deploy-pages",
    "actions/upload-pages-artifact",
    "publish-pr-previews",
    "mode: release",
)
PAGES_PERMISSION_TOKENS = ("pages: write", "id-token: write")
CLOSED_SKIP = "github.event.action != 'closed'"
EXPECTED_LOCK_HEADER = (
    "#    uv pip compile tools/manual/requirements.in "
    "--generate-hashes --output-file=tools/manual/requirements.lock"
)


def _strip_yaml_comment(line: str) -> str:
    in_single = False
    in_double = False
    for idx, ch in enumerate(line):
        if ch == "'" and not in_double:
            in_single = not in_single
        elif ch == '"' and not in_single:
            in_double = not in_double
        elif ch == "#" and not in_single and not in_double:
            return line[:idx]
    return line


def _markdown_anchors(text: str) -> set[str]:
    anchors: set[str] = set()
    counts: dict[str, int] = {}
    in_fence = False
    for line in text.splitlines():
        if line.strip().startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        match = HEADING_RE.match(line)
        if not match:
            continue
        raw = re.sub(r"`([^`]*)`", r"\1", match.group(2))
        raw = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", raw)
        slug = re.sub(r"[^\w\s-]", "", raw.lower()).strip().replace(" ", "-")
        if not slug:
            continue
        seen = counts.get(slug, 0)
        anchors.add(slug if seen == 0 else f"{slug}-{seen}")
        counts[slug] = seen + 1
    return anchors


def _top_level_jobs(workflow_text: str) -> list[str]:
    if "\njobs:\n" not in workflow_text:
        return []
    jobs_section = workflow_text.split("\njobs:\n", 1)[1]
    names: list[str] = []
    for line in jobs_section.splitlines():
        if line and not line.startswith((" ", "\t", "#")):
            break
        match = re.match(r"^  ([A-Za-z0-9_-]+):\s*$", line)
        if match:
            names.append(match.group(1))
    return names


def _job_block(workflow_text: str, job_id: str) -> str | None:
    marker = f"\n  {job_id}:\n"
    if marker not in workflow_text:
        return None
    rest = workflow_text.split(marker, 1)[1]
    out: list[str] = []
    for line in rest.splitlines():
        if re.match(r"^  [A-Za-z0-9_-]+:\s*$", line):
            break
        if line and not line.startswith((" ", "\t", "#")):
            break
        out.append(line)
    return "\n".join(out)


MATRIX_PATH = "qualification/matrix.json"
MATRIX_FORMAT = "release-qualification-matrix/1"
QUALIFY_WORKFLOW = ".github/workflows/qualify.yml"
VERIFIER_CONFIG_FORMAT = "livingproof-verifier-config/2.0.0"
COMBINATION_ID_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
COMBINATION_KEYS = ("id", "robot", "sim", "scenario", "config", "purpose")
EXCLUSION_KEYS = ("robot", "sim", "scenario", "reason")


def _reference_id(reference: object) -> str | None:
    """Return the id part of an id@version reference, or None when it is not one."""
    if not isinstance(reference, str) or reference.count("@") != 1:
        return None
    name, version = reference.split("@")
    return name if name and version else None


QUALIFY_ALLOWED_TRIGGERS = ("workflow_dispatch", "pull_request")
QUALIFY_REQUIRED_PATHS = (".github/workflows/qualify.yml", "qualification/")
_ON_LINE_RE = re.compile(r"^(?:on|\"on\"|'on'):\s*(.*)$")
_KEY_LINE_RE = re.compile(r"^([A-Za-z0-9_-]+):\s*(.*)$")


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def _flow_items(value: str) -> list[str]:
    inner = value.strip()[1:-1]
    return [item.strip().strip("'\"") for item in inner.split(",") if item.strip()]


def workflow_triggers(text: str) -> tuple[dict[str, list[str] | None], str | None]:
    """Parse a workflow's top-level on: block into {event: paths filter or None}.

    Reads the scalar, flow list and block mapping forms. The workflow files here
    are plain YAML, and check.py stays standard library only so it runs anywhere.
    """
    lines = [_strip_yaml_comment(line).rstrip() for line in text.splitlines()]
    start = next((i for i, line in enumerate(lines) if _ON_LINE_RE.match(line)), None)
    if start is None:
        return {}, "has no top-level on: block"
    inline = _ON_LINE_RE.match(lines[start])[1].strip()  # type: ignore[index]
    if inline.startswith("{"):
        return {}, "writes on: as a flow mapping; use a block mapping so the triggers can be checked"
    if inline.startswith("["):
        return {name: None for name in _flow_items(inline)}, None
    if inline:
        return {inline.strip("'\""): None}, None
    block: list[str] = []
    for line in lines[start + 1 :]:
        if line and _indent(line) == 0:
            break
        if line:
            block.append(line)
    if not block:
        return {}, "has an empty on: block"
    base = _indent(block[0])
    triggers: dict[str, list[str] | None] = {}
    index = 0
    while index < len(block):
        line = block[index]
        match = _KEY_LINE_RE.match(line.strip()) if _indent(line) == base else None
        index += 1
        if not match:
            continue
        event, rest = match[1], match[2].strip()
        children: list[str] = []
        while index < len(block) and _indent(block[index]) > base:
            children.append(block[index])
            index += 1
        paths: list[str] | None = None
        if rest.startswith("["):
            triggers[event] = None
            continue
        for child_index, child in enumerate(children):
            key = _KEY_LINE_RE.match(child.strip())
            if not key or key[1] != "paths":
                continue
            if key[2].strip().startswith("["):
                paths = _flow_items(key[2])
                break
            paths = []
            for item in children[child_index + 1 :]:
                if item.strip().startswith("- "):
                    paths.append(item.strip()[2:].strip().strip("'\""))
                elif _indent(item) <= _indent(child):
                    break
            break
        triggers[event] = paths
    return triggers, None


def check_qualify_triggers(text: str) -> list[str]:
    """Qualify runs only on demand and on pull requests that change its stack."""
    name = QUALIFY_WORKFLOW
    triggers, problem = workflow_triggers(text)
    if problem:
        return [f"{name} {problem}."]
    errors: list[str] = []
    for event in triggers:
        if event not in QUALIFY_ALLOWED_TRIGGERS:
            errors.append(
                f"{name} must not trigger on {event}; qualification runs on demand (workflow_dispatch) "
                "and on batch-update pull requests (pull_request) only."
            )
    if "workflow_dispatch" not in triggers:
        errors.append(f"{name} must run on demand (workflow_dispatch).")
    if "pull_request" not in triggers:
        errors.append(f"{name} must run on pull_request, with a paths filter for the workflow and qualification/.")
    else:
        paths = triggers["pull_request"]
        if not paths:
            errors.append(
                f"{name} pull_request must have a paths filter so ordinary changes don't run qualification; "
                f"list {list(QUALIFY_REQUIRED_PATHS)}."
            )
        else:
            for required in QUALIFY_REQUIRED_PATHS:
                if not any(path == required.rstrip("/") or path.startswith(required) for path in paths):
                    errors.append(f"{name} pull_request paths must cover {required!r}; found {paths}.")
    return errors


def _check_entry_list(
    root: Path,
    entries: list,
    section: str,
    seen_ids: set[str],
    triples: set[tuple[str, str, str]],
    *,
    evaluator_packages: list[str] | None = None,
) -> tuple[list[str], bool, bool, bool]:
    """Validate matrix combination or observation entries and their verifier configs."""
    errors: list[str] = []
    has_mock = False
    has_real = False
    has_packaged = False
    for index, combo in enumerate(entries):
        where = f"{MATRIX_PATH} {section}[{index}]"
        if not isinstance(combo, dict):
            errors.append(f"{where} must be an object.")
            continue
        missing = [key for key in COMBINATION_KEYS if not isinstance(combo.get(key), str) or not combo[key].strip()]
        if missing:
            errors.append(f"{where} is missing non-empty string field(s) {missing}.")
            continue
        if "world_override" in combo:
            try:
                config = combo.get("config")
                if not isinstance(config, str) or qualify.parse_packaged_config(config) is None:
                    raise qualify.QualifyError("world_override requires a packaged config.")
                qualify.world_override_files(root, combo)
            except qualify.QualifyError as exc:
                errors.append(f"{where}: {exc}")
        extra = sorted(set(combo) - set(COMBINATION_KEYS) - {"world_override"})
        if extra:
            errors.append(f"{where} has unknown field(s) {extra}; allowed: {list(COMBINATION_KEYS)}.")
        combo_id = combo["id"]
        if not COMBINATION_ID_RE.match(combo_id):
            errors.append(f"{where} id {combo_id!r} must be lowercase words joined by '-', for example 'g1-mujoco-walk-hallway'.")
        if combo_id in seen_ids:
            label = "observation" if section == "observations" else "combination"
            errors.append(f"{where} repeats {label} id {combo_id!r}.")
        seen_ids.add(combo_id)
        triples.add((combo["robot"], combo["sim"], combo["scenario"]))
        if combo["robot"] == "mock" and combo["sim"] == "mock":
            has_mock = True
        else:
            has_real = True

        config_ref = combo["config"]
        if config_ref.startswith(qualify.PACKAGED_CONFIG_PREFIX):
            has_packaged = True
            try:
                parsed = qualify.parse_packaged_config(config_ref)
            except qualify.QualifyError as exc:
                errors.append(f"{where} {exc}")
                continue
            assert parsed is not None
            pkg_robot, pkg_scenario = parsed
            if pkg_robot != combo["robot"]:
                errors.append(
                    f"{where} config {config_ref!r} names robot {pkg_robot!r}, "
                    f"expected {combo['robot']!r}."
                )
            if combo["scenario"] == "none" or pkg_scenario != combo["scenario"]:
                errors.append(
                    f"{where} config {config_ref!r} names scenario {pkg_scenario!r}, "
                    f"expected non-'none' scenario {combo['scenario']!r}."
                )
            if evaluator_packages is not None and not evaluator_packages:
                errors.append(
                    f"{where} uses packaged config {config_ref!r}, so {MATRIX_PATH} must declare "
                    "a non-empty top-level 'evaluators' list."
                )
            continue

        config_path = root / config_ref
        if not config_ref.startswith("qualification/configs/") or not config_path.is_file():
            errors.append(
                f"{where} config {config_ref!r} must be an existing file under qualification/configs/ "
                "or a 'packaged:<robot>/<scenario>' reference."
            )
            continue
        try:
            config = json.loads(config_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            errors.append(f"{config_ref} is not valid JSON: {exc}")
            continue
        trial = config.get("trial") if isinstance(config, dict) else None
        if not isinstance(trial, dict) or config.get("format") != VERIFIER_CONFIG_FORMAT:
            errors.append(f"{config_ref} must use format {VERIFIER_CONFIG_FORMAT!r} with a 'trial' object.")
            continue
        # A config may leave trial.name out, as the customer template does, so the
        # verifier derives the trial name. A name it does set must be the combination id.
        if "name" in trial and trial.get("name") != combo_id:
            errors.append(
                f"{config_ref} trial.name must equal the combination id {combo_id!r} or be left out."
            )
        for field, expected in (("robot", combo["robot"]), ("sim", combo["sim"])):
            actual = _reference_id(trial.get(field))
            if actual != expected:
                errors.append(
                    f"{config_ref} trial.{field} must be '{expected}@<version>' to match {where}; found {trial.get(field)!r}."
                )
        scenario = trial.get("scenario")
        if combo["scenario"] == "none":
            if scenario is not None:
                errors.append(f"{config_ref} names scenario {scenario!r}, but {where} says 'none'.")
        elif _reference_id(scenario) != combo["scenario"]:
            errors.append(
                f"{config_ref} trial.scenario must be '{combo['scenario']}@<version>' to match {where}; found {scenario!r}."
            )
        evaluators = config.get("evaluators")
        if not isinstance(evaluators, list) or not evaluators or not all(
            isinstance(ev, dict) and ev.get("package") and ev.get("version") for ev in evaluators
        ):
            errors.append(f"{config_ref} must name each evaluator by package and exact version.")
    return errors, has_mock, has_real, has_packaged


def _parse_job_steps(job_text: str) -> list[tuple[str, str]]:
    """Return [(step_name, step_body)] for a job block."""
    steps: list[tuple[str, str]] = []
    if "\n    steps:\n" not in job_text:
        return steps
    steps_text = job_text.split("\n    steps:\n", 1)[1]
    current_name = ""
    current_lines: list[str] = []
    for sline in steps_text.splitlines():
        if sline.startswith("      - "):
            if current_lines:
                steps.append((current_name, "\n".join(current_lines)))
            current_name = sline[8:].strip()
            current_lines = [sline]
        elif current_lines:
            current_lines.append(sline)
    if current_lines:
        steps.append((current_name, "\n".join(current_lines)))

    named: list[tuple[str, str]] = []
    for raw_header, body in steps:
        name = raw_header
        for cand in [raw_header, *[ln.strip() for ln in body.splitlines()]]:
            if cand.startswith("name:"):
                name = cand.split(":", 1)[1].strip().strip("'\"")
                break
        named.append((name, body))
    return named


def _check_packaged_config_steps(job_name: str, job_text: str, *, require_config_file: bool) -> list[str]:
    """Validate Resolve verifier config runs before Verify (and --config-file reaches check-observation)."""
    errors: list[str] = []
    named = _parse_job_steps(job_text)
    step_index: dict[str, int] = {}
    step_clean: dict[str, str] = {}
    for idx, (sname, sbody) in enumerate(named):
        step_index.setdefault(sname, idx)
        step_clean.setdefault(
            sname,
            "\n".join(
                cleaned
                for ln in sbody.splitlines()
                if not (cleaned := _strip_yaml_comment(ln)).lstrip().startswith("#")
            ),
        )
    res_name = "Resolve verifier config"
    if res_name not in step_index:
        errors.append(
            f"{QUALIFY_WORKFLOW} {job_name} job must call 'tools/qualify.py resolve-config' "
            f"in step {res_name!r} when entries use packaged configs."
        )
    else:
        rclean = step_clean[res_name]
        if not re.search(r"tools/qualify\.py(?:\s+--root\s+\S+)?\s+resolve-config", rclean):
            errors.append(
                f"{QUALIFY_WORKFLOW} {job_name} job must call 'tools/qualify.py resolve-config' "
                f"in step {res_name!r}."
            )
        if not re.search(r"^\s{8}id:\s*config\s*$", rclean, re.M):
            errors.append(f"{QUALIFY_WORKFLOW} {job_name} step {res_name!r} must set id: config.")
    if "Verify" not in step_index:
        errors.append(f"{QUALIFY_WORKFLOW} {job_name} job is missing step 'Verify'.")
    else:
        if res_name in step_index and step_index[res_name] >= step_index["Verify"]:
            errors.append(
                f"{QUALIFY_WORKFLOW} {job_name} job must run {res_name!r} before 'Verify'."
            )
        if "config: ${{ steps.config.outputs.path }}" not in step_clean["Verify"]:
            errors.append(
                f"{QUALIFY_WORKFLOW} {job_name} job must pass "
                "'config: ${{ steps.config.outputs.path }}' to Verify."
            )
    if require_config_file:
        obs_step = "Check observation evidence and integrity"
        if obs_step not in step_index or not re.search(
            r"tools/qualify\.py\s+check-observation\b.*--config-file\b", step_clean[obs_step]
        ):
            errors.append(
                f"{QUALIFY_WORKFLOW} {job_name} job must pass '--config-file' to check-observation "
                "when observations use packaged configs."
            )
    return errors


def _check_observation_job(
    job_name: str,
    observe_job: str,
    *,
    has_packaged_obs: bool,
) -> list[str]:
    """Validate gating, isolation, and packaged-config resolution for an observation job."""
    errors: list[str] = []
    if "fail-fast: false" not in observe_job:
        errors.append(f"{QUALIFY_WORKFLOW} {job_name} job must set fail-fast: false.")
    if "needs.plan.outputs.label == 'baseline'" not in observe_job:
        errors.append(f"{QUALIFY_WORKFLOW} {job_name} job must run only on baseline runs.")
    if "--lane observation" not in observe_job:
        errors.append(f"{QUALIFY_WORKFLOW} {job_name} job must pass --lane observation to evidence.")
    if "tools/qualify.py check-observation" not in observe_job:
        errors.append(f"{QUALIFY_WORKFLOW} {job_name} job must call 'tools/qualify.py check-observation'.")
    if has_packaged_obs:
        errors.extend(
            _check_packaged_config_steps(job_name, observe_job, require_config_file=True)
        )

    steps = _parse_job_steps(observe_job)

    def _step_if_expr(body: str) -> str:
        for line in body.splitlines():
            clean = _strip_yaml_comment(line)
            m = re.match(r"^\s{8}if:\s*(.+?)\s*$", clean)
            if m:
                val = m.group(1).strip()
                if val.startswith("${{") and val.endswith("}}"):
                    return val[3:-2].strip()
                return val
        return ""

    step_index: dict[str, int] = {}
    step_body: dict[str, str] = {}
    for idx, (sname, sbody) in enumerate(steps):
        if sname in step_index:
            errors.append(f"{QUALIFY_WORKFLOW} {job_name} job repeats step name {sname!r}.")
        else:
            step_index[sname] = idx
            step_body[sname] = sbody

    pub_action_map = (
        ("Living-Proof-Labs/livingproof-results-github-actions@", "Save results"),
        ("Living-Proof-Labs/report-action@", "Report"),
        ("Living-Proof-Labs/livingproof-evaluator-mcp/.github/actions/attach-review-offer@", "Attach review offer"),
    )
    for sname, sbody in steps:
        clean_body = "\n".join(_strip_yaml_comment(ln) for ln in sbody.splitlines())
        for action_prefix, expected_name in pub_action_map:
            if action_prefix in clean_body and sname != expected_name:
                errors.append(
                    f"{QUALIFY_WORKFLOW} {job_name} step {sname!r} invokes {action_prefix!r} outside gated step {expected_name!r}."
                )

    verify_body = step_body.get("Verify")
    if verify_body is not None:
        verify_clean = "\n".join(_strip_yaml_comment(ln) for ln in verify_body.splitlines())
        if re.search(r"^\s+media:\s*['\"]?(?:false|0|no|off)['\"]?\s*$", verify_clean, re.I | re.M):
            errors.append(
                f"{QUALIFY_WORKFLOW} {job_name} Verify step must not disable trial media."
            )

    check_name = "Check observation evidence and integrity"
    if check_name not in step_index:
        errors.append(f"{QUALIFY_WORKFLOW} {job_name} job must define step {check_name!r}.")
    else:
        check_body = step_body[check_name]
        check_clean = "\n".join(_strip_yaml_comment(ln) for ln in check_body.splitlines())
        if not re.search(r"^\s{8}id:\s*check_observation\s*$", check_clean, re.M):
            errors.append(f"{QUALIFY_WORKFLOW} {job_name} check-observation step must set id: check_observation.")
        if "tools/qualify.py check-observation" not in check_clean:
            errors.append(f"{QUALIFY_WORKFLOW} {job_name} check-observation step must invoke 'tools/qualify.py check-observation'.")
        if re.search(r"^\s{8}continue-on-error\s*:", check_clean, re.M):
            errors.append(f"{QUALIFY_WORKFLOW} {job_name} check-observation step must not set continue-on-error.")
        if _step_if_expr(check_body) != "!cancelled()":
            errors.append(f"{QUALIFY_WORKFLOW} {job_name} check-observation step must run with if: ${{{{ !cancelled() }}}}.")
        check_pos = step_index[check_name]
        gated_steps = (
            (
                "Save results",
                "results",
                (
                    "!cancelled()",
                    "steps.verify.outcome == 'success'",
                    "steps.verify.outputs.run_id != ''",
                    "steps.check_observation.outcome == 'success'",
                ),
            ),
            (
                "Report",
                "report",
                (
                    "!cancelled()",
                    "steps.check_observation.outcome == 'success'",
                    "steps.results.outcome == 'success'",
                ),
            ),
            (
                "Attach review offer",
                None,
                (
                    "!cancelled()",
                    "steps.check_observation.outcome == 'success'",
                    "steps.report.outcome == 'success'",
                ),
            ),
            (
                "Write evidence",
                None,
                (
                    "!cancelled()",
                    "steps.verify.outcome == 'success'",
                    "steps.verify.outputs.run_id != ''",
                    "steps.check_observation.outcome == 'success'",
                ),
            ),
            (
                "Keep evidence",
                None,
                (
                    "!cancelled()",
                    "steps.verify.outcome == 'success'",
                    "steps.verify.outputs.run_id != ''",
                    "steps.check_observation.outcome == 'success'",
                ),
            ),
        )
        for gname, required_id, required_conjuncts in gated_steps:
            if gname not in step_index:
                errors.append(f"{QUALIFY_WORKFLOW} {job_name} job is missing step {gname!r}.")
                continue
            if step_index[gname] <= check_pos:
                errors.append(
                    f"{QUALIFY_WORKFLOW} {job_name} job must run {check_name!r} before {gname!r}."
                )
            gclean = "\n".join(_strip_yaml_comment(ln) for ln in step_body[gname].splitlines())
            if required_id and not re.search(rf"^\s{{8}}id:\s*{re.escape(required_id)}\s*$", gclean, re.M):
                errors.append(f"{QUALIFY_WORKFLOW} {job_name} {gname} step must set id: {required_id}.")
            if_expr = _step_if_expr(step_body[gname])
            if "||" in if_expr or "always()" in if_expr:
                errors.append(
                    f"{QUALIFY_WORKFLOW} {job_name} step {gname!r} must not use '||' or 'always()' in its guard."
                )
            conjuncts = {part.strip() for part in if_expr.split("&&") if part.strip()}
            for guard in required_conjuncts:
                if guard not in conjuncts:
                    errors.append(
                        f"{QUALIFY_WORKFLOW} {job_name} step {gname!r} must gate on {guard!r}."
                    )
        failed_name = "Keep verifier output from a failed run"
        if failed_name not in step_index:
            errors.append(f"{QUALIFY_WORKFLOW} {job_name} job is missing step {failed_name!r}.")
        else:
            failed_body = step_body[failed_name]
            failed_clean = "\n".join(_strip_yaml_comment(ln) for ln in failed_body.splitlines())
            failed_expr = _step_if_expr(failed_body)
            failed_match = re.match(r"^!cancelled\(\)\s*&&\s*\((.+)\)$", failed_expr)
            disjuncts = (
                {part.strip() for part in failed_match.group(1).split("||")}
                if failed_match
                else set()
            )
            for required_disjunct in (
                "steps.verify.outputs.run_id == ''",
                "steps.verify.outcome == 'failure'",
                "steps.check_observation.outcome == 'failure'",
            ):
                if required_disjunct not in disjuncts:
                    errors.append(
                        f"{QUALIFY_WORKFLOW} {job_name} failed-output step must retain output when {required_disjunct!r}."
                    )
            if "-observation-failed-" not in failed_clean:
                errors.append(
                    f"{QUALIFY_WORKFLOW} {job_name} failed-output step must upload under the non-History '-observation-failed-' prefix."
                )
    return errors


def _clean_yaml_lines(text: str) -> str:
    return "\n".join(_strip_yaml_comment(ln) for ln in text.splitlines())


def _job_if_expr(job_body: str) -> str:
    for ln in job_body.splitlines():
        clean = _strip_yaml_comment(ln)
        m = re.match(r"^\s{4}if:\s*(.+?)\s*$", clean)
        if m:
            val = m.group(1).strip()
            if val.startswith("${{") and val.endswith("}}"):
                return val[3:-2].strip()
            return val
    return ""


def _step_with_block(step_body: str) -> str:
    lines = _clean_yaml_lines(step_body).splitlines()
    for idx, ln in enumerate(lines):
        if re.match(r"^\s{8}with:\s*$", ln):
            collected: list[str] = []
            for follow in lines[idx + 1 :]:
                if not follow.strip():
                    collected.append(follow)
                    continue
                if re.match(r"^\s{10,}\S", follow):
                    collected.append(follow)
                    continue
                break
            return "\n".join(collected)
    return ""


def _check_local_report_step(
    workflow_label: str,
    job_name: str,
    job_body: str,
    step_name: str,
    *,
    save_step_name: str = "Save results",
) -> list[str]:
    """Ensure single-run Report steps read Save results' local stage-dir instead of hitting the API."""
    errors: list[str] = []
    parsed = _parse_job_steps(job_body)
    step_index: dict[str, int] = {}
    step_body: dict[str, str] = {}
    for idx, (sname, sbody) in enumerate(parsed):
        if sname in step_index:
            if sname in (step_name, save_step_name):
                errors.append(f"{workflow_label} {job_name} job repeats step name {sname!r}.")
            continue
        step_index[sname] = idx
        step_body[sname] = sbody

    save_body = step_body.get(save_step_name)
    if save_body is None:
        errors.append(f"{workflow_label} {job_name} job is missing step {save_step_name!r}.")
    else:
        save_clean = _clean_yaml_lines(save_body)
        if not re.search(r"^\s{8}id:\s*results\s*$", save_clean, re.M):
            errors.append(f"{workflow_label} {job_name} step {save_step_name!r} must set id: results.")

    body = step_body.get(step_name)
    if body is None:
        errors.append(f"{workflow_label} {job_name} job is missing step {step_name!r}.")
        return errors
    if save_step_name in step_index and step_index[save_step_name] >= step_index[step_name]:
        errors.append(
            f"{workflow_label} {job_name} job must run {save_step_name!r} before {step_name!r}."
        )
    clean = _clean_yaml_lines(body)
    if "Living-Proof-Labs/report-action@" not in clean:
        errors.append(
            f"{workflow_label} {job_name} step {step_name!r} must invoke Living-Proof-Labs/report-action."
        )
    with_block = _step_with_block(body)
    if re.search(r"^\s{10}['\"]?target['\"]?\s*:", with_block, re.M):
        errors.append(
            f"{workflow_label} {job_name} step {step_name!r} must use results-dir instead of target "
            "so it does not re-download the artifact from the GitHub API."
        )
    if not re.search(
        r"^\s{10}['\"]?results-dir['\"]?:\s*['\"]?\$\{\{\s*steps\.results\.outputs\.stage-dir\s*\}\}['\"]?\s*$",
        with_block,
        re.M,
    ):
        errors.append(
            f"{workflow_label} {job_name} step {step_name!r} must pass "
            "'results-dir: ${{ steps.results.outputs.stage-dir }}'."
        )
    return errors


def check_matrix(root: Path) -> list[str]:
    """Check the qualification matrix and the verifier config each combination names."""
    errors: list[str] = []
    matrix_path = root / MATRIX_PATH
    if not matrix_path.is_file():
        return [f"Missing {MATRIX_PATH}: the explicit robot x simulator x scenario matrix."]
    try:
        matrix = json.loads(matrix_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        return [f"{MATRIX_PATH} is not valid JSON: {exc}"]
    if not isinstance(matrix, dict) or matrix.get("format") != MATRIX_FORMAT:
        return [f"{MATRIX_PATH} must be an object with format {MATRIX_FORMAT!r}."]

    evaluator_packages: list[str] = []
    evaluators_invalid = False
    if "evaluators" in matrix:
        try:
            evaluator_packages = qualify.load_evaluators(root)
        except qualify.QualifyError as exc:
            errors.append(str(exc))
            evaluators_invalid = True

    entry_evals = None if evaluators_invalid else evaluator_packages
    combinations = matrix.get("combinations")
    if not isinstance(combinations, list) or not combinations:
        return [f"{MATRIX_PATH} must list at least one combination under 'combinations'."]
    seen_ids: set[str] = set()
    triples: set[tuple[str, str, str]] = set()
    combo_errors, has_mock, has_real, has_packaged_combos = _check_entry_list(
        root, combinations, "combinations", seen_ids, triples, evaluator_packages=entry_evals
    )
    errors.extend(combo_errors)

    if not has_mock:
        errors.append(f"{MATRIX_PATH} must keep one inexpensive mock combination (robot 'mock', sim 'mock').")
    if not has_real:
        errors.append(f"{MATRIX_PATH} must include at least one real robot and simulator combination.")

    has_default_observations = False
    has_packaged_default_obs = False
    has_gazebo_observations = False
    has_packaged_gazebo_obs = False
    if "observations" in matrix:
        observations = matrix["observations"]
        if not isinstance(observations, list):
            errors.append(f"{MATRIX_PATH} 'observations' must be a list when present.")
        else:
            obs_errors, _, _, _ = _check_entry_list(
                root, observations, "observations", seen_ids, triples, evaluator_packages=entry_evals
            )
            errors.extend(obs_errors)
            default_obs, gazebo_obs = qualify.split_observations(
                [o for o in observations if isinstance(o, dict)]
            )
            has_default_observations = bool(default_obs)
            has_packaged_default_obs = any(
                isinstance(o.get("config"), str) and o["config"].startswith(qualify.PACKAGED_CONFIG_PREFIX)
                for o in default_obs
            )
            has_gazebo_observations = bool(gazebo_obs)
            has_packaged_gazebo_obs = any(
                isinstance(o.get("config"), str) and o["config"].startswith(qualify.PACKAGED_CONFIG_PREFIX)
                for o in gazebo_obs
            )

    exclusions = matrix.get("exclusions")
    if not isinstance(exclusions, list) or not exclusions:
        errors.append(f"{MATRIX_PATH} must state its exclusions under 'exclusions' instead of implying the full product.")
    else:
        for index, exclusion in enumerate(exclusions):
            where = f"{MATRIX_PATH} exclusions[{index}]"
            if not isinstance(exclusion, dict) or any(
                not isinstance(exclusion.get(key), str) or not exclusion[key].strip() for key in EXCLUSION_KEYS
            ):
                errors.append(f"{where} must set non-empty {list(EXCLUSION_KEYS)} ('*' matches any).")
                continue
            if (exclusion["robot"], exclusion["sim"], exclusion["scenario"]) in triples:
                errors.append(f"{where} excludes a combination the matrix runs; remove one of them.")

    workflow = root / QUALIFY_WORKFLOW
    if not workflow.is_file():
        errors.append(f"Missing {QUALIFY_WORKFLOW}, which runs the matrix on demand.")
    else:
        text = workflow.read_text(encoding="utf-8")
        errors.extend(check_qualify_triggers(text))
        for command in ("tools/qualify.py plan", "tools/qualify.py evidence", "tools/qualify.py record"):
            if command not in text:
                errors.append(f"{QUALIFY_WORKFLOW} must call {command!r}; the decisions live in tested code.")
        qualify_job = _job_block(text, "qualify") or ""
        if "fail-fast: false" not in qualify_job:
            errors.append(f"{QUALIFY_WORKFLOW} must set fail-fast: false so every combination records a result.")
        errors.extend(_check_local_report_step(QUALIFY_WORKFLOW, "qualify", qualify_job, "Report"))
        if has_packaged_combos:
            errors.extend(
                _check_packaged_config_steps("qualify", qualify_job, require_config_file=False)
            )
        record_job = _job_block(text, "record") or ""
        if not re.search(r"^\s{4}needs:\s*\[plan,\s*qualify\]\s*$", record_job, re.M):
            errors.append(f"{QUALIFY_WORKFLOW} record job must declare needs: [plan, qualify].")
        if "pattern: qualification-baseline-evidence-" not in record_job:
            errors.append(f"{QUALIFY_WORKFLOW} record job must download only qualification-baseline-evidence-* artifacts.")
        if has_default_observations:
            observe_job = _job_block(text, "observe")
            if observe_job is None:
                errors.append(f"{QUALIFY_WORKFLOW} must define an observe job when observations are listed.")
            else:
                errors.extend(
                    _check_observation_job(
                        "observe", observe_job, has_packaged_obs=has_packaged_default_obs
                    )
                )
                errors.extend(_check_local_report_step(QUALIFY_WORKFLOW, "observe", observe_job, "Report"))
        if has_gazebo_observations:
            prep_job = _job_block(text, "prepare-gazebo-wheel")
            if prep_job is None:
                errors.append(
                    f"{QUALIFY_WORKFLOW} must define a prepare-gazebo-wheel job to download the Gazebo wheel once per run."
                )
            else:
                prep_clean = _clean_yaml_lines(prep_job)
                if not re.search(r"^\s{4}needs:\s*plan\s*$", prep_clean, re.M):
                    errors.append(f"{QUALIFY_WORKFLOW} prepare-gazebo-wheel job must declare needs: plan.")
                prep_if = _job_if_expr(prep_job)
                if "||" in prep_if or "always()" in prep_if:
                    errors.append(
                        f"{QUALIFY_WORKFLOW} prepare-gazebo-wheel job must not use '||' or 'always()' in its if guard."
                    )
                prep_conjuncts = {part.strip() for part in prep_if.split("&&") if part.strip()}
                if (
                    "needs.plan.outputs.gazebo-observations != '[]'" not in prep_conjuncts
                    or "needs.plan.outputs.label == 'baseline'" not in prep_conjuncts
                ):
                    errors.append(
                        f"{QUALIFY_WORKFLOW} prepare-gazebo-wheel job must run only on baseline runs with Gazebo observations."
                    )
                if not re.search(
                    r"^\s{6}artifact-name:\s*\$\{\{\s*steps\.wheel\.outputs\.artifact-name\s*\}\}\s*$",
                    prep_clean,
                    re.M,
                ):
                    errors.append(
                        f"{QUALIFY_WORKFLOW} prepare-gazebo-wheel job must expose outputs.artifact-name from steps.wheel.outputs.artifact-name."
                    )
                prep_steps = _parse_job_steps(prep_job)
                prep_idx: dict[str, int] = {}
                prep_bodies: dict[str, str] = {}
                for idx, (sname, sbody) in enumerate(prep_steps):
                    prep_idx.setdefault(sname, idx)
                    prep_bodies.setdefault(sname, sbody)
                dl_name = "Download and verify released livingproof-sim-gazebo wheel"
                ul_name = "Share prepared Gazebo simulator wheel"
                dl_body = prep_bodies.get(dl_name)
                ul_body = prep_bodies.get(ul_name)
                if dl_body is None:
                    errors.append(f"{QUALIFY_WORKFLOW} prepare-gazebo-wheel job is missing step {dl_name!r}.")
                else:
                    dl_clean = _clean_yaml_lines(dl_body)
                    if not re.search(r"^\s{8}id:\s*wheel\s*$", dl_clean, re.M):
                        errors.append(f"{QUALIFY_WORKFLOW} prepare-gazebo-wheel step {dl_name!r} must set id: wheel.")
                    if not re.search(r"(?m)^\s*(?:if\s+!\s+)?gh\s+release\s+download\b", dl_clean):
                        errors.append(
                            f"{QUALIFY_WORKFLOW} prepare-gazebo-wheel job must download the released Gazebo wheel once with gh release download."
                        )
                    if "GAZEBO_SIM_WHEEL_SHA256" not in dl_clean:
                        errors.append(
                            f"{QUALIFY_WORKFLOW} prepare-gazebo-wheel job must verify the released Gazebo wheel against GAZEBO_SIM_WHEEL_SHA256."
                        )
                    if "qualification-gazebo-wheel-" not in dl_clean or "artifact-name=" not in dl_clean:
                        errors.append(
                            f"{QUALIFY_WORKFLOW} prepare-gazebo-wheel step {dl_name!r} must write artifact-name with the qualification-gazebo-wheel- prefix."
                        )
                if ul_body is None:
                    errors.append(f"{QUALIFY_WORKFLOW} prepare-gazebo-wheel job is missing step {ul_name!r}.")
                else:
                    ul_clean = _clean_yaml_lines(ul_body)
                    ul_with = _step_with_block(ul_body)
                    if "actions/upload-artifact@" not in ul_clean:
                        errors.append(
                            f"{QUALIFY_WORKFLOW} prepare-gazebo-wheel job must share the verified wheel via actions/upload-artifact."
                        )
                    if not re.search(
                        r"^\s{10}name:\s*['\"]?\$\{\{\s*steps\.wheel\.outputs\.artifact-name\s*\}\}['\"]?\s*$",
                        ul_with,
                        re.M,
                    ):
                        errors.append(
                            f"{QUALIFY_WORKFLOW} prepare-gazebo-wheel job must upload the wheel under steps.wheel.outputs.artifact-name."
                        )
                if dl_name in prep_idx and ul_name in prep_idx and prep_idx[dl_name] >= prep_idx[ul_name]:
                    errors.append(
                        f"{QUALIFY_WORKFLOW} prepare-gazebo-wheel job must download and verify the wheel before uploading it."
                    )
            gazebo_job = _job_block(text, "observe-gazebo")
            if gazebo_job is None:
                errors.append(
                    f"{QUALIFY_WORKFLOW} must define an observe-gazebo job when Gazebo observations are listed."
                )
            else:
                errors.extend(
                    _check_observation_job(
                        "observe-gazebo", gazebo_job, has_packaged_obs=has_packaged_gazebo_obs
                    )
                )
                errors.extend(_check_local_report_step(QUALIFY_WORKFLOW, "observe-gazebo", gazebo_job, "Report"))
                gazebo_clean = _clean_yaml_lines(gazebo_job)
                if not re.search(r"^\s{4}needs:\s*\[plan,\s*prepare-gazebo-wheel\]\s*$", gazebo_clean, re.M):
                    errors.append(
                        f"{QUALIFY_WORKFLOW} observe-gazebo job must declare needs: [plan, prepare-gazebo-wheel]."
                    )
                if re.search(r"\bgh\s+release\s+download\b", gazebo_clean):
                    errors.append(
                        f"{QUALIFY_WORKFLOW} observe-gazebo job must reuse the wheel from prepare-gazebo-wheel instead of calling gh release download per matrix job."
                    )
                gz_steps = _parse_job_steps(gazebo_job)
                gz_idx: dict[str, int] = {}
                gz_bodies: dict[str, str] = {}
                for idx, (sname, sbody) in enumerate(gz_steps):
                    gz_idx.setdefault(sname, idx)
                    gz_bodies.setdefault(sname, sbody)
                gz_dl = "Download prepared livingproof-sim-gazebo wheel"
                gz_ver = "Verify prepared livingproof-sim-gazebo wheel"
                gz_ov = "Overlay the released Gazebo simulator wheel onto the image"
                if gz_dl not in gz_bodies:
                    errors.append(
                        f"{QUALIFY_WORKFLOW} observe-gazebo job must download the shared Gazebo wheel via actions/download-artifact."
                    )
                else:
                    gz_dl_clean = _clean_yaml_lines(gz_bodies[gz_dl])
                    gz_dl_with = _step_with_block(gz_bodies[gz_dl])
                    if "actions/download-artifact@" not in gz_dl_clean:
                        errors.append(
                            f"{QUALIFY_WORKFLOW} observe-gazebo job must download the shared Gazebo wheel via actions/download-artifact."
                        )
                    if not re.search(
                        r"^\s{10}name:\s*['\"]?\$\{\{\s*needs\.prepare-gazebo-wheel\.outputs\.artifact-name\s*\}\}['\"]?\s*$",
                        gz_dl_with,
                        re.M,
                    ):
                        errors.append(
                            f"{QUALIFY_WORKFLOW} observe-gazebo job must download needs.prepare-gazebo-wheel.outputs.artifact-name."
                        )
                if gz_ver not in gz_bodies or "GAZEBO_SIM_WHEEL_SHA256" not in _clean_yaml_lines(gz_bodies[gz_ver]):
                    errors.append(
                        f"{QUALIFY_WORKFLOW} observe-gazebo job must verify the released Gazebo wheel against GAZEBO_SIM_WHEEL_SHA256."
                    )
                if gz_dl in gz_idx and gz_ver in gz_idx and gz_idx[gz_dl] >= gz_idx[gz_ver]:
                    errors.append(
                        f"{QUALIFY_WORKFLOW} observe-gazebo job must download the prepared wheel before verifying it."
                    )
                if gz_ver in gz_idx and gz_ov in gz_idx and gz_idx[gz_ver] >= gz_idx[gz_ov]:
                    errors.append(
                        f"{QUALIFY_WORKFLOW} observe-gazebo job must verify the prepared wheel before overlaying it."
                    )
                for needle, message in (
                    ("needs.plan.outputs.gazebo-observations", "must run from needs.plan.outputs.gazebo-observations"),
                    ("GAZEBO_RUNTIME", "must use the digest-pinned GAZEBO_RUNTIME image"),
                    ("GAZEBO_SIM_PACKAGE", "must record GAZEBO_SIM_PACKAGE in evidence and provenance"),
                    ("include-system-site-packages = true", "must enable include-system-site-packages for Gazebo Python bindings"),
                    ("LIVINGPROOF_IMAGE_REF=${{ env.GAZEBO_RUNTIME }}", "must persist LIVINGPROOF_IMAGE_REF for provenance"),
                ):
                    if needle not in gazebo_clean:
                        errors.append(f"{QUALIFY_WORKFLOW} observe-gazebo job {message}.")

    verify_wf = root / ".github/workflows/verify.yml"
    if verify_wf.is_file():
        verify_text = verify_wf.read_text(encoding="utf-8")
        if "qualify.yml" in verify_text:
            errors.append(".github/workflows/verify.yml must not call qualify.yml; the matrix stays outside the required gate.")
        smoke_job = _job_block(verify_text, "smoke")
        if smoke_job is not None:
            errors.extend(
                _check_local_report_step(
                    ".github/workflows/verify.yml",
                    "smoke",
                    smoke_job,
                    "Assemble and upload smoke report",
                    save_step_name="Save verification results artifact",
                )
            )
    return errors


MAIN_BRANCH_EVENTS = ("push", "merge_group")


def check_candidate(root: Path, event_name: str | None) -> list[str]:
    """Check the optional candidate overlay; it never lands on main."""
    path = root / qualify.CANDIDATE_PATH
    if not path.exists():
        return []
    try:
        candidate = qualify.load_json(path, "candidate overlay")
    except qualify.QualifyError as exc:
        return [str(exc)]
    errors = qualify.validate_candidate(candidate)
    if event_name in MAIN_BRANCH_EVENTS:
        errors.append(
            f"{qualify.CANDIDATE_PATH} is present on a {event_name} run. A candidate overlay is for "
            "qualification in a pull request only; remove the file before merging so main stays the baseline."
        )
    return errors


def check_last_passing(root: Path) -> list[str]:
    """Check the recorded last passing set, when one has been recorded."""
    path = root / qualify.LAST_PASSING_PATH
    if not path.exists():
        return []
    try:
        record = qualify.load_json(path, "last passing set")
    except qualify.QualifyError as exc:
        return [str(exc)]
    return qualify.validate_record(record)


def check_pages_workflows(root: Path) -> list[str]:
    """The published site: one deployer on main, PR previews additive, closed PRs dropped."""
    errors: list[str] = []
    wf_dir = root / ".github/workflows"

    def read(rel: str) -> str | None:
        path = root / rel
        if not path.is_file():
            errors.append(f"Missing {rel}.")
            return None
        return path.read_text(encoding="utf-8")

    deployer = read(PAGES_DEPLOYER)
    if deployer is not None:
        triggers, err = workflow_triggers(deployer)
        if err or set(triggers) != {"workflow_call"}:
            errors.append(f"{PAGES_DEPLOYER} must be reusable only (on: workflow_call).")
        for pattern, message in (
            (r"^\s{4}if:\s*github\.ref\s*==\s*'refs/heads/main'\s*$", "must only run on refs/heads/main"),
            (r"^\s{6}group:\s*repository-manual-pages\s*$", "must use the repository-manual-pages concurrency group"),
            (r"^\s{6}cancel-in-progress:\s*false\s*$", "must not cancel a deployment in progress"),
            (r"^\s{6}name:\s*github-pages\s*$", "must deploy through the github-pages environment"),
            (r"resolve-latest-release@", "must build main from the latest published release"),
            (r"^\s{10}ref:\s*refs/tags/\$\{\{\s*steps\.release\.outputs\.tag\s*\}\}\s*$", "must check out the release tag"),
            (r"^\s{10}mode:\s*release\s*$", "must build the manual in release mode"),
            (r"^\s{10}preview-workflow:\s*verify\.yml\s*$", "must take previews from verify.yml"),
            (r"^\s{10}QUALIFICATION_HISTORY:\s*required\s*$", "must require the live report history"),
            (r"^\s{10}ref:\s*\$\{\{\s*github\.sha\s*\}\}\s*$", "must check out github.sha for workflow-head local actions"),
            (r"^\s{10}path:\s*\.pages-workflow-head\s*$", "must check out workflow-head local actions into .pages-workflow-head"),
            (
                r"^\s{8}uses:\s*\./\.pages-workflow-head/\.github/actions/publish-versioned-reports\s*$",
                "must invoke publish-versioned-reports from .pages-workflow-head",
            ),
        ):
            if not re.search(pattern, deployer, re.M):
                errors.append(f"{PAGES_DEPLOYER} {message}.")
        deployer_code = "\n".join(_strip_yaml_comment(line) for line in deployer.splitlines())
        if re.search(r"^\s*(?:-\s*)?uses:\s*\./\.github/actions/", deployer_code, re.M):
            errors.append(
                f"{PAGES_DEPLOYER} must not invoke ./.github/actions/ from the checked-out release tag; "
                "use .pages-workflow-head checked out at github.sha."
            )

    release = read(".github/workflows/release.yml")
    if release is not None:
        triggers, err = workflow_triggers(release)
        if err or set(triggers) - {"push", "workflow_dispatch"} or "push" not in triggers:
            errors.append(".github/workflows/release.yml must run only on push (and workflow_dispatch).")
        if not re.search(r"^\s{2}push:\s*\n\s{4}branches:\s*\[main\]\s*$", release, re.M):
            errors.append(".github/workflows/release.yml must run on push to main only.")
        if "uses: ./.github/workflows/verify.yml" not in release:
            errors.append(".github/workflows/release.yml must run Verify before releasing.")
        if "uses: ./.github/workflows/pages.yml" not in release:
            errors.append(".github/workflows/release.yml must publish through pages.yml.")

    previews = read(".github/workflows/manual-previews.yml")
    if previews is not None:
        triggers, err = workflow_triggers(previews)
        if err or set(triggers) != {"workflow_run", "workflow_dispatch"}:
            errors.append(
                ".github/workflows/manual-previews.yml must run only on workflow_run and workflow_dispatch."
            )
        for needle, message in (
            ("uses: ./.github/workflows/pages.yml", "must publish through pages.yml"),
            ("github.event.workflow_run.head_repository.full_name == github.repository", "must skip fork runs"),
            ("github.event.workflow_run.head_branch == 'main'", "must refresh history only for Qualify on main"),
        ):
            if needle not in previews:
                errors.append(f".github/workflows/manual-previews.yml {message}.")

    verify = (wf_dir / "verify.yml").read_text(encoding="utf-8") if (wf_dir / "verify.yml").is_file() else None
    if verify is not None:
        triggers, err = workflow_triggers(verify)
        pr_types = re.search(r"^\s{2}pull_request:\s*\n\s{4}types:\s*\[([^\]]*)\]", verify, re.M)
        if not pr_types or "closed" not in [t.strip() for t in pr_types.group(1).split(",")]:
            errors.append(
                ".github/workflows/verify.yml must run on pull_request closed so a closed PR's preview drops."
            )
        if "workflow_call" not in triggers:
            errors.append(".github/workflows/verify.yml must be callable (workflow_call) by release.yml.")
        if "push" in triggers:
            errors.append(".github/workflows/verify.yml must not run on push; release.yml calls it on main.")
        for job in _top_level_jobs(verify):
            block = _job_block(verify, job) or ""
            if not re.search(r"^\s{4}if:.*" + re.escape(CLOSED_SKIP), block, re.M):
                errors.append(f".github/workflows/verify.yml job {job!r} must skip when a pull request closes.")
    return errors


def check_repository(root: Path, github_event: str | None = None) -> list[str]:
    """Return a list of deterministic check errors (empty list means pass)."""
    errors: list[str] = []

    license_path = root / "LICENSE"
    if not license_path.is_file():
        errors.append("Missing root LICENSE file (expected Apache-2.0).")
    else:
        license_text = license_path.read_text(encoding="utf-8")
        for token in (
            "Apache License",
            "Version 2.0, January 2004",
            "http://www.apache.org/licenses/",
        ):
            if token not in license_text:
                errors.append(f"LICENSE does not contain expected Apache-2.0 text: {token!r}")

    for forbidden in FORBIDDEN_PYTHON_PACKAGING:
        if (root / forbidden).exists():
            errors.append(
                f"Unexpected Python packaging file {forbidden!r}; release-qualification is workflow-only."
            )

    agents_path = root / "AGENTS.md"
    taskfile_path = root / "Taskfile.yml"
    agents_pin: str | None = None
    task_pin: str | None = None

    if not agents_path.is_file():
        errors.append("Missing AGENTS.md.")
    else:
        agents_text = agents_path.read_text(encoding="utf-8")
        match = AGENTS_GUIDELINES_RE.search(agents_text)
        if not match:
            errors.append(
                "AGENTS.md must pin Living-Proof-Labs/collaboration-guidelines at a vX.Y.Z tag with <!-- renovate: guidelines -->."
            )
        else:
            agents_pin = match.group(1)
        if not re.search(r"`[0-9a-f]{40}`", agents_text):
            errors.append("AGENTS.md must record the resolved 40-character commit hash.")
        if re.search(r"collaboration-guidelines/(?:blob|tree)/(?:main|latest)\b", agents_text):
            errors.append("AGENTS.md must not point collaboration-guidelines at main or latest.")

    if not taskfile_path.is_file():
        errors.append("Missing Taskfile.yml.")
    else:
        task_text = taskfile_path.read_text(encoding="utf-8")
        match = TASKFILE_GUIDELINES_RE.search(task_text)
        if not match:
            errors.append("Taskfile.yml must define GUIDELINES_VERSION with # renovate: guidelines.")
        else:
            task_pin = match.group(1)
        for required_task in (
            "setup:",
            "check:",
            "test:",
            "verify:",
            "manual:setup:",
            "manual:build:",
            "manual:verify:",
        ):
            if not re.search(rf"^\s{{2}}{re.escape(required_task)}\s*$", task_text, re.M):
                errors.append(f"Taskfile.yml is missing required task {required_task.rstrip(':')}")

    if agents_pin and task_pin and agents_pin != task_pin:
        errors.append(
            f"Guidelines tag mismatch: AGENTS.md pins {agents_pin}, Taskfile.yml pins {task_pin}."
        )

    lock_path = root / "tools/manual/requirements.lock"
    if not lock_path.is_file():
        errors.append("Missing tools/manual/requirements.lock.")
    else:
        header_lines = lock_path.read_text(encoding="utf-8").splitlines()[:4]
        if len(header_lines) < 2 or header_lines[1] != EXPECTED_LOCK_HEADER:
            errors.append(
                "tools/manual/requirements.lock header must match "
                f"{EXPECTED_LOCK_HEADER!r} (no -o or /tmp paths)."
            )

    devcontainer_path = root / ".devcontainer/devcontainer.json"
    if not devcontainer_path.is_file():
        errors.append("Missing .devcontainer/devcontainer.json.")
    else:
        try:
            devcfg = json.loads(devcontainer_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            errors.append(f"Invalid JSON in .devcontainer/devcontainer.json: {exc}")
        else:
            image = devcfg.get("image", "")
            if not isinstance(image, str) or not DIGEST_SUFFIX_RE.search(image):
                errors.append(
                    ".devcontainer/devcontainer.json image must pin an immutable @sha256 digest."
                )
            if ":latest" in str(image):
                errors.append(".devcontainer/devcontainer.json must not reference :latest.")

    smoke_cfg_path = root / "fixtures/smoke-mock-config.json"
    if not smoke_cfg_path.is_file():
        errors.append("Missing fixtures/smoke-mock-config.json.")
    else:
        try:
            cfg = json.loads(smoke_cfg_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            errors.append(f"Invalid JSON in fixtures/smoke-mock-config.json: {exc}")
        else:
            if cfg.get("format") != "livingproof-verifier-config/2.0.0":
                errors.append(
                    "fixtures/smoke-mock-config.json must have format livingproof-verifier-config/2.0.0."
                )
            trial = cfg.get("trial")
            if not isinstance(trial, dict) or not str(trial.get("name", "")).strip():
                errors.append("fixtures/smoke-mock-config.json must define trial.name.")
            evaluators = cfg.get("evaluators")
            if not isinstance(evaluators, list) or not evaluators:
                errors.append("fixtures/smoke-mock-config.json must declare at least one evaluator.")
            else:
                ev = evaluators[0]
                module = (ev.get("entrypoint") or {}).get("module") if isinstance(ev, dict) else None
                args = ev.get("arguments") if isinstance(ev, dict) else None
                if module != "livingproof_evaluator_mock" or not isinstance(args, list):
                    errors.append(
                        "fixtures/smoke-mock-config.json evaluator must invoke livingproof_evaluator_mock."
                    )
                elif "--mock" not in args or "pass" not in args:
                    errors.append(
                        "fixtures/smoke-mock-config.json evaluator must pass --mock pass."
                    )

    docs_dir = root / "docs"
    doc_md_files = sorted(docs_dir.rglob("*.md")) if docs_dir.is_dir() else []
    md_files = [root / "README.md", root / "AGENTS.md"] + doc_md_files
    anchors_cache: dict[Path, set[str]] = {}
    for md_path in md_files:
        if not md_path.is_file():
            errors.append(f"Missing expected Markdown file: {md_path.relative_to(root)}")
            continue
        text = md_path.read_text(encoding="utf-8")
        anchors_cache[md_path.resolve()] = _markdown_anchors(text)

    for md_path in md_files:
        if not md_path.is_file():
            continue
        text = md_path.read_text(encoding="utf-8")
        if "SPDX-License-Identifier: Apache-2.0" not in text:
            errors.append(f"{md_path.relative_to(root)} is missing SPDX-License-Identifier header.")
        rel_dir = md_path.relative_to(root).parent.as_posix()
        in_fence = False
        for lineno, line in enumerate(text.splitlines(), 1):
            if line.strip().startswith("```"):
                in_fence = not in_fence
                continue
            if in_fence:
                continue
            for match in MD_LINK_RE.finditer(line):
                target = match.group(1)
                parsed = urlsplit(target)
                if parsed.scheme or parsed.netloc:
                    continue
                if parsed.path.startswith("/"):
                    errors.append(
                        f"Site-absolute local link in {md_path.relative_to(root)}:{lineno} -> {target}"
                    )
                    continue
                if not parsed.path:
                    if parsed.fragment and parsed.fragment not in anchors_cache[md_path.resolve()]:
                        errors.append(
                            f"Broken local anchor in {md_path.relative_to(root)}:{lineno} -> #{parsed.fragment}"
                        )
                    continue
                resolved = posixpath.normpath(posixpath.join(rel_dir, parsed.path))
                target_path = root / resolved
                if any(resolved == d or resolved.startswith(d + "/") for d in GENERATED_DOC_DIRS):
                    continue
                if not target_path.exists():
                    errors.append(
                        f"Broken local link in {md_path.relative_to(root)}:{lineno} -> {target}"
                    )
                elif parsed.fragment and target_path.suffix == ".md":
                    target_anchors = anchors_cache.get(target_path.resolve())
                    if target_anchors is None:
                        target_anchors = _markdown_anchors(target_path.read_text(encoding="utf-8"))
                        anchors_cache[target_path.resolve()] = target_anchors
                    if parsed.fragment not in target_anchors:
                        errors.append(
                            f"Broken local anchor in {md_path.relative_to(root)}:{lineno} -> {target}"
                        )

    workflows_dir = root / ".github/workflows"
    workflows = (
        sorted(list(workflows_dir.glob("*.yml")) + list(workflows_dir.glob("*.yaml")))
        if workflows_dir.is_dir()
        else []
    )
    if not workflows:
        errors.append("Missing workflow files under .github/workflows/.")
    for wf in workflows:
        rel = wf.relative_to(root).as_posix()
        text = wf.read_text(encoding="utf-8")
        if "SPDX-License-Identifier: Apache-2.0" not in text:
            errors.append(f"{rel} is missing SPDX-License-Identifier: Apache-2.0.")
        for lineno, raw_line in enumerate(text.splitlines(), 1):
            clean = _strip_yaml_comment(raw_line)
            use_match = ANY_USE_RE.match(clean)
            if use_match:
                ref = use_match.group(1)
                if not ref.startswith("./"):
                    if not SHA_USE_RE.match(raw_line):
                        errors.append(
                            f"{rel}:{lineno} uses {ref!r} without a 40-char SHA pin and # vX.Y.Z tag comment."
                        )
            img_match = IMAGE_KEY_RE.match(clean)
            if img_match:
                img = img_match.group(1)
                if not img.startswith("${{"):
                    if ":latest" in img or not DIGEST_SUFFIX_RE.search(img):
                        errors.append(
                            f"{rel}:{lineno} container image {img!r} must pin a @sha256 digest (not :latest)."
                        )
            for ghcr_match in GHCR_REF_RE.finditer(clean):
                img = ghcr_match.group(0)
                if ":latest" in img or not DIGEST_SUFFIX_RE.search(img):
                    errors.append(
                        f"{rel}:{lineno} container image {img!r} must pin a @sha256 digest (not :latest)."
                    )
        if "pull_request_target" in text:
            errors.append(f"{rel} contains 'pull_request_target': pull_request_target is forbidden.")
        code = "\n".join(_strip_yaml_comment(line) for line in text.splitlines())
        if rel != PAGES_DEPLOYER:
            for token in PAGES_DEPLOY_TOKENS:
                if token in code:
                    errors.append(
                        f"{rel} contains {token!r}: only {PAGES_DEPLOYER} may build or deploy the published site."
                    )
            if rel not in PAGES_CALLERS:
                for token in PAGES_PERMISSION_TOKENS:
                    if token in code:
                        errors.append(
                            f"{rel} contains {token!r}: only {PAGES_DEPLOYER} and its callers "
                            f"{list(PAGES_CALLERS)} may hold Pages deployment permissions."
                        )

    verify_wf = workflows_dir / "verify.yml"
    if not verify_wf.is_file():
        errors.append("Missing .github/workflows/verify.yml.")
    else:
        vtext = verify_wf.read_text(encoding="utf-8")
        if "merge_group:" not in vtext or "checks_requested" not in vtext:
            errors.append(".github/workflows/verify.yml must trigger on merge_group checks_requested.")
        if "pull_request:" not in vtext:
            errors.append(".github/workflows/verify.yml must trigger on pull_request.")
        jobs = _top_level_jobs(vtext)
        if "verification-gate" not in jobs:
            errors.append(".github/workflows/verify.yml must define a verification-gate job.")
        else:
            gate = _job_block(vtext, "verification-gate") or ""
            if not re.search(r"^\s{4}name:\s*Repository verification gate\s*$", gate, re.M):
                errors.append(
                    ".github/workflows/verify.yml verification-gate must be named 'Repository verification gate'."
                )
            if not re.search(
                r"^\s{4}if:\s*always\(\)\s*&&\s*github\.event\.action\s*!=\s*'closed'\s*$", gate, re.M
            ):
                errors.append(
                    ".github/workflows/verify.yml verification-gate must use "
                    f"if: always() && {CLOSED_SKIP}."
                )
            needs_match = re.search(r"^\s{4}needs:\s*\[([^\]]+)\]", gate, re.M)
            other_jobs = sorted(j for j in jobs if j != "verification-gate")
            if not needs_match:
                errors.append(".github/workflows/verify.yml verification-gate must declare needs: [...].")
            else:
                declared = sorted(s.strip() for s in needs_match.group(1).split(",") if s.strip())
                if declared != other_jobs:
                    errors.append(
                        f"verification-gate needs {declared} does not match workflow jobs {other_jobs}."
                    )
            req_match = re.search(r"^\s{10}required-jobs:\s*(.+)$", gate, re.M)
            if not req_match:
                errors.append(".github/workflows/verify.yml verification-gate must set required-jobs.")
            else:
                req_jobs = sorted(s.strip() for s in re.split(r"[\s,]+", req_match.group(1)) if s.strip())
                if req_jobs != other_jobs:
                    errors.append(
                        f"verification-gate required-jobs {req_jobs} does not match jobs {other_jobs}."
                    )
            skips_match = re.search(r"^\s{10}allowed-skips:\s*'([^']*)'\s*$", gate, re.M)
            if not skips_match:
                errors.append(".github/workflows/verify.yml verification-gate must set allowed-skips.")
            else:
                try:
                    skips = json.loads(skips_match.group(1))
                except json.JSONDecodeError as exc:
                    errors.append(f"Invalid JSON in verification-gate allowed-skips: {exc}")
                else:
                    if not isinstance(skips, dict) or skips.get("pull_request"):
                        errors.append(
                            "verification-gate allowed-skips must be a mapping and must not allow skips on pull_request."
                        )
                    else:
                        for event_name, skipped_jobs in skips.items():
                            if not isinstance(skipped_jobs, list) or not all(
                                isinstance(j, str) for j in skipped_jobs
                            ):
                                errors.append(
                                    f"verification-gate allowed-skips[{event_name!r}] must be a list of strings."
                                )
                                continue
                            disallowed = set(skipped_jobs) & set(NON_SKIPPABLE_GATE_JOBS)
                            if disallowed:
                                errors.append(
                                    f"verification-gate allowed-skips[{event_name!r}] must not skip {sorted(disallowed)}."
                                )
                        for required_event in ("merge_group", "push", "workflow_dispatch"):
                            if skips.get(required_event) != ["release-candidate"]:
                                errors.append(
                                    f"verification-gate allowed-skips[{required_event!r}] must allow only ['release-candidate']."
                                )

        if "check" in jobs:
            check_block = _job_block(vtext, "check") or ""
            if "astral-sh/setup-uv@" in check_block and not re.search(
                r"^\s*enable-cache:\s*['\"]?false['\"]?\s*$", check_block, re.M
            ):
                errors.append(
                    ".github/workflows/verify.yml check job using setup-uv must set enable-cache: false."
                )

    manual_wf = workflows_dir / "manual.yml"
    if not manual_wf.is_file():
        errors.append("Missing .github/workflows/manual.yml.")
    else:
        mtext = manual_wf.read_text(encoding="utf-8")
        if "build-manual@" not in mtext or not re.search(r"^\s{10}mode:\s*preview\s*$", mtext, re.M):
            errors.append(".github/workflows/manual.yml must invoke build-manual in mode: preview.")

    errors.extend(check_pages_workflows(root))
    errors.extend(check_matrix(root))
    errors.extend(check_candidate(root, github_event))
    errors.extend(check_last_passing(root))
    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run fast deterministic repository, workflow, pin, and link checks."
    )
    parser.add_argument(
        "root",
        nargs="?",
        default=str(Path(__file__).resolve().parents[1]),
        help="Repository root directory to inspect (defaults to this repository).",
    )
    args = parser.parse_args(argv)
    root = Path(args.root).resolve()
    errors = check_repository(root, os.environ.get("GITHUB_EVENT_NAME"))
    if errors:
        print(f"Deterministic checks failed for {root} ({len(errors)} issue(s)):", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        return 1
    print(f"Deterministic checks passed for {root}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
