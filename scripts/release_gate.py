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
import gzip
import json
import os
import platform
import re
import stat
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
CONTRACT_TOKEN = "contract60"
CANONICAL_OUTPUT_RE = re.compile(
    r"^baxis_rerun_(?P<phase>pooltou|lmp|p2p)_contract60_"
    r"(?P<short>[0-9a-f]{7})_\d{4}-\d{2}-\d{2}_"
    r"(?P<plan>primary|fallback)$"
)
RUN_ID_RE = re.compile(
    r"^(?P<scenario>scenario_[a-z]+)_(?P<controller>.+)_(?P<seed>\d+)$"
)
SAFE_COMPONENT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")

PLAN_SCHEMA_VERSION = 1
REQUIRED_MAX_STEPS = 168
REQUIRED_RETRIES = 0
REQUIRED_PYTHON_VERSION = "3.11.17"
DEFAULT_EXPERIMENT_MODULE = "experiments.run_experiment"


# Canonical approval records live outside the checkout in this stable root.
# ``SAEA_APPROVAL_ROOT`` is the same operational override honored by the
# authoritative shared contract. Tests may override ``APPROVAL_ROOT`` with a
# temporary root before creating fixtures.
def _configured_approval_root() -> Path:
    configured = os.environ.get("SAEA_APPROVAL_ROOT")
    root = (
        Path(configured).expanduser() if configured else Path.home() / ".saea-approvals"
    )
    if not root.is_absolute():
        root = Path.cwd() / root
    return Path(os.path.abspath(root))


APPROVAL_ROOT = _configured_approval_root()


def resolve_approval_root(explicit: Optional[Path] = None) -> Path:
    """Resolve the operational approval root at call time.

    An explicit path wins, then ``SAEA_APPROVAL_ROOT``, then the stable
    module default (which tests may override).
    """
    if explicit is not None:
        return Path(os.path.abspath(Path(explicit)))
    configured = os.environ.get("SAEA_APPROVAL_ROOT")
    if configured:
        return _configured_approval_root()
    return Path(os.path.abspath(APPROVAL_ROOT))


CELL_KEYS = frozenset({"scenario_id", "config", "controller", "seed"})

# Artifact-set key prefixes. Produced artifacts are named
# ``<scenario_id>/<run_id>/<file>``; bound inputs are named
# ``<prefix>/<repo-relative path>``. A file that lives outside the checkout
# uses the ``<prefix>_abs/`` form with an absolute path.
INPUT_ARTIFACT_PREFIXES = ("config", "rl_policy", "dataset", "environment", "plan")
ABS_ARTIFACT_SUFFIX = "_abs"

# Exact physical artifact set written by ``experiments.run_experiment`` for a
# protected sharing-enabled run. The release receipt binds every file, and
# artifact_set_from_disk rejects both missing files and unexpected physical
# files. Plot bytes are included: they are deterministic release evidence,
# not disposable by-products.
PRODUCED_ROOT_ARTIFACT_FILES = (
    "result.json",
    "manifest.json",
    "trajectories.jsonl",
    "grid_diagnostics.jsonl",
    "market_results.jsonl",
    "settlement_result.json",
    "pandapower_network.json",
    "failure_history.json",
    "kpis.json",
)
PRODUCED_PLOT_ARTIFACT_FILES = (
    "plots/trajectories.png",
    "plots/kpis.png",
    "plots/grid_diagnostics.png",
    "plots/fairness.png",
)
PRODUCED_ARTIFACT_FILES = (
    *PRODUCED_ROOT_ARTIFACT_FILES,
    *PRODUCED_PLOT_ARTIFACT_FILES,
)


class GateError(Exception):
    """A structured gate failure. The message is one line, safe to print."""


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def sha256_bytes(data: bytes) -> str:
    """SHA-256 of raw bytes (delegated to the shared contract)."""
    return bc.sha256_bytes(data)


def sha256_gzip_file(path: Path) -> str:
    """Hash the DECOMPRESSED bytes of a gzip artefact.

    Large artefacts (the trajectory file) may be stored gzip-compressed so the
    machine stays inside its disk budget. The compression is lossless, so the
    digest has to be taken over the original bytes: a receipt written before
    the compression must still bind to the same artefact.
    """
    digest = hashlib.sha256()
    with gzip.open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def sha256_file(path: Path) -> str:
    """Hash one regular file without following a final symlink.

    The descriptor is opened with ``O_NOFOLLOW`` where the platform supports
    it and checked with ``fstat`` before any bytes are read.  This prevents a
    FIFO or a final-component symlink from blocking the gate or redirecting
    the digest outside the approved path.
    """
    path = Path(path)
    try:
        before = os.lstat(path)
    except OSError:
        raise
    if not stat.S_ISREG(before.st_mode):
        raise OSError(f"not a regular file: {path}")
    flags = os.O_RDONLY
    if hasattr(os, "O_BINARY"):
        flags |= os.O_BINARY
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    descriptor = os.open(path, flags)
    try:
        opened = os.fstat(descriptor)
        if not stat.S_ISREG(opened.st_mode):
            raise OSError(f"not a regular file: {path}")
        if before.st_dev != opened.st_dev or before.st_ino != opened.st_ino:
            raise OSError(f"file identity changed while opening: {path}")
        digest = hashlib.sha256()
        with os.fdopen(descriptor, "rb", closefd=False) as handle:
            for chunk in iter(lambda: handle.read(1 << 20), b""):
                digest.update(chunk)
        after = os.fstat(descriptor)
        if opened.st_size != after.st_size or opened.st_mtime_ns != after.st_mtime_ns:
            raise OSError(f"file changed while hashing: {path}")
        return digest.hexdigest()
    finally:
        os.close(descriptor)


def read_regular_file_bytes(path: Path, label: str) -> bytes:
    """Read one regular file once without following links or special files."""
    path = Path(path)
    path_errors = regular_file_errors(path, label)
    if path_errors:
        raise GateError("; ".join(path_errors))
    try:
        before = os.lstat(path)
    except OSError as exc:
        raise GateError(f"{label} is unreadable: {exc}") from exc
    if not stat.S_ISREG(before.st_mode):
        raise GateError(f"{label} is not a regular file: {path}")
    flags = os.O_RDONLY
    if hasattr(os, "O_BINARY"):
        flags |= os.O_BINARY
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    try:
        descriptor = os.open(path, flags)
    except OSError as exc:
        raise GateError(f"{label} is unreadable: {exc}") from exc
    try:
        opened = os.fstat(descriptor)
        if not stat.S_ISREG(opened.st_mode):
            raise GateError(f"{label} is not a regular file: {path}")
        if before.st_dev != opened.st_dev or before.st_ino != opened.st_ino:
            raise GateError(f"{label} identity changed while opening: {path}")
        chunks: list[bytes] = []
        with os.fdopen(descriptor, "rb", closefd=False) as handle:
            for chunk in iter(lambda: handle.read(1 << 20), b""):
                chunks.append(chunk)
        after = os.fstat(descriptor)
        if opened.st_size != after.st_size or opened.st_mtime_ns != after.st_mtime_ns:
            raise GateError(f"{label} changed while reading: {path}")
        return b"".join(chunks)
    finally:
        os.close(descriptor)


