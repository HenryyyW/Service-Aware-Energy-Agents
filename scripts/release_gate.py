#!/usr/bin/env python3
"""Shared protected-release gate primitives for the SAEA benchmark rerun.

R2 integration (branch ``rebuild/release-candidate-2026-11-23``): Backend B's
authoritative contract (``src/benchmark_contract.py``) is the single source of
truth for the approval, receipt and artifact-set semantics. This module keeps
only the *operational* gate logic that the contract does not cover and
delegates every duplicated schema rule to the contract.

shared contract (authoritative, called through this module):

* ``read_approval`` -- one read of the approval bytes, raw-byte digest;
* ``approval_schema_errors`` / ``approval_identity_errors`` -- the one
  approval schema and its binding to the invocation it authorises;
* ``receipt_errors`` -- the one receipt schema and its binding to its own
  stored approval;
* ``artifact_set_errors`` -- the fail-closed artifact/receipt binding;
* ``approval_path`` -- the canonical approval location outside the checkout.

QA-owned operational gates (not part of the contract):

* plan document parsing and exact inventory derivation per plan/subset;
* the inventory digest (canonical JSON) that the approval binds;
* a git gate (actual HEAD == reviewed commit, clean tree including untracked
  files) that runs before any write or subprocess;
* writes only through exclusive temporary files committed with
  ``os.replace``; symlinked or non-regular targets are rejected;
* the ``baxis_rerun_*`` release namespace is reserved: legacy invocations
  fail closed before any write/launch when their output path touches it,
  lexically, via symlink components, or via its resolved target.

Everything here is stdlib-only. All failures are raised as
:class:`GateError` with a single-line message so callers can reject
malformed input without a traceback.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Optional

try:
    from src import benchmark_contract as bc
except ImportError:  # direct script execution from scripts/
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from src import benchmark_contract as bc

# Re-export shared contract constants for backward compatibility
RECEIPT_REQUIRED_FIELDS = bc.RECEIPT_REQUIRED_FIELDS
APPROVAL_REQUIRED_FIELDS = bc.APPROVAL_REQUIRED_FIELDS

RESERVED_NS_PREFIX = "baxis_rerun_"
PLANS = ("primary", "fallback")
PHASES = ("pooltou", "lmp", "p2p")
# Protected release phases map one-to-one to runner pricing regimes.  The
# supervisor binds the runner flag from this table; an explicit contradictory
# --regime is rejected before any write or child process.
PHASE_REGIMES = {
    "pooltou": "pool_tou",
    "lmp": "lmp",
    "p2p": "p2p",
}
PRIMARY_SUBSETS = ("main", "d_audit")
FALLBACK_SUBSETS = ("all",)
COMMIT_RE = re.compile(r"^[0-9a-f]{40}$")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
CANONICAL_OUTPUT_RE = re.compile(
    r"^baxis_rerun_(?P<phase>pooltou|lmp|p2p)_[A-Za-z0-9]+_"
    r"(?P<short>[0-9a-f]{7})_\d{4}-\d{2}-\d{2}_"
    r"(?P<plan>primary|fallback)$"
)
RUN_ID_RE = re.compile(
    r"^(?P<scenario>scenario_[a-z]+)_(?P<controller>.+)_(?P<seed>\d+)$"
)

PLAN_SCHEMA_VERSION = 1
REQUIRED_MAX_STEPS = 168
REQUIRED_RETRIES = 0
REQUIRED_PYTHON_VERSION = "3.11.17"
DEFAULT_EXPERIMENT_MODULE = "experiments.run_experiment"

# Canonical approval records live outside the checkout in this stable root.
# Tests may override it with a temporary root before creating fixtures.
APPROVAL_ROOT = Path.home() / ".saea-approvals"

CELL_KEYS = frozenset({"scenario_id", "config", "controller", "seed"})

# Artifact-set key prefixes. Produced artifacts are named
# ``<scenario_id>/<run_id>/<file>``; bound inputs are named
# ``<prefix>/<repo-relative path>``. A file that lives outside the checkout
# uses the ``<prefix>_abs/`` form with an absolute path.
INPUT_ARTIFACT_PREFIXES = ("config", "rl_policy", "dataset", "environment")
ABS_ARTIFACT_SUFFIX = "_abs"

# Exact physical artifact set written by ``experiments.run_experiment`` for a
# protected sharing-enabled run. The release receipt binds every file, and
# artifact_set_from_disk rejects both missing files and unexpected physical
# files. Plot bytes are included: they are deterministic release evidence,
# not disposable by-products.
PRODUCED_ARTIFACT_FILES = (
    "result.json",
    "manifest.json",
    "trajectories.jsonl",
    "grid_diagnostics.jsonl",
    "fairness.jsonl",
    "market_results.jsonl",
    "settlement_result.json",
    "pandapower_network.json",
    "failure_history.json",
    "kpis.json",
    "plots/trajectories.png",
    "plots/kpis.png",
    "plots/grid_diagnostics.png",
    "plots/fairness.png",
)


class GateError(Exception):
    """A structured gate failure. The message is one line, safe to print."""


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def sha256_bytes(data: bytes) -> str:
    """SHA-256 of raw bytes (delegated to the shared contract)."""
    return bc.sha256_bytes(data)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def parse_run_id(run_id: str) -> Optional[tuple[str, str, int]]:
    """Split ``<scenario_id>_<controller>_<seed>`` unambiguously.

    Scenario ids and controllers both contain underscores (``scenario_a``,
    ``multi_agent``, ``llm_agent_verified``), so a plain ``split("_")`` is
    wrong. The runtime always uses ``scenario_<letter>`` and a numeric seed.
    """
    match = RUN_ID_RE.match(run_id)
    if match is None:
        return None
    return (
        match.group("scenario"),
        match.group("controller"),
        int(match.group("seed")),
    )


def run_id_for_cell(cell: dict) -> str:
    """The canonical run id of one plan cell."""
    return f"{cell['scenario_id']}_{cell['controller']}_{cell['seed']}"


def invocation_id_for(plan: str, phase: str, subset: str) -> str:
    """Canonical invocation identity: plan:phase:subset."""
    return f"{plan}:{phase}:{subset}"


# --------------------------------------------------------------------------- #
# path / namespace guards
# --------------------------------------------------------------------------- #
def symlink_component_names(path: Path) -> list[str]:
    """Return the path components (of the *lexical* path) that are symlinks."""
    links: list[str] = []
    current = Path(os.path.abspath(path))
    while True:
        parent = current.parent
        if current != parent and os.path.islink(current):
            links.append(str(current))
        if parent == current:
            break
        current = parent
    return links


def reserved_namespace_violations(path: Path) -> list[str]:
    """Violations for letting *path* touch the reserved release namespace.

    Covers a component literally named ``baxis_rerun_*`` anywhere in the
    lexical path, in the resolved (realpath) path, and any symlink component
    that could smuggle a write into the namespace. Legacy mode must fail
    closed on any of these before writing or launching.
    """
    violations: list[str] = []
    absolute = Path(os.path.abspath(path))
    for part in absolute.parts:
        if part.startswith(RESERVED_NS_PREFIX):
            violations.append(
                f"lexical path component '{part}' is in the "
                f"reserved '{RESERVED_NS_PREFIX}*' namespace"
            )
            break
    try:
        resolved = Path(os.path.realpath(absolute))
    except OSError as exc:  # pragma: no cover - realpath rarely fails
        violations.append(f"cannot resolve path: {exc}")
        return violations
    for part in resolved.parts:
        if part.startswith(RESERVED_NS_PREFIX):
            violations.append(
                f"resolved path component '{part}' is in the reserved "
                f"'{RESERVED_NS_PREFIX}*' namespace"
            )
            break
    for link in symlink_component_names(absolute):
        violations.append(f"symlink component in output path: {link}")
    return violations


def canonical_output_name_errors(
    output_dir: Path, phase: str, plan: str, reviewed_commit: str
) -> list[str]:
    """Protected mode must write into the exact canonical namespace."""
    errors: list[str] = []
    name = Path(output_dir).name
    match = CANONICAL_OUTPUT_RE.match(name)
    if match is None:
        errors.append(
            f"protected output dir name '{name}' does not match canonical "
            f"'baxis_rerun_<phase>_<contract>_<shortsha>_<date>_<plan>'"
        )
        return errors
    if match.group("phase") != phase:
        errors.append(f"canonical name phase '{match.group('phase')}' != {phase}")
    if match.group("plan") != plan:
        errors.append(f"canonical name plan '{match.group('plan')}' != {plan}")
    if match.group("short") != reviewed_commit[:7]:
        errors.append(
            f"canonical name short SHA '{match.group('short')}' != "
            f"{reviewed_commit[:7]}"
        )
    for violation in reserved_namespace_violations(output_dir):
        if "symlink" in violation:
            errors.append(violation)
    return errors


# --------------------------------------------------------------------------- #
# atomic, symlink-safe writes
# --------------------------------------------------------------------------- #
def _reject_bad_target(path: Path) -> None:
    if os.path.lexists(path):
        if os.path.islink(path):
            raise GateError(f"refusing to write: {path} is a symlink")
        if not os.path.isfile(path):
            raise GateError(f"refusing to write: {path} is not a regular file")


def atomic_write_bytes(path: Path, data: bytes) -> None:
    """Write *data* to *path* via an exclusive temp file + ``os.replace``.

    The temp file is created with ``O_EXCL`` semantics (``mkstemp``) in the
    destination directory, so a predictable ``<name>.tmp`` symlink can never
    be followed. An existing symlink or non-regular-file target is rejected.
    """
    path = Path(path)
    if path.parent:
        path.parent.mkdir(parents=True, exist_ok=True)
    _reject_bad_target(path)
    for component in symlink_component_names(Path(os.path.abspath(path.parent))):
        raise GateError(f"refusing to write under symlink component: {component}")
    handle, tmp_name = tempfile.mkstemp(
        dir=str(path.parent or "."), prefix=f".{path.name}.", suffix=".tmp"
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(handle, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp_path, path)
    except BaseException:
        try:
            tmp_path.unlink()
        except OSError:  # pragma: no cover - best effort cleanup
            pass
        raise


def atomic_write_json(path: Path, payload: object) -> None:
    atomic_write_bytes(
        path, json.dumps(payload, indent=2, sort_keys=True).encode("utf-8") + b"\n"
    )


def atomic_write_text(path: Path, text: str) -> None:
    atomic_write_bytes(path, text.encode("utf-8"))


# --------------------------------------------------------------------------- #
# plan document
# --------------------------------------------------------------------------- #
def _validate_cell(cell: object, where: str) -> list[str]:
    errors: list[str] = []
    if not isinstance(cell, dict):
        return [f"{where}: cell is not an object"]
    keys = set(cell)
    missing = CELL_KEYS - keys
    extra = keys - CELL_KEYS
    if missing:
        errors.append(f"{where}: missing cell keys {sorted(missing)}")
    if extra:
        errors.append(f"{where}: unexpected cell keys {sorted(extra)}")
    if not isinstance(cell.get("scenario_id"), str) or not cell.get("scenario_id"):
        errors.append(f"{where}: scenario_id must be a non-empty string")
    config = cell.get("config")
    if not isinstance(config, str) or not config or Path(config).is_absolute():
        errors.append(f"{where}: config must be a repo-relative path")
    elif ".." in Path(config).parts:
        errors.append(f"{where}: config must not escape the repo: {config}")
    if not isinstance(cell.get("controller"), str) or not cell.get("controller"):
        errors.append(f"{where}: controller must be a non-empty string")
    if not _is_int(cell.get("seed")):
        errors.append(f"{where}: seed must be an integer")
    return errors


def load_plan_file(path: Path) -> dict:
    """Parse and structurally validate the machine-readable run plan."""
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        raise GateError(f"plan file not found: {path}")
    except OSError as exc:
        raise GateError(f"plan file unreadable: {exc}")
    try:
        doc = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise GateError(f"plan file is not valid UTF-8 JSON: {exc}")
    if not isinstance(doc, dict):
        raise GateError("plan file must be a JSON object")
    if doc.get("schema_version") != PLAN_SCHEMA_VERSION:
        raise GateError(
            f"plan schema_version {doc.get('schema_version')!r} != {PLAN_SCHEMA_VERSION}"
        )
    if not isinstance(doc.get("plan_id"), str) or not doc.get("plan_id"):
        raise GateError("plan plan_id must be a non-empty string")
    if not COMMIT_RE.match(str(doc.get("reviewed_commit", ""))):
        raise GateError("plan reviewed_commit must be a 40-hex SHA")
    if not SHA256_RE.match(str(doc.get("environment_lock_sha256", ""))):
        raise GateError("plan environment_lock_sha256 must be a 64-hex digest")
    subsets = doc.get("subsets")
    if not isinstance(subsets, dict):
        raise GateError("plan subsets must be an object")
    for plan_name in PLANS:
        plan_subsets = subsets.get(plan_name)
        if not isinstance(plan_subsets, dict):
            raise GateError(f"plan subsets.{plan_name} must be an object")
        expected = FALLBACK_SUBSETS if plan_name == "fallback" else PRIMARY_SUBSETS
        for subset_name in plan_subsets:
            if subset_name not in expected:
                raise GateError(
                    f"plan subsets.{plan_name}.{subset_name}: subset not allowed "
                    f"for plan '{plan_name}' (allowed: {', '.join(expected)})"
                )
    return doc


def derive_inventory(
    plan_doc: dict, plan: str, phase: str, subset: str
) -> tuple[list[dict], list[str]]:
    """Exact inventory cells for (plan, phase, subset) from the plan document.

    Any subset whose inventory is declared ``null`` is reported as *pending
    owner confirmation* (a fail-closed state, not an empty matrix).
    """
    errors: list[str] = []
    if plan not in PLANS:
        errors.append(f"unknown plan '{plan}'")
        return [], errors
    if phase not in PHASES:
        errors.append(f"unknown phase '{phase}'")
        return [], errors
    allowed = FALLBACK_SUBSETS if plan == "fallback" else PRIMARY_SUBSETS
    if subset not in allowed:
        errors.append(
            f"plan '{plan}' accepts only subset {', '.join(allowed)} "
            f"(got '{subset}')"
        )
        return [], errors
    entry = plan_doc.get("subsets", {}).get(plan, {}).get(subset)
    if entry is None:
        errors.append(
            f"plan subsets.{plan}.{subset} has no inventory yet: inventory "
            f"pending owner confirmation"
        )
        return [], errors
    if isinstance(entry, dict):  # subset metadata wrapper, e.g. {"cells": [...]}
        entry = entry.get("cells")
    if not isinstance(entry, list) or not entry:
        errors.append(
            f"plan subsets.{plan}.{subset}: inventory must be a non-empty list"
        )
        return [], errors
    cells: list[dict] = []
    seen: set[str] = set()
    for index, cell in enumerate(entry):
        cell_errors = _validate_cell(cell, f"subsets.{plan}.{subset}[{index}]")
        if cell_errors:
            errors.extend(cell_errors)
            continue
        run_id = run_id_for_cell(cell)
        if run_id in seen:
            errors.append(f"subsets.{plan}.{subset}[{index}]: duplicate cell {run_id}")
        seen.add(run_id)
        cells.append(dict(cell))
    return cells, errors


def inventory_digest(cells: list[dict]) -> str:
    """Canonical digest of one exact inventory (the approval binds this)."""
    return bc.sha256_bytes(bc.canonical_json_bytes(cells))


def expected_approval_identity(
    *,
    plan: str,
    phase: str,
    subset: str,
    plan_id: str,
    reviewed_commit: str,
    inventory_sha256: str,
    output_dir: Path,
    environment_lock_sha256: str,
    input_bindings: dict,
    max_steps: int = REQUIRED_MAX_STEPS,
    retries: int = REQUIRED_RETRIES,
    python_version: str = REQUIRED_PYTHON_VERSION,
    experiment_module: str = DEFAULT_EXPERIMENT_MODULE,
) -> dict:
    """The one invocation identity an approval must carry (shared by all tools).

    The comparison itself is the shared contract's
    ``approval_identity_errors``; this helper only assembles the expected
    identity so the supervisor, preflight and the downstream verifiers can
    never drift apart. ``input_bindings`` is mandatory: an approval that does
    not bind the exact launch bytes cannot authorise a protected invocation.
    """
    return {
        "plan": plan,
        "phase": phase,
        "subset": subset,
        "plan_id": plan_id,
        "reviewed_commit": reviewed_commit,
        "inventory_sha256": inventory_sha256,
        "output_dir": str(Path(os.path.abspath(output_dir))),
        "max_steps": max_steps,
        "retries": retries,
        "python_version": python_version,
        "environment_lock_sha256": environment_lock_sha256,
        "experiment_module": experiment_module,
        "input_bindings": input_bindings,
    }


def interpreter_version_errors(
    python_executable: str, expected_version: str
) -> list[str]:
    """The launch interpreter must be the reviewed interpreter.

    The approval binds an interpreter *version*; the supervisor therefore has
    to run under that interpreter and launch the cells with it. Both halves
    are checked here (no subprocess: the running interpreter is inspected).
    """
    errors: list[str] = []
    try:
        running = platform.python_version()
    except Exception as exc:  # pragma: no cover - platform always answers
        errors.append(f"cannot determine the running interpreter version: {exc}")
        running = ""
    if running != expected_version:
        errors.append(
            f"running interpreter Python {running} != approval-bound "
            f"{expected_version}"
        )
    try:
        launch = Path(python_executable).resolve()
        current = Path(sys.executable).resolve()
    except OSError as exc:  # pragma: no cover - resolve rarely fails
        errors.append(f"cannot resolve the launch interpreter: {exc}")
        return errors
    if launch != current:
        errors.append(
            f"protected mode launches '{launch}' but the gate runs under "
            f"'{current}'; the approval binds one reviewed interpreter"
        )
    return errors


# --------------------------------------------------------------------------- #
# approval documents (shared contract: schema, identity, canonical location)
# --------------------------------------------------------------------------- #
@dataclass
class ApprovalRecord:
    path: str
    sha256: str
    doc: dict


def approval_schema_errors(
    payload: object,
    checkout_root: Optional[Path] = None,
    require_fallback_for: Optional[str] = None,
) -> list[str]:
    """Shared-contract approval schema (Backend B's contract is authoritative).

    The QA gate adds only invocation-domain checks that are not part of the
    shared schema: plan/phase/subset enums. The exact key set, required
    fields, input-binding shape and fallback policy all come from
    ``src.benchmark_contract``.
    """
    errors: list[str] = list(
        bc.approval_schema_errors(
            payload,
            checkout_root=None if checkout_root is None else str(checkout_root),
            require_fallback_for=require_fallback_for,
        )
    )
    if isinstance(payload, dict):
        plan = payload.get("plan")
        if plan is not None and plan not in PLANS:
            errors.append(f"approval.plan '{plan}' not in {list(PLANS)}")
        phase = payload.get("phase")
        if phase is not None and phase not in PHASES:
            errors.append(f"approval.phase '{phase}' not in {list(PHASES)}")
        subset = payload.get("subset")
        if subset is not None:
            allowed_subsets = (
                FALLBACK_SUBSETS if plan == "fallback" else PRIMARY_SUBSETS
            )
            if subset not in allowed_subsets:
                errors.append(
                    f"approval.subset '{subset}' not allowed for plan '{plan}' "
                    f"(allowed: {', '.join(allowed_subsets)})"
                )
    return errors


def approval_identity_errors(
    approval: object,
    expected: object,
    *,
    approval_sha256: Optional[str] = None,
    expected_sha256: Optional[str] = None,
) -> list[str]:
    """Shared-contract binding between an approval and the invocation it allows."""
    return bc.approval_identity_errors(
        approval,
        expected,
        approval_sha256=approval_sha256,
        expected_sha256=expected_sha256,
    )


def receipt_errors(
    receipt: object,
    approval: object = None,
    approval_sha256: Optional[str] = None,
    require_completed: bool = True,
    checkout_root: Optional[Path] = None,
) -> list[str]:
    """Shared-contract receipt schema and its binding to its own approval."""
    return bc.receipt_errors(
        receipt,
        approval=approval,
        approval_sha256=approval_sha256,
        require_completed=require_completed,
        checkout_root=None if checkout_root is None else str(checkout_root),
    )


def artifact_set_errors(
    artifact_set: object,
    receipt: object = None,
    approval: object = None,
    approval_sha256: Optional[str] = None,
    expected_artifacts: Optional[Iterable[str]] = None,
    checkout_root: Optional[Path] = None,
) -> list[str]:
    """Shared-contract artifact-set/receipt binding (fail closed, no auto-seal)."""
    return bc.artifact_set_errors(
        artifact_set,
        receipt=receipt,
        approval=approval,
        approval_sha256=approval_sha256,
        expected_artifacts=expected_artifacts,
        checkout_root=None if checkout_root is None else str(checkout_root),
    )


def read_approval(path: Path) -> tuple[dict, str]:
    """Read an approval exactly once (shared contract): payload + byte digest."""
    try:
        return bc.read_approval(path)
    except FileNotFoundError as exc:
        raise GateError(f"approval file not found: {path}") from exc
    except OSError as exc:
        raise GateError(f"approval file unreadable: {exc}") from exc
    except ValueError as exc:
        raise GateError(str(exc)) from exc


def approval_location_errors(
    approval_path: Path,
    worktree_root: Path,
    *,
    plan: str,
    phase: str,
    subset: str,
    approval_id: str,
    approval_root: Optional[Path] = None,
) -> list[str]:
    """The approval must live at the canonical location outside the checkout.

    The layout comes from the shared contract
    (``<root>/<plan>/<phase>/<subset>/<approval_id>.json``). The root is
    supplied explicitly by the caller because deriving it from the supplied
    path would make any path self-canonical. It must be outside the worktree,
    so one invocation has exactly one approval record and it can never live
    inside the checkout it authorises.
    """
    absolute = Path(os.path.abspath(approval_path))
    root = Path(os.path.abspath(approval_root or APPROVAL_ROOT))
    try:
        expected = bc.approval_path(
            plan,
            phase,
            subset,
            approval_id,
            approval_root=str(root),
            checkout_root=str(worktree_root),
        )
    except ValueError as exc:
        return [f"approval file {absolute} is not at a canonical location: {exc}"]
    if os.path.normcase(expected) != os.path.normcase(str(absolute)):
        return [
            f"approval file {absolute} does not match the canonical approval "
            f"location {expected} "
            f"(<root>/{plan}/{phase}/{subset}/{approval_id}.json outside the "
            f"checkout)"
        ]
    return []


def approval_path_errors(approval_path: Path, worktree_root: Path) -> list[str]:
    """The approval record must live outside the worktree (lexical + real)."""
    errors: list[str] = []
    lexical = Path(os.path.abspath(approval_path))
    worktree = Path(os.path.abspath(worktree_root))
    try:
        if Path(os.path.commonpath([str(lexical), str(worktree)])) == worktree:
            errors.append(
                f"approval file {lexical} is inside the worktree {worktree}; "
                f"approval records must live outside the worktree"
            )
    except ValueError:
        pass  # different drives -> cannot be inside
    real_approval = Path(os.path.realpath(lexical))
    real_worktree = Path(os.path.realpath(worktree))
    try:
        if (
            Path(os.path.commonpath([str(real_approval), str(real_worktree)]))
            == real_worktree
        ):
            errors.append(
                f"approval file resolves to {real_approval}, inside the "
                f"worktree {real_worktree} (symlink alias rejected)"
            )
    except ValueError:
        pass
    return errors


def load_approval(
    approval_path: Path,
    worktree_root: Path,
    *,
    approval_root: Optional[Path] = None,
) -> ApprovalRecord:
    """Read the approval exactly once and validate it with the shared contract.

    The bytes are read a single time (shared contract ``read_approval``); the
    SHA-256 digest of exactly those bytes is the only approval identity
    downstream code may compare against (single-read digest).
    """
    placement = approval_path_errors(approval_path, worktree_root)
    if placement:
        raise GateError("; ".join(placement))
    doc, digest = read_approval(approval_path)
    errors = approval_schema_errors(doc, checkout_root=worktree_root)
    if errors:
        raise GateError("; ".join(errors))
    location = approval_location_errors(
        approval_path,
        worktree_root,
        plan=str(doc.get("plan")),
        phase=str(doc.get("phase")),
        subset=str(doc.get("subset")),
        approval_id=str(doc.get("approval_id")),
        approval_root=approval_root,
    )
    if location:
        raise GateError("; ".join(location))
    return ApprovalRecord(
        path=str(Path(os.path.abspath(approval_path))), sha256=digest, doc=doc
    )


# --------------------------------------------------------------------------- #
# receipts (shared contract schema + on-disk byte re-binding)
# --------------------------------------------------------------------------- #
def load_json(path: Path) -> Optional[dict]:
    """Load a JSON object, or None when it is missing/unreadable/not an object."""
    try:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    return payload if isinstance(payload, dict) else None


def release_artifact_errors(
    run_dir: Path,
    *,
    expected_commit: str,
    expected_pricing_regime: Optional[str] = None,
    expected_python_version: str = REQUIRED_PYTHON_VERSION,
    expected_run_id: Optional[str] = None,
    expected_scenario_id: Optional[str] = None,
    expected_random_seed: Optional[int] = None,
) -> list[str]:
    """Validate one writer-shaped result/manifest through the shared contract.

    ``result.json`` and ``manifest.json`` are always required.  When the
    writer also emitted both release companions (``settlement_result.json``
    and ``market_results.jsonl``), the complete bundle is reconciled with
    ``src.benchmark_contract.reconcile_release_artifacts``.  Otherwise the
    exact result/manifest checks that apply are delegated to
    ``validate_result_artifact``.  No local release schema is duplicated here.
    """
    run_dir = Path(run_dir)
    errors: list[str] = []
    result_path = run_dir / "result.json"
    manifest_path = run_dir / "manifest.json"

    result = load_json(result_path)
    if result is None:
        errors.append(
            f"result.json missing, empty, unreadable or malformed: {result_path}"
        )
    manifest = load_json(manifest_path)
    if manifest is None:
        errors.append(
            f"manifest.json missing, empty, unreadable or malformed: {manifest_path}"
        )
    if result is None or manifest is None:
        return errors

    if expected_run_id is not None and result.get("run_id") != expected_run_id:
        errors.append(
            f"result.run_id {result.get('run_id')!r} != planned {expected_run_id!r}"
        )
    if (
        expected_scenario_id is not None
        and result.get("scenario_id") != expected_scenario_id
    ):
        errors.append(
            f"result.scenario_id {result.get('scenario_id')!r} != "
            f"planned {expected_scenario_id!r}"
        )
    if (
        expected_random_seed is not None
        and result.get("random_seed") != expected_random_seed
    ):
        errors.append(
            f"result.random_seed {result.get('random_seed')!r} != "
            f"planned {expected_random_seed!r}"
        )

    settlement_path = run_dir / "settlement_result.json"
    market_path = run_dir / "market_results.jsonl"
    settlement = load_json(settlement_path) if settlement_path.is_file() else None
    market_rows: list[dict] = []
    market_error: Optional[str] = None
    if market_path.is_file():
        try:
            for line_number, line in enumerate(
                market_path.read_text(encoding="utf-8").splitlines(), start=1
            ):
                if not line.strip():
                    continue
                row = json.loads(line)
                if not isinstance(row, dict):
                    market_error = (
                        f"market_results.jsonl:{line_number} must be a JSON object"
                    )
                    break
                market_rows.append(row)
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            market_error = f"market_results.jsonl unreadable/corrupt: {exc}"
    if market_error:
        errors.append(market_error)

    if settlement_path.is_file() and settlement is None:
        errors.append(f"settlement_result.json unreadable/corrupt: {settlement_path}")

    if settlement is not None and market_path.is_file() and market_error is None:
        errors.extend(
            bc.reconcile_release_artifacts(
                result=result,
                manifest=manifest,
                settlement=settlement,
                market_results=market_rows,
                expected_commit=expected_commit,
                expected_python_version=expected_python_version,
                expected_pricing_regime=expected_pricing_regime,
            )
        )
    else:
        errors.extend(
            bc.validate_result_artifact(
                result,
                manifest=manifest,
                expected_commit=expected_commit,
                expected_python_version=expected_python_version,
                expected_pricing_regime=expected_pricing_regime,
            )
        )
    return errors


def artifact_key(prefix: str, path: Path, repo_root: Path) -> str:
    """The artifact-set key of one bound input file.

    Files inside the checkout are keyed repo-relative
    (``config/configs/m1/pool_tou/scenario_d.yaml``); files outside it use
    the ``<prefix>_abs/`` form with an absolute path.
    """
    absolute = Path(os.path.abspath(path))
    root = Path(os.path.abspath(repo_root))
    try:
        relative = absolute.relative_to(root)
    except ValueError:
        return f"{prefix}{ABS_ARTIFACT_SUFFIX}/{absolute.as_posix()}"
    return f"{prefix}/{relative.as_posix()}"


def artifact_path_from_key(key: str, repo_root: Path) -> Optional[Path]:
    """Resolve an artifact-set key back to a file (None for unknown keys)."""
    prefix, separator, remainder = key.partition("/")
    if not separator:
        return None
    if prefix.endswith(ABS_ARTIFACT_SUFFIX):
        return Path(remainder)
    if prefix not in INPUT_ARTIFACT_PREFIXES:
        return None
    return Path(repo_root) / remainder


def is_input_artifact_key(key: str) -> bool:
    """True when *key* names a bound input (config/policy/dataset) file."""
    prefix = key.partition("/")[0]
    return prefix in INPUT_ARTIFACT_PREFIXES or prefix.endswith(ABS_ARTIFACT_SUFFIX)


def artifact_set_from_disk(
    output_dir: Path,
    cells: list[dict],
    repo_root: Path,
    *,
    receipt: Optional[dict] = None,
    bound_inputs: Optional[Iterable[tuple[str, Path]]] = None,
) -> tuple[dict, list[str]]:
    """Digests of every artifact and bound input of one invocation.

    Produced artifacts are named ``<scenario_id>/<run_id>/<file>`` relative to
    *output_dir*. Bound inputs are named ``config/<repo-relative>`` (or the
    analogous ``rl_policy``/``environment``/``dataset`` prefix) and are
    re-hashed from their real bytes. The same names are used by the receipt
    writer and by every verifier, so the shared contract can compare the two
    sets exactly.

    When *receipt* is supplied, its recorded input keys are also re-hashed.
    This is deliberate: a receipt may bind more than one config or policy,
    while Backend B's receipt schema exposes only one summary config/policy
    pair. The exact artifact map remains the authoritative two-way binding.

    This function also enumerates all physical files in each run directory
    and rejects:
    - Extra files not in PRODUCED_ARTIFACT_FILES
    - Symlinks and non-regular files
    - Unplanned run/scenario directories
    """
    hashes: dict[str, str] = {}
    errors: list[str] = []
    expected_files = set(PRODUCED_ARTIFACT_FILES)

    # Collect all planned run directories
    planned_run_dirs: set[tuple[str, str]] = set()
    for cell in cells:
        run_id = run_id_for_cell(cell)
        planned_run_dirs.add((cell["scenario_id"], run_id))

    # Check for unplanned scenario directories
    if output_dir.exists():
        for scenario_dir in output_dir.iterdir():
            if not scenario_dir.is_dir():
                continue
            scenario_id = scenario_dir.name
            # Check for unplanned run directories (skip known non-run dirs like logs/)
            for run_dir in scenario_dir.iterdir():
                if not run_dir.is_dir():
                    # Non-directories at scenario level (e.g., logs/ files) are not run dirs
                    continue
                run_id = run_dir.name
                if (scenario_id, run_id) not in planned_run_dirs:
                    errors.append(f"unplanned run directory: {scenario_id}/{run_id}")
                    continue
                # Enumerate all physical files in this run directory (recursive, files only)
                for file_path in run_dir.rglob("*"):
                    if not file_path.is_file():
                        # Skip directories (like plots/) and symlinks
                        if file_path.is_symlink():
                            errors.append(f"symlink not allowed in artifact set: {scenario_id}/{run_id}/{file_path.relative_to(run_dir)}")
                        continue
                    rel_path = file_path.relative_to(run_dir)
                    rel_str = str(rel_path).replace("\\", "/")  # Normalize for Windows
                    if rel_str not in expected_files:
                        errors.append(f"unexpected artifact file: {scenario_id}/{run_id}/{rel_str}")

    for cell in cells:
        run_id = run_id_for_cell(cell)
        run_dir = Path(output_dir) / cell["scenario_id"] / run_id
        for name in PRODUCED_ARTIFACT_FILES:
            key = f"{cell['scenario_id']}/{run_id}/{name}"
            path = run_dir / name
            if not path.is_file():
                errors.append(f"artifact {key} is missing")
                continue
            if path.is_symlink():
                errors.append(f"artifact {key} is a symlink (not allowed)")
                continue
            hashes[key] = sha256_file(path)
    inputs: list[tuple[str, Path]] = list(bound_inputs or [])
    receipt_bindings = (receipt or {}).get("input_bindings")
    if isinstance(receipt_bindings, dict):
        for key, binding in receipt_bindings.items():
            if not isinstance(key, str) or not isinstance(binding, dict):
                continue
            path_value = binding.get("path")
            if not isinstance(path_value, str) or not path_value:
                errors.append(f"receipt input binding '{key}' has no path")
                continue
            inputs.append((key, Path(path_value)))
    bound = (receipt or {}).get("artifact_hashes")
    if isinstance(bound, dict):
        for key in bound:
            if key in hashes or not is_input_artifact_key(str(key)):
                continue
            path = artifact_path_from_key(str(key), repo_root)
            if path is None:
                errors.append(f"receipt artifact key '{key}' is not resolvable")
                continue
            inputs.append((str(key), path))
    for key, path in inputs:
        if key in hashes:
            continue
        if not path.is_file():
            errors.append(f"artifact {key} is unreadable/missing ({path})")
            continue
        hashes[key] = sha256_file(path)
    return hashes, errors


def cells_for_receipt(plan_doc: dict, receipt: dict) -> tuple[list[dict], list[str]]:
    """The planned inventory cells a receipt claims to cover."""
    return derive_inventory(
        plan_doc,
        str(receipt.get("plan")),
        str(receipt.get("phase")),
        str(receipt.get("subset")),
    )


def stored_receipt_errors(
    receipt_path: Path,
    *,
    repo_root: Path,
    output_dir: Path,
    cells: list[dict],
    expected_approval: Optional[dict] = None,
    bound_inputs: Optional[Iterable[tuple[str, Path]]] = None,
    approval_root: Optional[Path] = None,
) -> tuple[list[str], Optional[dict]]:
    """Harden one stored receipt against the shared contract and the real bytes.

    * the receipt must satisfy the shared contract schema and bind its own
      stored approval (the approval file is re-read once and its raw-byte
      digest recomputed, so tampering with either side is rejected);
    * the artifact set rebuilt from disk must match the receipt exactly
      (shared contract ``artifact_set_errors``): a missing artifact, an extra
      artifact or a changed byte fails closed;
    * the recorded run ids must be exactly the planned inventory;
    * *expected_approval* (when given) is the invocation identity the
      approval must still match.
    """
    receipt = load_json(Path(receipt_path))
    if receipt is None:
        return [f"receipt {receipt_path} unreadable/corrupt"], None
    approval_path = receipt.get("approval_path")
    if not isinstance(approval_path, str) or not approval_path:
        return ["receipt.approval_path is required"], receipt
    approval_file = Path(approval_path)
    if not approval_file.is_absolute():
        approval_file = Path(repo_root) / approval_file
    try:
        approval, approval_digest = read_approval(approval_file)
    except GateError as exc:
        return [f"receipt's stored approval identity failed: {exc}"], receipt
    location_errors = approval_location_errors(
        approval_file,
        repo_root,
        plan=str(approval.get("plan")),
        phase=str(approval.get("phase")),
        subset=str(approval.get("subset")),
        approval_id=str(approval.get("approval_id")),
        approval_root=approval_root,
    )

    errors: list[str] = list(location_errors)
    errors.extend(
        receipt_errors(
            receipt,
            approval=approval,
            approval_sha256=approval_digest,
            checkout_root=repo_root,
        )
    )
    if expected_approval is not None:
        errors.extend(
            approval_identity_errors(
                approval,
                expected_approval,
                approval_sha256=approval_digest,
            )
        )

    planned_run_ids = [run_id_for_cell(cell) for cell in cells]
    recorded_run_ids = receipt.get("run_ids")
    if isinstance(recorded_run_ids, list):
        if sorted(str(item) for item in recorded_run_ids) != sorted(planned_run_ids):
            errors.append(
                "receipt.run_ids do not match the planned inventory "
                f"(planned {len(planned_run_ids)} cell(s), receipt records "
                f"{len(recorded_run_ids)})"
            )

    bound_input_list = list(bound_inputs or [])
    hashes, hash_errors = artifact_set_from_disk(
        output_dir,
        cells,
        repo_root,
        receipt=receipt,
        bound_inputs=bound_input_list,
    )
    errors.extend(hash_errors)
    artifact_set: dict = {"artifacts": hashes, "receipt": receipt}
    for key in (
        "invocation_id",
        "phase",
        "subset",
        "plan_id",
        "reviewed_commit",
        "run_ids",
    ):
        if key in receipt:
            artifact_set[key] = receipt[key]
    expected_artifacts = set(expected_artifact_names(cells))
    expected_artifacts.update(key for key, _path in bound_input_list)
    receipt_input_bindings = receipt.get("input_bindings")
    if isinstance(receipt_input_bindings, dict):
        expected_artifacts.update(str(key) for key in receipt_input_bindings)
    errors.extend(
        artifact_set_errors(
            artifact_set,
            receipt=receipt,
            approval=approval,
            approval_sha256=approval_digest,
            expected_artifacts=expected_artifacts,
            checkout_root=repo_root,
        )
    )

    # A receipt may bind the right bytes and still describe an artifact that
    # the authoritative release contract rejects.  Validate the actual
    # writer-shaped result/manifest before treating the invocation as an
    # idempotent complete repeat.
    phase = str(receipt.get("phase") or "")
    expected_regime = PHASE_REGIMES.get(phase)
    expected_python = str(approval.get("python_version") or REQUIRED_PYTHON_VERSION)
    for cell in cells:
        run_id = run_id_for_cell(cell)
        run_dir = Path(output_dir) / cell["scenario_id"] / run_id
        errors.extend(
            release_artifact_errors(
                run_dir,
                expected_commit=str(receipt.get("reviewed_commit") or ""),
                expected_pricing_regime=expected_regime,
                expected_python_version=expected_python,
                expected_run_id=run_id,
                expected_scenario_id=cell["scenario_id"],
                expected_random_seed=cell["seed"],
            )
        )
    # De-duplicate while preserving order (the contract is checked twice:
    # once directly and once through the artifact-set binding).
    unique: list[str] = []
    for error in errors:
        if error not in unique:
            unique.append(error)
    return unique, receipt


def expected_artifact_names(cells: list[dict]) -> list[str]:
    """The exact produced-artifact names required for one inventory.

    For protected sharing-enabled phases (pooltou, lmp, p2p), this includes
    all physical artifacts the writer produces. For disabled-sharing phases
    (tou_solo), settlement_result.json is absent but market_results.jsonl
    still exists (empty).
    """
    names: list[str] = []
    for cell in cells:
        run_id = run_id_for_cell(cell)
        base = f"{cell['scenario_id']}/{run_id}"
        for name in PRODUCED_ARTIFACT_FILES:
            names.append(f"{base}/{name}")
        # Plots are optional for receipt sealing (not required)
        # for name in PLOT_ARTIFACT_FILES:
        #     names.append(f"{base}/{name}")
    return names


def bound_input_paths(
    cells: list[dict],
    repo_root: Path,
    *,
    policy_paths: Optional[dict[str, Path]] = None,
    plan_doc: Optional[dict] = None,
) -> list[tuple[str, Path]]:
    """Every config/policy/environment/dataset file used by one inventory."""
    bindings: list[tuple[str, Path]] = []
    seen: set[str] = set()

    def add(prefix: str, path: Path) -> None:
        key = artifact_key(prefix, path, repo_root)
        if key not in seen:
            seen.add(key)
            bindings.append((key, path))

    for cell in cells:
        add("config", Path(repo_root) / cell["config"])
    for cell in cells:
        if cell.get("controller") != "rl":
            continue
        path = (policy_paths or {}).get(cell["scenario_id"])
        if path is not None:
            add("rl_policy", Path(path))
    add("environment", Path(repo_root) / "uv.lock")
    dataset_rel = (plan_doc or {}).get("dataset_path")
    if isinstance(dataset_rel, str) and dataset_rel:
        add("dataset", Path(repo_root) / dataset_rel)
    return bindings


def bound_input_bindings(
    cells: list[dict],
    repo_root: Path,
    *,
    policy_paths: Optional[dict[str, Path]] = None,
    plan_doc: Optional[dict] = None,
) -> list[tuple[str, Path]]:
    """Every config/policy/environment/dataset input bound by one inventory."""
    return bound_input_paths(
        cells,
        repo_root,
        policy_paths=policy_paths,
        plan_doc=plan_doc,
    )


def input_binding_map(
    cells: list[dict],
    repo_root: Path,
    *,
    policy_paths: Optional[dict[str, Path]] = None,
    plan_doc: Optional[dict] = None,
) -> tuple[dict[str, dict[str, str]], list[str]]:
    """Hash the current launch inputs into the shared-contract binding shape.

    The returned mapping is the exact map an approval must carry and the
    receipt must copy. Paths are absolute and digests are computed from the
    current bytes. A missing/unreadable input is an error and is never
    represented with a placeholder digest.
    """
    bindings: dict[str, dict[str, str]] = {}
    errors: list[str] = []
    for key, path in bound_input_paths(
        cells,
        repo_root,
        policy_paths=policy_paths,
        plan_doc=plan_doc,
    ):
        try:
            digest = sha256_file(path)
        except OSError as exc:
            errors.append(f"launch input {key} is unreadable ({path}): {exc}")
            continue
        bindings[key] = {
            "path": str(Path(os.path.abspath(path))),
            "sha256": digest,
        }
    return bindings, errors


def approval_input_binding_errors(
    approval: dict,
    current: dict[str, dict[str, str]],
) -> list[str]:
    """Compare current launch-input bytes with the approval before launch."""
    errors: list[str] = []
    approved = approval.get("input_bindings")
    if not isinstance(approved, dict):
        return ["approval.input_bindings is required"]
    approved_keys = set(approved)
    current_keys = set(current)
    for key in sorted(approved_keys - current_keys):
        errors.append(f"approval input binding '{key}' is not a current launch input")
    for key in sorted(current_keys - approved_keys):
        errors.append(f"launch input '{key}' is missing from approval.input_bindings")
    for key in sorted(approved_keys & current_keys):
        approved_binding = approved.get(key)
        current_binding = current.get(key)
        if not isinstance(approved_binding, dict):
            errors.append(f"approval input binding '{key}' must be an object")
            continue
        if not isinstance(current_binding, dict):
            errors.append(f"current launch input '{key}' must be an object")
            continue
        approved_path = Path(os.path.abspath(str(approved_binding.get("path", ""))))
        current_path = Path(os.path.abspath(str(current_binding.get("path", ""))))
        if os.path.normcase(str(approved_path)) != os.path.normcase(str(current_path)):
            errors.append(f"approval input binding '{key}' path does not match")
        if approved_binding.get("sha256") != current_binding.get("sha256"):
            errors.append(
                f"approval input binding '{key}' SHA-256 does not match current bytes"
            )
    return errors


def config_binding(
    cells: list[dict],
    repo_root: Path,
    *,
    input_bindings: Optional[dict[str, dict[str, str]]] = None,
) -> tuple[Path, str]:
    """The receipt's summary config binding.

    Backend B's receipt schema exposes one summary config pair. When an
    authoritative input-binding map is supplied, the summary is selected from
    that map so it cannot drift from the approval.
    """
    if not cells:
        raise GateError("cannot bind a config for an empty inventory")
    if input_bindings:
        for key, binding in input_bindings.items():
            if key.startswith("config/"):
                return Path(binding["path"]), binding["sha256"]
        raise GateError("input bindings contain no config binding")
    path = Path(repo_root) / cells[0]["config"]
    return path, sha256_file(path)


def policy_binding(
    cells: list[dict],
    repo_root: Path,
    *,
    policy_paths: Optional[dict[str, Path]] = None,
    input_bindings: Optional[dict[str, dict[str, str]]] = None,
) -> tuple[Path, str]:
    """The receipt's summary policy binding.

    If RL cells have policies, the first RL policy is the summary. Otherwise
    the mandatory environment lock is the summary. With an authoritative
    input-binding map, the pair is copied directly from that map.
    """
    if input_bindings:
        policies = policy_paths or {}
        rl_cells = [cell for cell in cells if cell.get("controller") == "rl"]
        if rl_cells:
            scenario_id = rl_cells[0]["scenario_id"]
            path = policies.get(scenario_id)
            if path is None:
                raise GateError(f"RL policy for {scenario_id} is not bound")
            key = artifact_key("rl_policy", Path(path), repo_root)
            binding = input_bindings.get(key)
            if binding is None:
                raise GateError(f"RL policy binding '{key}' is missing")
            return Path(binding["path"]), binding["sha256"]
        for key, binding in input_bindings.items():
            if key.startswith("environment/"):
                return Path(binding["path"]), binding["sha256"]
        raise GateError("input bindings contain no environment policy binding")

    policies = policy_paths or {}
    rl_cells = [cell for cell in cells if cell.get("controller") == "rl"]
    if rl_cells:
        scenario_id = rl_cells[0]["scenario_id"]
        path = policies.get(scenario_id)
        if path is None:
            raise GateError(f"RL policy for {scenario_id} is not bound")
        return Path(path), sha256_file(Path(path))
    path = Path(repo_root) / "uv.lock"
    return path, sha256_file(path)


def receipt_payload(
    *,
    plan: str,
    phase: str,
    subset: str,
    plan_id: str,
    reviewed_commit: str,
    output_dir: Path,
    inventory_sha256: str,
    approval_path: Path,
    approval_sha256: str,
    config_path: Path,
    config_sha256: str,
    policy_path: Path,
    policy_sha256: str,
    started_at: str,
    completed_at: str,
    run_ids: list[str],
    artifact_hashes: dict[str, str],
    input_bindings: dict[str, dict[str, str]],
    python_version: str = REQUIRED_PYTHON_VERSION,
    environment_lock_sha256: str,
    experiment_module: str = DEFAULT_EXPERIMENT_MODULE,
) -> dict:
    """Build one Backend-B-schema receipt without inventing local fields."""
    return {
        "receipt_id": f"receipt_{plan}_{phase}_{subset}",
        "invocation_id": f"{plan}:{phase}:{subset}",
        "status": "completed",
        "plan": plan,
        "phase": phase,
        "subset": subset,
        "plan_id": plan_id,
        "reviewed_commit": reviewed_commit,
        "output_dir": str(Path(os.path.abspath(output_dir))),
        "inventory_sha256": inventory_sha256,
        "approval_path": str(Path(os.path.abspath(approval_path))),
        "approval_file_sha256": approval_sha256,
        "config_path": str(Path(os.path.abspath(config_path))),
        "config_sha256": config_sha256,
        "policy_path": str(Path(os.path.abspath(policy_path))),
        "policy_sha256": policy_sha256,
        "started_at": started_at,
        "completed_at": completed_at,
        "run_ids": list(run_ids),
        "artifact_hashes": dict(artifact_hashes),
        "python_version": python_version,
        "environment_lock_sha256": environment_lock_sha256,
        "experiment_module": experiment_module,
        "input_bindings": {
            key: dict(binding) for key, binding in input_bindings.items()
        },
    }


def write_receipt(
    path: Path,
    payload: dict,
    *,
    approval: Optional[dict] = None,
    approval_sha256: Optional[str] = None,
    checkout_root: Optional[Path] = None,
) -> None:
    """Validate and write one invocation receipt atomically and immutably.

    The authoritative shared contract validates the receipt against its
    approval before any byte is written. A receipt is written exactly once:
    an existing path (including a symlinked one) is never overwritten or
    resealed.
    """
    path = Path(path)
    if os.path.lexists(path):
        raise GateError(
            f"refusing to write receipt {path}: it already exists "
            f"(receipts are immutable; never auto-sealed or reused)"
        )
    errors = receipt_errors(
        payload,
        approval=approval,
        approval_sha256=approval_sha256,
        require_completed=True,
        checkout_root=checkout_root,
    )
    if errors:
        raise GateError("receipt failed shared-contract validation: " + "; ".join(errors))
    atomic_write_json(path, payload)


# --------------------------------------------------------------------------- #
# git gate
# --------------------------------------------------------------------------- #
def git_gate_errors(repo_root: Path, reviewed_commit: str) -> list[str]:
    """Actual HEAD must equal *reviewed_commit* and the tree must be clean.

    Cleanliness includes untracked files (``--untracked-files=all``). The
    check runs the two read-only git commands and nothing else; callers must
    invoke it before any write or subprocess launch.
    """
    errors: list[str] = []
    repo_root = Path(repo_root)
    try:
        head = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            timeout=60,
            check=True,
        ).stdout.strip()
    except (subprocess.SubprocessError, OSError) as exc:
        return [f"git rev-parse HEAD failed in {repo_root}: {exc}"]
    if head != reviewed_commit:
        errors.append(f"actual HEAD {head} != reviewed commit {reviewed_commit}")
    try:
        status = subprocess.run(
            ["git", "status", "--porcelain", "--untracked-files=all"],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            timeout=60,
            check=True,
        ).stdout
    except (subprocess.SubprocessError, OSError) as exc:
        return errors + [f"git status failed in {repo_root}: {exc}"]
    entries = [line for line in status.splitlines() if line.strip()]
    if entries:
        errors.append(
            f"worktree not clean: {len(entries)} dirty/untracked entries "
            f"(untracked included), first: {entries[0]}"
        )
    return errors


def env_binding_errors(plan_doc: dict, repo_root: Path) -> list[str]:
    """Gate B byte bindings recorded in the plan: the environment lock and the dataset."""
    errors: list[str] = []
    uv_lock = Path(repo_root) / "uv.lock"
    try:
        current = sha256_file(uv_lock)
    except OSError as exc:
        errors.append(f"uv.lock unreadable: {exc}")
    else:
        if plan_doc.get("environment_lock_sha256") != current:
            errors.append(
                f"uv.lock SHA-256 {current} != plan-recorded "
                f"{plan_doc.get('environment_lock_sha256')!r}"
            )
    dataset_rel = plan_doc.get("dataset_path")
    dataset_expected = plan_doc.get("dataset_sha256")
    if (
        isinstance(dataset_rel, str)
        and dataset_rel
        and isinstance(dataset_expected, str)
    ):
        try:
            current = sha256_file(Path(repo_root) / dataset_rel)
        except OSError as exc:
            errors.append(f"dataset {dataset_rel} unreadable: {exc}")
        else:
            if current != dataset_expected:
                errors.append(
                    f"dataset {dataset_rel} SHA-256 {current} != plan-recorded "
                    f"{dataset_expected}"
                )
    return errors


def plan_output_note(plan_doc: dict) -> str:
    """The plan's human-readable note about protected output placement."""
    notes = plan_doc.get("notes")
    if not isinstance(notes, list):
        return ""
    for note in notes:
        if isinstance(note, str) and "output" in note.lower():
            return note
    return ""