def read_regular_file_text(path: Path, label: str) -> str:
    """Read one regular UTF-8 text file without following links or specials."""
    try:
        raw = read_regular_file_bytes(Path(path), label)
    except GateError as exc:
        raise GateError(str(exc)) from exc
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise GateError(f"{label} is not UTF-8: {exc}") from exc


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
def _is_reparse_point(path: Path) -> bool:
    """True for a symlink, junction, or other Windows reparse point.

    ``Path.is_symlink`` does not identify directory junctions on Python 3.11.
    Protected path validation therefore also inspects ``st_file_attributes``.
    """
    try:
        attributes = os.lstat(path).st_file_attributes
    except (AttributeError, OSError):
        return os.path.islink(path)
    reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    return bool(attributes & reparse_flag)


def symlink_component_names(path: Path) -> list[str]:
    """Return lexical path components that are symlinks or reparse points."""
    links: list[str] = []
    current = Path(os.path.abspath(path))
    while True:
        parent = current.parent
        if current != parent and _is_reparse_point(current):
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
    output_dir: Path,
    phase: str,
    plan: str,
    reviewed_commit: str,
    *,
    subset: Optional[str] = None,
    approval_root: Optional[Path] = None,
) -> list[str]:
    """Protected mode must write into the exact canonical namespace."""
    errors: list[str] = []
    output_dir = Path(output_dir)
    name = output_dir.name
    match = CANONICAL_OUTPUT_RE.match(name)
    if match is None:
        errors.append(
            f"protected output dir name '{name}' does not match canonical "
            f"'baxis_rerun_<phase>_{CONTRACT_TOKEN}_<shortsha>_<date>_<plan>'"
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
    if not output_dir.is_absolute():
        errors.append("protected output dir must be absolute")
    if approval_root is not None:
        actual_parent = Path(os.path.abspath(output_dir)).parent
        if subset is not None:
            expected_parent = (
                Path(os.path.abspath(approval_root)) / plan / phase / subset
            )
            if os.path.normcase(str(actual_parent)) != os.path.normcase(
                str(expected_parent)
            ):
                errors.append(
                    f"protected output dir parent {actual_parent} != canonical "
                    f"{expected_parent}"
                )
        else:
            expected_base = Path(os.path.abspath(approval_root)) / plan / phase
            allowed = FALLBACK_SUBSETS if plan == "fallback" else PRIMARY_SUBSETS
            if (
                os.path.normcase(str(actual_parent.parent))
                != os.path.normcase(str(expected_base))
                or actual_parent.name not in allowed
            ):
                errors.append(
                    f"protected output dir parent {actual_parent} is not canonical "
                    f"under {expected_base} for an allowed subset"
                )
    links = symlink_component_names(Path(os.path.abspath(output_dir)))
    if links:
        errors.append(
            "protected output dir has a symlink/reparse path component: " f"{links[0]}"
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
    for component in symlink_component_names(Path(os.path.abspath(path.parent))):
        raise GateError(f"refusing to write under symlink component: {component}")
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


def atomic_create_bytes(path: Path, data: bytes) -> None:
    """Create a new regular file without ever replacing an existing path."""
    path = Path(path)
    for component in symlink_component_names(Path(os.path.abspath(path.parent))):
        raise GateError(f"refusing to write under symlink component: {component}")
    if path.parent:
        path.parent.mkdir(parents=True, exist_ok=True)
    _reject_bad_target(path)
    for component in symlink_component_names(Path(os.path.abspath(path.parent))):
        raise GateError(f"refusing to write under symlink component: {component}")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    if hasattr(os, "O_BINARY"):
        flags |= os.O_BINARY
    try:
        descriptor = os.open(path, flags, 0o600)
    except FileExistsError as exc:
        raise GateError(
            f"refusing to write {path}: it already exists (immutable create)"
        ) from exc
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
    except BaseException:
        try:
            path.unlink()
        except OSError:  # pragma: no cover - best effort cleanup
            pass
        raise


def atomic_create_json(path: Path, payload: object) -> None:
    atomic_create_bytes(
        path, json.dumps(payload, indent=2, sort_keys=True).encode("utf-8") + b"\n"
    )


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
    scenario_id = cell.get("scenario_id")
    if not isinstance(scenario_id, str) or not scenario_id:
        errors.append(f"{where}: scenario_id must be a non-empty string")
    elif not SAFE_COMPONENT_RE.fullmatch(scenario_id):
        errors.append(
            f"{where}: scenario_id must be one safe path component: {scenario_id!r}"
        )
    config = cell.get("config")
    if not isinstance(config, str) or not config or Path(config).is_absolute():
        errors.append(f"{where}: config must be a repo-relative path")
    elif ".." in Path(config).parts:
        errors.append(f"{where}: config must not escape the repo: {config}")
    controller = cell.get("controller")
    if not isinstance(controller, str) or not controller:
        errors.append(f"{where}: controller must be a non-empty string")
    elif not SAFE_COMPONENT_RE.fullmatch(controller):
        errors.append(
            f"{where}: controller must be one safe path component: {controller!r}"
        )
    if not _is_int(cell.get("seed")):
        errors.append(f"{where}: seed must be an integer")
    return errors


@dataclass(frozen=True)
class PlanSnapshot:
    """One parsed plan and the digest of the exact bytes that were parsed."""

    path: Path
    doc: dict
    sha256: str


def load_plan_snapshot(path: Path) -> PlanSnapshot:
    """Read, hash, and parse one plan from a single regular-file snapshot."""
    path = Path(path)
    try:
        data = read_regular_file_bytes(path, "plan file")
    except GateError as exc:
        if "is missing" in str(exc):
            raise GateError(f"plan file not found: {path}") from exc
        raise
    try:
        doc = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise GateError(f"plan file is not valid UTF-8 JSON: {exc}") from exc
    if not isinstance(doc, dict):
        raise GateError("plan file must be a JSON object")
    _validate_plan_document(doc)
    return PlanSnapshot(
        path=Path(os.path.abspath(path)),
        doc=doc,
        sha256=hashlib.sha256(data).hexdigest(),
    )


def load_plan_file(path: Path) -> dict:
    """Parse one regular machine-readable run plan."""
    return load_plan_snapshot(path).doc


def plan_snapshot_current_errors(snapshot: PlanSnapshot) -> list[str]:
    """Require the plan bytes and parsed document to remain unchanged."""
    try:
        current = load_plan_snapshot(snapshot.path)
    except GateError as exc:
        return [f"plan snapshot is no longer current: {exc}"]
    errors: list[str] = []
    if current.sha256 != snapshot.sha256:
        errors.append(
            "plan file bytes changed after the authoritative snapshot was parsed"
        )
    if current.doc != snapshot.doc:
        errors.append(
            "plan document changed after the authoritative snapshot was parsed"
        )
    return errors


def _validate_plan_document(doc: dict) -> None:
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
        if set(plan_subsets) != set(expected):
            unexpected = sorted(set(plan_subsets) - set(expected))
            if unexpected:
                raise GateError(
                    f"plan subsets.{plan_name} contains subset not allowed "
                    f"for plan '{plan_name}': {', '.join(unexpected)}"
                )
            missing = sorted(set(expected) - set(plan_subsets))
            raise GateError(
                f"plan subsets.{plan_name} is missing required subset(s): "
                f"{', '.join(missing)}"
            )
    dataset_path = doc.get("dataset_path")
    dataset_sha256 = doc.get("dataset_sha256")
    if dataset_path is not None or dataset_sha256 is not None:
        if not isinstance(dataset_path, str) or not dataset_path:
            raise GateError("plan dataset_sha256 requires a non-empty dataset_path")
        dataset = Path(dataset_path)
        if dataset.is_absolute() or ".." in dataset.parts:
            raise GateError(
                "plan dataset_path must be a repo-relative path that stays "
                "inside the checkout"
            )
        if not isinstance(dataset_sha256, str) or not SHA256_RE.match(dataset_sha256):
            raise GateError("plan dataset_sha256 must be a 64-hex digest")


def required_subsets_for_plan(plan: str) -> tuple[str, ...]:
    """Return every invocation subset that completes *plan*."""
    if plan == "primary":
        return PRIMARY_SUBSETS
    if plan == "fallback":
        return FALLBACK_SUBSETS
    raise GateError(f"unknown plan '{plan}'")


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
    cells: Optional[list[dict]] = None,
) -> list[str]:
    """Shared-contract receipt schema plus operational release-domain checks."""
    errors = list(
        bc.receipt_errors(
            receipt,
            approval=approval,
            approval_sha256=approval_sha256,
            require_completed=require_completed,
            checkout_root=None if checkout_root is None else str(checkout_root),
        )
    )
    if isinstance(receipt, dict):
        plan = receipt.get("plan")
        phase = receipt.get("phase")
        subset = receipt.get("subset")
        if isinstance(plan, str) and plan not in PLANS:
            errors.append(f"receipt.plan '{plan}' not in {list(PLANS)}")
        if isinstance(phase, str) and phase not in PHASES:
            errors.append(f"receipt.phase '{phase}' not in {list(PHASES)}")
        if isinstance(subset, str):
            allowed = FALLBACK_SUBSETS if plan == "fallback" else PRIMARY_SUBSETS
            if subset not in allowed:
                errors.append(
                    f"receipt.subset '{subset}' not allowed for plan '{plan}' "
                    f"(allowed: {', '.join(allowed)})"
                )
        invocation_id = receipt.get("invocation_id")
        if isinstance(invocation_id, str) and invocation_id:
            expected_receipt_id = f"receipt_{invocation_id}"
            if receipt.get("receipt_id") != expected_receipt_id:
                errors.append(
                    f"receipt.receipt_id must be '{expected_receipt_id}' for "
                    f"canonical invocation '{invocation_id}'"
                )
        if cells is not None:
            errors.extend(
                receipt_summary_binding_errors(
                    receipt,
                    cells,
                    Path(checkout_root) if checkout_root is not None else Path.cwd(),
                )
            )
    return errors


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
    """Read one regular approval file exactly once (payload + byte digest)."""
    path = Path(path)
    try:
        raw = read_regular_file_bytes(path, "approval file")
    except GateError as exc:
        if "is missing" in str(exc):
            raise GateError(f"approval file not found: {path}") from exc
        raise
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise GateError(f"approval file is not UTF-8 JSON: {exc}") from exc
    if not isinstance(payload, dict):
        raise GateError("approval file root must be a JSON object")
    return payload, hashlib.sha256(raw).hexdigest()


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
    root = resolve_approval_root(approval_root)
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
    approval_links = symlink_component_names(lexical)
    if approval_links:
        errors.append(
            f"approval file {lexical} has a symlink/reparse path component; "
            "approval records must be regular files at their canonical "
            f"location: {approval_links[0]}"
        )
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


def approval_record_current_errors(
    record: ApprovalRecord,
    worktree_root: Path,
    *,
    approval_root: Optional[Path] = None,
) -> list[str]:
    """Require the approval file to still contain the approved raw bytes."""
    path = Path(record.path)
    errors = regular_file_errors(path, "approval file")
    if errors:
        return errors
    try:
        current = load_approval(
            path,
            worktree_root,
            approval_root=approval_root,
        )
    except GateError as exc:
        return [f"approval file no longer passes the release gate: {exc}"]
    if current.sha256 != record.sha256:
        errors.append(
            "approval file bytes changed after validation; the approved "
            "identity is no longer current"
        )
    if current.doc != record.doc:
        errors.append("approval file content changed after validation")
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
def load_json_checked(
    path: Path,
    label: str = "JSON file",
) -> tuple[Optional[dict], Optional[str]]:
    """Load one JSON object with an explicit safe-read/parse error."""
    try:
        raw = read_regular_file_bytes(Path(path), label)
    except GateError as exc:
        return None, str(exc)
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        return None, f"{label} is not valid UTF-8 JSON: {exc}"
    if not isinstance(payload, dict):
        return None, f"{label} root must be a JSON object"
    return payload, None


def load_json(path: Path) -> Optional[dict]:
    """Load one regular JSON object without following links or special files."""
    payload, _error = load_json_checked(path)
    return payload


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
            market_text = read_regular_file_text(market_path, "market_results.jsonl")
            for line_number, line in enumerate(market_text.splitlines(), start=1):
                if not line.strip():
                    continue
                row = json.loads(line)
                if not isinstance(row, dict):
                    market_error = (
                        f"market_results.jsonl:{line_number} must be a JSON object"
                    )
                    break
                market_rows.append(row)
        except (GateError, json.JSONDecodeError) as exc:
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


def policy_artifact_key(scenario_id: str) -> str:
    """Canonical approval/receipt key for one scenario's RL policy.

    The scenario id is explicit in the key; policy filenames are never parsed
    to infer release identity.
    """
    return f"rl_policy/{scenario_id}"


def artifact_path_from_key(key: str, repo_root: Path) -> Optional[Path]:
    """Resolve an artifact-set key back to a file (None for unknown keys)."""
    prefix, separator, remainder = key.partition("/")
    if not separator:
        return None
    if prefix.endswith(ABS_ARTIFACT_SUFFIX):
        return Path(remainder)
    if prefix == "rl_policy" and "/" not in remainder:
        # Canonical policy keys carry the scenario id, while the concrete path
        # lives in the binding object. They cannot be resolved from the key.
        return None
    if prefix not in INPUT_ARTIFACT_PREFIXES:
        return None
    return Path(repo_root) / remainder


def is_input_artifact_key(key: str) -> bool:
    """True when *key* names a bound input (config/policy/dataset) file."""
    prefix = key.partition("/")[0]
    return prefix in INPUT_ARTIFACT_PREFIXES or prefix.endswith(ABS_ARTIFACT_SUFFIX)


def _path_kind(path: Path) -> str:
    """Classify a path without following symlinks or reparse points."""
    try:
        mode = os.lstat(path).st_mode
    except FileNotFoundError:
        return "missing"
    except OSError:
        return "unreadable"
    if stat.S_ISLNK(mode) or _is_reparse_point(path):
        return "symlink"
    if stat.S_ISDIR(mode):
        return "directory"
    if stat.S_ISREG(mode):
        return "file"
    return "non-regular"


def _path_is_within(path: Path, root: Path) -> bool:
    """True when *path* is lexically and physically inside *root*."""
    absolute = Path(os.path.abspath(path))
    root_absolute = Path(os.path.abspath(root))
    try:
        lexical = os.path.normcase(
            os.path.commonpath([str(absolute), str(root_absolute)])
        ) == os.path.normcase(str(root_absolute))
    except ValueError:
        lexical = False
    try:
        real = Path(os.path.realpath(absolute))
        real_root = Path(os.path.realpath(root_absolute))
        physical = os.path.normcase(
            os.path.commonpath([str(real), str(real_root)])
        ) == os.path.normcase(str(real_root))
    except (OSError, ValueError):
        physical = False
    return lexical and physical


def paths_overlap(left: Path, right: Path) -> bool:
    """True when either path contains the other, lexically or physically."""
    pairs = [
        (Path(os.path.abspath(left)), Path(os.path.abspath(right))),
        (Path(os.path.realpath(left)), Path(os.path.realpath(right))),
    ]
    for first, second in pairs:
        try:
            common = os.path.normcase(os.path.commonpath([str(first), str(second)]))
            first_key = os.path.normcase(str(first))
            second_key = os.path.normcase(str(second))
        except (OSError, ValueError):
            continue
        if common == first_key or common == second_key:
            return True
    return False


def regular_file_errors(
    path: Path,
    label: str,
    *,
    root: Optional[Path] = None,
) -> list[str]:
    """Require one non-symlink regular file, optionally inside *root*."""
    path = Path(path)
    errors: list[str] = []
    kind = _path_kind(path)
    if kind == "symlink":
        errors.append(f"{label} is a symlink (not allowed): {path}")
    elif kind == "missing":
        errors.append(f"{label} is missing: {path}")
    elif kind == "unreadable":
        errors.append(f"{label} is unreadable: {path}")
    elif kind != "file":
        errors.append(f"{label} is not a regular file: {path}")
    links = symlink_component_names(Path(os.path.abspath(path)))
    if links:
        errors.append(f"{label} has a symlink path component (not allowed): {links[0]}")
    if root is not None and not _path_is_within(path, root):
        errors.append(f"{label} escapes its permitted root: {path}")
    return errors


def _enumerate_run_artifacts(run_dir: Path) -> tuple[dict[str, str], list[str]]:
    """Return the exact regular-file inventory of one writer run directory."""
    hashes: dict[str, str] = {}
    errors: list[str] = []
    run_dir = Path(run_dir)
    kind = _path_kind(run_dir)
    if kind != "directory":
        if kind == "missing":
            errors.append(f"run directory is missing: {run_dir}")
        elif kind == "symlink":
            errors.append(f"run directory is a symlink (not allowed): {run_dir}")
        elif kind == "unreadable":
            errors.append(f"run directory is unreadable: {run_dir}")
        else:
            errors.append(f"run directory is not a regular directory: {run_dir}")
        return hashes, errors

    root_files = set(PRODUCED_ROOT_ARTIFACT_FILES)
    plot_files = {Path(name).name for name in PRODUCED_PLOT_ARTIFACT_FILES}
    saw_plots = False
    try:
        entries = sorted(os.scandir(run_dir), key=lambda entry: entry.name)
    except OSError as exc:
        return hashes, [f"run directory is unreadable: {run_dir}: {exc}"]

    for entry in entries:
        path = Path(entry.path)
        if _is_reparse_point(path):
            errors.append(
                f"symlink not allowed in artifact set: {path.relative_to(run_dir)}"
            )
            continue
        if entry.is_dir(follow_symlinks=False):
            if entry.name != "plots":
                errors.append(
                    f"unexpected artifact directory: {path.relative_to(run_dir)}"
                )
                continue
            saw_plots = True
            try:
                plot_entries = sorted(
                    os.scandir(path), key=lambda plot_entry: plot_entry.name
                )
            except OSError as exc:
                errors.append(f"plots directory is unreadable: {path}: {exc}")
                continue
            seen_plots: set[str] = set()
            for plot_entry in plot_entries:
                plot_path = Path(plot_entry.path)
                if _is_reparse_point(plot_path):
                    errors.append(
                        "symlink not allowed in artifact set: "
                        f"{plot_path.relative_to(run_dir)}"
                    )
                    continue
                if not plot_entry.is_file(follow_symlinks=False):
                    errors.append(
                        "non-regular artifact entry is not allowed: "
                        f"{plot_path.relative_to(run_dir)}"
                    )
                    continue
                if plot_entry.name not in plot_files:
                    errors.append(
                        f"unexpected artifact file: {plot_path.relative_to(run_dir)}"
                    )
                    continue
                try:
                    hashes[f"plots/{plot_entry.name}"] = sha256_file(plot_path)
                except OSError as exc:
                    errors.append(f"artifact is unreadable: {plot_path}: {exc}")
                    continue
                seen_plots.add(plot_entry.name)
            for missing in sorted(plot_files - seen_plots):
                errors.append(f"artifact plots/{missing} is missing")
            continue
        if not entry.is_file(follow_symlinks=False):
            errors.append(
                f"non-regular artifact entry is not allowed: {path.relative_to(run_dir)}"
            )
            continue
        if entry.name not in root_files:
            # A compressed artefact stands in for its plain twin: the digest
            # is taken over the decompressed bytes, so the receipt binding is
            # unchanged. Both forms at once is an error, never a silent pick.
            if entry.name.endswith(".gz") and entry.name[:-3] in root_files:
                logical = entry.name[:-3]
                if logical in hashes:
                    errors.append(
                        f"artifact {logical} is present both plain and compressed"
                    )
                    continue
                try:
                    hashes[logical] = sha256_gzip_file(path)
                except OSError as exc:
                    errors.append(f"artifact is unreadable: {path}: {exc}")
                continue
            errors.append(f"unexpected artifact file: {entry.name}")
            continue
        try:
            hashes[entry.name] = sha256_file(path)
        except OSError as exc:
            errors.append(f"artifact is unreadable: {path}: {exc}")

    if not saw_plots:
        errors.append("artifact directory plots is missing")
    for missing in sorted(root_files - set(hashes)):
        errors.append(f"artifact {missing} is missing")
    return hashes, errors


def run_artifact_errors(run_dir: Path) -> list[str]:
    """Validate the exact 13-file physical profile of one protected run."""
    _hashes, errors = _enumerate_run_artifacts(run_dir)
    return errors


def _protected_root_entries(
    invocation_subset: Optional[str],
) -> tuple[set[str], set[str]]:
    """Operational root entries that are not produced matrix artifacts."""
    directories = {"logs", "receipts"}
    files = {"raw_results.json"}
    if invocation_subset:
        files.update(
            f"{prefix}_{invocation_subset}.json" for prefix in ("status", "summary")
        )
    else:
        known_subsets = set(PRIMARY_SUBSETS) | set(FALLBACK_SUBSETS)
        files.update(
            f"{prefix}_{subset}.json"
            for subset in known_subsets
            for prefix in ("status", "summary")
        )
    return directories, files


def artifact_set_from_disk(
    output_dir: Path,
    cells: list[dict],
    repo_root: Path,
    *,
    receipt: Optional[dict] = None,
    bound_inputs: Optional[Iterable[tuple[str, Path]]] = None,
    invocation_subset: Optional[str] = None,
) -> tuple[dict, list[str]]:
    """Digests of every artifact and bound input of one invocation.

    Produced artifacts are named ``<scenario_id>/<run_id>/<file>`` relative to
    *output_dir*. Bound inputs are named ``config/<repo-relative>`` (or the
    analogous ``rl_policy``/``environment``/``dataset`` prefix) and are
    re-hashed from their real bytes. The same names are used by the receipt
    writer and by every verifier, so the shared contract can compare the two
    sets exactly.

    The physical matrix is enumerated without following symlinks. Every
    planned run must contain exactly the protected 13-file profile, every
    scenario and run directory must be planned, and empty directories,
    symlinks, and non-regular entries are rejected.
    """
    hashes: dict[str, str] = {}
    errors: list[str] = []
    output_dir = Path(output_dir)
    planned_scenarios: dict[str, set[str]] = {}
    for cell in cells:
        planned_scenarios.setdefault(cell["scenario_id"], set()).add(
            run_id_for_cell(cell)
        )

    seen_runs: set[tuple[str, str]] = set()
    root_directories, root_files = _protected_root_entries(invocation_subset)
    output_kind = _path_kind(output_dir)
    if output_kind not in {"missing", "directory"}:
        if output_kind == "symlink":
            errors.append(f"output directory is a symlink (not allowed): {output_dir}")
        else:
            errors.append(f"output directory is not a regular directory: {output_dir}")
    output_links = symlink_component_names(Path(os.path.abspath(output_dir)))
    if output_links:
        errors.append(
            "output directory has a symlink path component (not allowed): "
            f"{output_links[0]}"
        )
    if _path_is_within(output_dir, repo_root):
        errors.append(f"output directory must be outside the checkout: {output_dir}")

    if output_kind == "directory":
        try:
            root_entries = sorted(os.scandir(output_dir), key=lambda entry: entry.name)
        except OSError as exc:
            root_entries = []
            errors.append(f"output directory is unreadable: {output_dir}: {exc}")
        for entry in root_entries:
            path = Path(entry.path)
            name = entry.name
            if name in planned_scenarios:
                if _is_reparse_point(path):
                    errors.append(
                        f"scenario directory is a symlink (not allowed): {name}"
                    )
                    continue
                if not entry.is_dir(follow_symlinks=False):
                    errors.append(f"planned scenario is not a directory: {name}")
                    continue
                try:
                    run_entries = sorted(
                        os.scandir(path), key=lambda run_entry: run_entry.name
                    )
                except OSError as exc:
                    errors.append(f"scenario directory is unreadable: {path}: {exc}")
                    continue
                for run_entry in run_entries:
                    run_path = Path(run_entry.path)
                    if _is_reparse_point(run_path):
                        errors.append(
                            f"run directory is a symlink/reparse point (not allowed): {name}/{run_entry.name}"
                        )
                        continue
                    if not run_entry.is_dir(follow_symlinks=False):
                        errors.append(
                            f"unexpected entry in scenario directory: {name}/{run_entry.name}"
                        )
                        continue
                    if run_entry.name not in planned_scenarios[name]:
                        errors.append(
                            f"unplanned run directory: {name}/{run_entry.name}"
                        )
                        continue
                    seen_runs.add((name, run_entry.name))
                    run_hashes, run_errors = _enumerate_run_artifacts(run_path)
                    errors.extend(
                        f"{name}/{run_entry.name}: {error}" for error in run_errors
                    )
                    for relative, digest in run_hashes.items():
                        hashes[f"{name}/{run_entry.name}/{relative}"] = digest
                continue
            if name in root_directories:
                if _is_reparse_point(path):
                    errors.append(f"symlink not allowed in output root: {name}")
                    continue
                if not entry.is_dir(follow_symlinks=False):
                    errors.append(
                        f"protected output root entry is not a directory: {name}"
                    )
                    continue
                if name == "receipts":
                    try:
                        operational_entries = sorted(
                            os.scandir(path), key=lambda item: item.name
                        )
                    except OSError as exc:
                        errors.append(f"receipts directory is unreadable: {exc}")
                        continue
                    expected_receipt = (
                        f"{invocation_subset}.json" if invocation_subset else None
                    )
                    for operational_entry in operational_entries:
                        operational_path = Path(operational_entry.path)
                        if _is_reparse_point(operational_path):
                            errors.append(
                                "symlink/reparse point not allowed in receipts directory: "
                                f"{operational_entry.name}"
                            )
                            continue
                        if not operational_entry.is_file(follow_symlinks=False):
                            errors.append(
                                "non-regular receipt entry is not allowed: "
                                f"{operational_entry.name}"
                            )
                            continue
                        if (
                            expected_receipt is not None
                            and operational_entry.name != expected_receipt
                        ):
                            errors.append(
                                "unexpected receipt in protected output root: "
                                f"{operational_entry.name} (expected only "
                                f"{expected_receipt})"
                            )
                elif name == "logs":
                    allowed_logs = {
                        f"{run_id}.log"
                        for run_ids in planned_scenarios.values()
                        for run_id in run_ids
                    }
                    try:
                        operational_entries = sorted(
                            os.scandir(path), key=lambda item: item.name
                        )
                    except OSError as exc:
                        errors.append(f"logs directory is unreadable: {exc}")
                        continue
                    for operational_entry in operational_entries:
                        operational_path = Path(operational_entry.path)
                        if _is_reparse_point(operational_path):
                            errors.append(
                                "symlink/reparse point not allowed in logs directory: "
                                f"{operational_entry.name}"
                            )
                            continue
                        if not operational_entry.is_file(follow_symlinks=False):
                            errors.append(
                                "non-regular log entry is not allowed: "
                                f"{operational_entry.name}"
                            )
                            continue
                        if operational_entry.name not in allowed_logs:
                            errors.append(
                                f"unexpected log file in protected output root: {operational_entry.name}"
                            )
                continue
            if name in root_files:
                if _is_reparse_point(path):
                    errors.append(f"symlink not allowed in output root: {name}")
                elif not entry.is_file(follow_symlinks=False):
                    errors.append(
                        f"protected output root entry is not a regular file: {name}"
                    )
                continue
            errors.append(f"unexpected entry in protected output root: {name}")

    for scenario_id, run_ids in planned_scenarios.items():
        for run_id in sorted(run_ids):
            if (scenario_id, run_id) not in seen_runs:
                errors.append(f"run directory is missing: {scenario_id}/{run_id}")
            for name in PRODUCED_ARTIFACT_FILES:
                key = f"{scenario_id}/{run_id}/{name}"
                if key not in hashes:
                    errors.append(f"artifact {key} is missing")

    inputs: list[tuple[str, Path]] = list(bound_inputs or [])
    receipt_bindings = (receipt or {}).get("input_bindings")
    receipt_binding_keys: set[str] = set()
    if isinstance(receipt_bindings, dict):
        receipt_binding_keys = {
            str(key) for key in receipt_bindings if isinstance(key, str)
        }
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
            if (
                key in hashes
                or str(key) in receipt_binding_keys
                or not is_input_artifact_key(str(key))
            ):
                continue
            path = artifact_path_from_key(str(key), repo_root)
            if path is None:
                errors.append(f"receipt artifact key '{key}' is not resolvable")
                continue
            inputs.append((str(key), path))
    for key, path in inputs:
        if key in hashes:
            continue
        prefix = key.partition("/")[0]
        required_root = (
            Path(repo_root)
            if prefix in {"config", "dataset", "environment"}
            or prefix in {"config_abs", "dataset_abs", "environment_abs"}
            else None
        )
        path_errors = regular_file_errors(
            path,
            f"bound input {key}",
            root=required_root,
        )
        if path_errors:
            errors.extend(path_errors)
            continue
        try:
            hashes[key] = sha256_file(path)
        except OSError as exc:
            errors.append(f"artifact {key} is unreadable ({path}): {exc}")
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
    receipt, receipt_error = load_json_checked(
        Path(receipt_path), f"receipt {receipt_path}"
    )
    if receipt is None:
        return [f"receipt {receipt_path} unreadable/corrupt: {receipt_error}"], None
    stored_subset = receipt.get("subset")
    if isinstance(stored_subset, str) and stored_subset:
        canonical_receipt_path = Path(output_dir) / "receipts" / f"{stored_subset}.json"
        if os.path.normcase(os.path.abspath(receipt_path)) != os.path.normcase(
            os.path.abspath(canonical_receipt_path)
        ):
            return [
                f"receipt path {receipt_path} is not canonical {canonical_receipt_path}"
            ], receipt
    approval_path = receipt.get("approval_path")
    if not isinstance(approval_path, str) or not approval_path:
        return ["receipt.approval_path is required"], receipt
    approval_file = Path(approval_path)
    if not approval_file.is_absolute():
        approval_file = Path(repo_root) / approval_file
    path_errors = approval_path_errors(approval_file, repo_root)
    if path_errors:
        return [
            "receipt's stored approval path is unsafe: " + "; ".join(path_errors)
        ], receipt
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
            cells=cells,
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
        invocation_subset=str(receipt.get("subset") or "") or None,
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
    return names


def bound_input_paths(
    cells: list[dict],
    repo_root: Path,
    *,
    policy_paths: Optional[dict[str, Path]] = None,
    plan_doc: Optional[dict] = None,
    plan_path: Optional[Path] = None,
) -> list[tuple[str, Path]]:
    """Every config/policy/environment/dataset file used by one inventory."""
    bindings: list[tuple[str, Path]] = []
    seen: set[str] = set()

    def add(prefix: str, path: Path) -> None:
        key = artifact_key(prefix, path, repo_root)
        if key not in seen:
            seen.add(key)
            bindings.append((key, path))

    def add_key(key: str, path: Path) -> None:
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
            add_key(policy_artifact_key(cell["scenario_id"]), Path(path))
    add("environment", Path(repo_root) / "uv.lock")
    dataset_rel = (plan_doc or {}).get("dataset_path")
    if isinstance(dataset_rel, str) and dataset_rel:
        add("dataset", Path(repo_root) / dataset_rel)
    if plan_path is not None:
        add("plan", Path(plan_path))
    return bindings


def bound_input_bindings(
    cells: list[dict],
    repo_root: Path,
    *,
    policy_paths: Optional[dict[str, Path]] = None,
    plan_doc: Optional[dict] = None,
    plan_path: Optional[Path] = None,
) -> list[tuple[str, Path]]:
    """Every config/policy/environment/dataset/plan input bound by one inventory."""
    return bound_input_paths(
        cells,
        repo_root,
        policy_paths=policy_paths,
        plan_doc=plan_doc,
        plan_path=plan_path,
    )


def input_binding_map(
    cells: list[dict],
    repo_root: Path,
    *,
    policy_paths: Optional[dict[str, Path]] = None,
    plan_doc: Optional[dict] = None,
    plan_path: Optional[Path] = None,
    plan_sha256: Optional[str] = None,
) -> tuple[dict[str, dict[str, str]], list[str]]:
    """Hash the current launch inputs into the shared-contract binding shape.

    The returned mapping is the exact map an approval must carry and the
    receipt must copy. Paths are absolute and digests are computed from the
    current bytes. A missing/unreadable input is an error and is never
    represented with a placeholder digest.
    """
    bindings: dict[str, dict[str, str]] = {}
    errors: list[str] = []
    for cell in cells:
        if cell.get("controller") == "rl" and not (policy_paths or {}).get(
            cell["scenario_id"]
        ):
            errors.append(f"RL policy for scenario {cell['scenario_id']} is not bound")
    for key, path in bound_input_paths(
        cells,
        repo_root,
        policy_paths=policy_paths,
        plan_doc=plan_doc,
        plan_path=plan_path,
    ):
        prefix = key.partition("/")[0]
        required_root = (
            Path(repo_root)
            if prefix in {"config", "dataset", "environment"}
            or prefix in {"config_abs", "dataset_abs", "environment_abs"}
            else None
        )
        path_errors = regular_file_errors(
            path,
            f"launch input {key}",
            root=required_root,
        )
        if path_errors:
            errors.extend(path_errors)
            continue
        try:
            if prefix in {"plan", "plan_abs"} and plan_sha256 is not None:
                if not SHA256_RE.match(plan_sha256):
                    errors.append(
                        f"launch input {key} snapshot digest is not a 64-hex SHA-256"
                    )
                    continue
                digest = plan_sha256
            else:
                digest = sha256_file(path)
        except OSError as exc:
            errors.append(f"launch input {key} is unreadable ({path}): {exc}")
            continue
        bindings[key] = {
            "path": str(Path(os.path.abspath(path))),
            "sha256": digest,
        }
    return bindings, errors


def input_binding_paths(
    input_bindings: dict[str, dict[str, str]],
) -> list[tuple[str, Path]]:
    """Resolve the concrete paths in an authoritative input-binding map."""
    paths: list[tuple[str, Path]] = []
    for key, binding in input_bindings.items():
        path_value = binding.get("path") if isinstance(binding, dict) else None
        if isinstance(path_value, str) and path_value:
            paths.append((key, Path(path_value)))
    return paths


def current_input_binding_errors(
    expected: dict[str, dict[str, str]],
    cells: list[dict],
    repo_root: Path,
    *,
    policy_paths: Optional[dict[str, Path]] = None,
    plan_doc: Optional[dict] = None,
    plan_path: Optional[Path] = None,
) -> list[str]:
    """Re-hash launch inputs and compare them with an approved map."""
    current, errors = input_binding_map(
        cells,
        repo_root,
        policy_paths=policy_paths,
        plan_doc=plan_doc,
        plan_path=plan_path,
    )
    if errors:
        return errors
    return approval_input_binding_errors({"input_bindings": expected}, current)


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


def _canonical_summary_key(
    cells: list[dict], repo_root: Path, input_bindings: dict
) -> tuple[str, str]:
    """Return the canonical config and policy summary binding keys."""
    if not cells:
        raise GateError("cannot bind summaries for an empty inventory")
    config_path = Path(repo_root) / cells[0]["config"]
    config_key = artifact_key("config", config_path, repo_root)
    rl_cells = [cell for cell in cells if cell.get("controller") == "rl"]
    if rl_cells:
        policy_key = policy_artifact_key(rl_cells[0]["scenario_id"])
    else:
        policy_key = artifact_key("environment", Path(repo_root) / "uv.lock", repo_root)
    return config_key, policy_key


def receipt_summary_binding_errors(
    receipt: dict,
    cells: list[dict],
    repo_root: Path,
) -> list[str]:
    """Require category-specific config/policy receipt summaries.

    Backend B's shared contract proves that each summary matches *some* input
    binding. The operational seam is stricter: a config summary must be the
    canonical config for the inventory and a policy summary must be the
    canonical scenario policy (or the environment lock for a non-RL matrix).
    """
    errors: list[str] = []
    bindings = receipt.get("input_bindings")
    if not isinstance(bindings, dict):
        return ["receipt.input_bindings must be an object for summary binding"]
    try:
        config_key, policy_key = _canonical_summary_key(cells, repo_root, bindings)
    except GateError as exc:
        return [str(exc)]
    for label, key in (("config", config_key), ("policy", policy_key)):
        binding = bindings.get(key)
        if not isinstance(binding, dict):
            errors.append(f"receipt.{label} summary binding '{key}' is missing")
            continue
        path_value = receipt.get(f"{label}_path")
        digest_value = receipt.get(f"{label}_sha256")
        bound_path = binding.get("path")
        if (
            not isinstance(path_value, str)
            or not isinstance(bound_path, str)
            or os.path.normcase(os.path.abspath(path_value))
            != os.path.normcase(os.path.abspath(bound_path))
        ):
            errors.append(
                f"receipt.{label}_path does not match canonical binding '{key}'"
            )
        if digest_value != binding.get("sha256"):
            errors.append(
                f"receipt.{label}_sha256 does not match canonical binding '{key}'"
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
    if input_bindings is not None:
        config_key, _ = _canonical_summary_key(cells, repo_root, input_bindings)
        binding = input_bindings.get(config_key)
        if not isinstance(binding, dict):
            raise GateError(f"config binding '{config_key}' is missing")
        return Path(binding["path"]), binding["sha256"]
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
    if input_bindings is not None:
        _, policy_key = _canonical_summary_key(cells, repo_root, input_bindings)
        binding = input_bindings.get(policy_key)
        if not isinstance(binding, dict):
            raise GateError(f"policy binding '{policy_key}' is missing")
        return Path(binding["path"]), binding["sha256"]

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


def policy_paths_from_input_bindings(
    input_bindings: dict[str, dict[str, str]],
    repo_root: Path,
) -> dict[str, Path]:
    """Recover the explicit scenario-to-policy map from canonical bindings.

    Canonical policy keys are ``rl_policy/<scenario_id>``. Legacy path-shaped
    keys are deliberately ignored because a policy filename (for example
    ``lmp_scenario_d.json``) is not release identity and must never be parsed
    to guess a scenario.
    """
    del repo_root  # retained in the signature for operational compatibility
    policy_paths: dict[str, Path] = {}
    for key, binding in input_bindings.items():
        prefix, separator, remainder = key.partition("/")
        if prefix != "rl_policy" or not separator or "/" in remainder:
            continue
        if not SAFE_COMPONENT_RE.fullmatch(remainder):
            continue
        path_value = binding.get("path") if isinstance(binding, dict) else None
        if isinstance(path_value, str) and path_value:
            policy_paths[remainder] = Path(path_value)
    return policy_paths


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
    invocation_id = f"{plan}:{phase}:{subset}"
    return {
        "receipt_id": f"receipt_{invocation_id}",
        "invocation_id": invocation_id,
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
    approval: dict,
    approval_sha256: str,
    checkout_root: Path,
    cells: list[dict],
    repo_root: Optional[Path] = None,
    approval_root: Optional[Path] = None,
) -> None:
    """Validate and write one invocation receipt atomically and immutably.

    The authoritative shared contract validates the receipt against its
    approval before any byte is written. The operational seal additionally
    requires the exact planned physical matrix: every planned run must have
    the protected 13-file profile, no unplanned matrix content may exist, and
    the receipt's artifact map must equal the bytes currently on disk.

    A receipt is written exactly once: an existing path (including a
    symlinked one) is never overwritten or resealed.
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
        cells=cells,
    )
    approval_path_value = payload.get("approval_path")
    approval_root_path = resolve_approval_root(approval_root)
    if not isinstance(approval_path_value, str) or not approval_path_value:
        errors.append("receipt.approval_path is required for a fresh approval check")
    else:
        approval_file = Path(approval_path_value)
        errors.extend(regular_file_errors(approval_file, "receipt approval file"))
        errors.extend(
            approval_path_errors(approval_file, Path(repo_root or checkout_root))
        )
        errors.extend(
            approval_location_errors(
                approval_file,
                Path(repo_root or checkout_root),
                plan=str(payload.get("plan") or ""),
                phase=str(payload.get("phase") or ""),
                subset=str(payload.get("subset") or ""),
                approval_id=str(approval.get("approval_id") or ""),
                approval_root=approval_root_path,
            )
        )
        if not errors:
            try:
                current_approval, current_digest = read_approval(approval_file)
            except GateError as exc:
                errors.append(f"receipt approval file is no longer readable: {exc}")
            else:
                if current_digest != approval_sha256:
                    errors.append("approval file bytes changed before receipt sealing")
                if current_approval != approval:
                    errors.append(
                        "approval file content changed before receipt sealing"
                    )
    if errors:
        raise GateError(
            "receipt failed shared-contract validation: " + "; ".join(errors)
        )

    if not cells:
        errors.append("cannot seal a receipt for an empty planned inventory")
    planned_run_ids = [run_id_for_cell(cell) for cell in cells]
    recorded_run_ids = payload.get("run_ids")
    if not isinstance(recorded_run_ids, list):
        errors.append("receipt.run_ids must be a list")
    elif sorted(str(item) for item in recorded_run_ids) != sorted(planned_run_ids):
        errors.append(
            "receipt.run_ids do not match the exact planned inventory "
            f"(planned {len(planned_run_ids)}, recorded "
            f"{len(recorded_run_ids) if isinstance(recorded_run_ids, list) else 0})"
        )

    output_value = payload.get("output_dir")
    if not isinstance(output_value, str) or not output_value:
        errors.append("receipt.output_dir must be an absolute path")
        output_dir = Path(path).parent.parent
    else:
        output_dir = Path(output_value)
        if not output_dir.is_absolute():
            errors.append("receipt.output_dir must be absolute")
        canonical_output = Path(os.path.abspath(output_dir))
        if os.path.normcase(str(Path(output_value))) != os.path.normcase(
            str(canonical_output)
        ):
            errors.append("receipt.output_dir is not canonical")
        output_dir = canonical_output

    subset = payload.get("subset")
    errors.extend(
        canonical_output_name_errors(
            output_dir,
            str(payload.get("phase") or ""),
            str(payload.get("plan") or ""),
            str(payload.get("reviewed_commit") or ""),
            subset=str(subset) if isinstance(subset, str) else None,
            approval_root=approval_root_path,
        )
    )
    expected_path = output_dir / "receipts" / f"{subset}.json"
    if os.path.normcase(str(Path(os.path.abspath(path)))) != os.path.normcase(
        str(expected_path)
    ):
        errors.append(f"receipt path {path} is not the canonical path {expected_path}")

    physical_hashes: dict[str, str] = {}
    if not errors:
        physical_hashes, physical_errors = artifact_set_from_disk(
            output_dir,
            cells,
            Path(repo_root or checkout_root),
            receipt=payload,
            bound_inputs=input_binding_paths(payload.get("input_bindings") or {}),
            invocation_subset=(
                str(subset) if isinstance(subset, str) and subset else None
            ),
        )
        errors.extend(physical_errors)
        artifact_set = {"artifacts": physical_hashes, "receipt": payload}
        errors.extend(
            artifact_set_errors(
                artifact_set,
                receipt=payload,
                approval=approval,
                approval_sha256=approval_sha256,
                expected_artifacts=set(physical_hashes),
                checkout_root=checkout_root,
            )
        )
        # Re-read the approval after the potentially long artifact/input scan
        # so a concurrent replacement cannot be sealed under stale approval
        # bytes. This is the final approval freshness check at the write edge.
        try:
            final_approval, final_digest = read_approval(approval_file)
        except GateError as exc:
            errors.append(f"receipt approval file is no longer readable: {exc}")
        else:
            if final_digest != approval_sha256:
                errors.append("approval file bytes changed before receipt sealing")
            if final_approval != approval:
                errors.append("approval file content changed before receipt sealing")

    if errors:
        raise GateError(
            "receipt failed physical/complete-matrix validation: "
            + "; ".join(dict.fromkeys(errors))
        )
    atomic_create_json(path, payload)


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
    lock_errors = regular_file_errors(
        uv_lock,
        "uv.lock",
        root=Path(repo_root),
    )
    errors.extend(lock_errors)
    if not lock_errors:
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
        dataset_path = Path(repo_root) / dataset_rel
        path_errors = regular_file_errors(
            dataset_path,
            f"dataset {dataset_rel}",
            root=Path(repo_root),
        )
        errors.extend(path_errors)
        if not path_errors:
            try:
                current = sha256_file(dataset_path)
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
