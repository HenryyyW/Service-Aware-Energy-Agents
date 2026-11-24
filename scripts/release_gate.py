#!/usr/bin/env python3
"""Shared protected-release gate primitives for the SAEA benchmark rerun.

QA-owned on branch ``rebuild/qa-gates-2026-11-23``. Backend B is rebuilding
the authoritative shared contract (``src/benchmark_contract.py``) on a
parallel branch; this module is deliberately independent of it and must be
switched to consume B's API in the integration phase without changing the
call-site semantics:

* one exact approval schema, validated from a single read, with the raw-byte
  digest carried forward (single-read digest);
* one approval record per invocation, stored outside the worktree;
* each receipt validated against its own stored approval identity;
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
import re
import subprocess
import tempfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Optional

RESERVED_NS_PREFIX = "baxis_rerun_"
PLANS = ("primary", "fallback")
PHASES = ("pooltou", "lmp", "p2p")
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

APPROVAL_SCHEMA_VERSION = 1
RECEIPT_SCHEMA_VERSION = 1
PLAN_SCHEMA_VERSION = 1
REQUIRED_MAX_STEPS = 168
REQUIRED_RETRIES = 0

APPROVAL_KEYS = frozenset(
    {
        "schema_version",
        "approval_id",
        "run_plan_id",
        "plan",
        "phase",
        "subset",
        "reviewed_commit",
        "output_dir_name",
        "max_steps",
        "retries",
        "python",
        "uv_lock_sha256",
        "approved_at",
        "approver",
        "fallback_approved",
    }
)

RECEIPT_KEYS = frozenset(
    {
        "schema_version",
        "invocation_id",
        "run_plan_id",
        "plan",
        "phase",
        "subset",
        "reviewed_commit",
        "output_dir_name",
        "approval_path",
        "approval_sha256",
        "state",
        "max_steps",
        "retries",
        "started_at",
        "completed_at",
        "counts",
        "cells",
        "config_sha256",
        "policy_sha256",
        "uv_lock_sha256",
        "dataset_sha256",
    }
)

CELL_KEYS = frozenset({"scenario_id", "config", "controller", "seed"})


class GateError(Exception):
    """A structured gate failure. The message is one line, safe to print."""


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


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


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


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
    name = output_dir.name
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
    if not isinstance(doc.get("run_plan_id"), str) or not doc.get("run_plan_id"):
        raise GateError("plan run_plan_id must be a non-empty string")
    if not COMMIT_RE.match(str(doc.get("reviewed_commit", ""))):
        raise GateError("plan reviewed_commit must be a 40-hex SHA")
    if not SHA256_RE.match(str(doc.get("uv_lock_sha256", ""))):
        raise GateError("plan uv_lock_sha256 must be a 64-hex digest")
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
        run_id = f"{cell['scenario_id']}_{cell['controller']}_{cell['seed']}"
        if run_id in seen:
            errors.append(f"subsets.{plan}.{subset}[{index}]: duplicate cell {run_id}")
        seen.add(run_id)
        cells.append(dict(cell))
    return cells, errors


# --------------------------------------------------------------------------- #
# approval documents (one exact schema, single read, outside the worktree)
# --------------------------------------------------------------------------- #
@dataclass
class ApprovalRecord:
    path: str
    sha256: str
    doc: dict


def _tz_aware_iso(value: object, label: str) -> Optional[str]:
    if not isinstance(value, str) or not value:
        return f"{label} must be a non-empty ISO-8601 timestamp"
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return f"{label} is not a valid ISO-8601 timestamp: {value!r}"
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return f"{label} must be timezone-aware: {value!r}"
    return None


def approval_schema_errors(doc: object) -> list[str]:
    errors: list[str] = []
    if not isinstance(doc, dict):
        return ["approval document must be a JSON object"]
    keys = set(doc)
    missing = APPROVAL_KEYS - keys
    extra = keys - APPROVAL_KEYS
    if missing:
        errors.append(f"approval missing keys {sorted(missing)}")
    if extra:
        errors.append(f"approval has unexpected keys {sorted(extra)}")
    if doc.get("schema_version") != APPROVAL_SCHEMA_VERSION or isinstance(
        doc.get("schema_version"), bool
    ):
        errors.append(
            f"approval schema_version {doc.get('schema_version')!r} != "
            f"{APPROVAL_SCHEMA_VERSION}"
        )
    for key in ("approval_id", "run_plan_id", "python", "approver"):
        value = doc.get(key)
        if not isinstance(value, str) or not value:
            errors.append(f"approval {key} must be a non-empty string")
    plan = doc.get("plan")
    if plan not in PLANS:
        errors.append(f"approval plan {plan!r} not in {list(PLANS)}")
    phase = doc.get("phase")
    if phase not in PHASES:
        errors.append(f"approval phase {phase!r} not in {list(PHASES)}")
    subset = doc.get("subset")
    if plan == "primary" and subset not in PRIMARY_SUBSETS:
        errors.append(
            f"approval subset {subset!r} not allowed for primary "
            f"(allowed: {', '.join(PRIMARY_SUBSETS)})"
        )
    if plan == "fallback" and subset not in FALLBACK_SUBSETS:
        errors.append(
            f"approval subset {subset!r} not allowed for fallback "
            f"(allowed: {', '.join(FALLBACK_SUBSETS)})"
        )
    if not COMMIT_RE.match(str(doc.get("reviewed_commit", ""))):
        errors.append("approval reviewed_commit must be a 40-hex SHA")
    output_name = doc.get("output_dir_name")
    if not isinstance(output_name, str) or not output_name.startswith(
        RESERVED_NS_PREFIX
    ):
        errors.append(
            f"approval output_dir_name must start with '{RESERVED_NS_PREFIX}'"
        )
    elif len(Path(output_name).parts) != 1 or output_name in (".", ".."):
        errors.append("approval output_dir_name must be a single path component")
    if doc.get("max_steps") != REQUIRED_MAX_STEPS or not _is_int(doc.get("max_steps")):
        errors.append(f"approval max_steps must be exactly {REQUIRED_MAX_STEPS}")
    if doc.get("retries") != REQUIRED_RETRIES or not _is_int(doc.get("retries")):
        errors.append(f"approval retries must be exactly {REQUIRED_RETRIES}")
    if not SHA256_RE.match(str(doc.get("uv_lock_sha256", ""))):
        errors.append("approval uv_lock_sha256 must be a 64-hex digest")
    timestamp_error = _tz_aware_iso(doc.get("approved_at"), "approval approved_at")
    if timestamp_error:
        errors.append(timestamp_error)
    fallback_flag = doc.get("fallback_approved")
    if not isinstance(fallback_flag, bool):
        errors.append("approval fallback_approved must be a boolean")
    elif plan == "fallback" and fallback_flag is not True:
        errors.append("fallback plan requires fallback_approved=true")
    elif plan == "primary" and fallback_flag is not False:
        errors.append("primary plan requires fallback_approved=false")
    return errors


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


def load_approval(approval_path: Path, worktree_root: Path) -> ApprovalRecord:
    """Read the approval file exactly once, validate it, return its digest.

    The bytes are read a single time; the returned SHA-256 digest is the only
    identity downstream code may compare against (single-read digest).
    """
    placement = approval_path_errors(approval_path, worktree_root)
    if placement:
        raise GateError("; ".join(placement))
    try:
        data = Path(approval_path).read_bytes()
    except FileNotFoundError:
        raise GateError(f"approval file not found: {approval_path}")
    except OSError as exc:
        raise GateError(f"approval file unreadable: {exc}")
    digest = sha256_bytes(data)
    try:
        doc = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise GateError(f"approval file is not valid UTF-8 JSON: {exc}")
    errors = approval_schema_errors(doc)
    if errors:
        raise GateError("; ".join(errors))
    return ApprovalRecord(path=str(Path(approval_path)), sha256=digest, doc=doc)


# --------------------------------------------------------------------------- #
# receipts (immutable, invocation-bound, byte-bound)
# --------------------------------------------------------------------------- #
def receipt_identity_errors(
    receipt: dict,
    *,
    invocation_id: str,
    run_plan_id: str,
    plan: str,
    phase: str,
    subset: str,
    reviewed_commit: str,
    output_dir_name: str,
    approval_path: str,
    approval_sha256: str,
    max_steps: int,
    retries: int,
) -> list[str]:
    errors: list[str] = []
    if not isinstance(receipt, dict):
        return ["receipt is not a JSON object"]
    keys = set(receipt)
    missing = RECEIPT_KEYS - keys
    extra = keys - RECEIPT_KEYS
    if missing:
        errors.append(f"receipt missing keys {sorted(missing)}")
    if extra:
        errors.append(f"receipt has unexpected keys {sorted(extra)}")
    if receipt.get("state") != "completed":
        errors.append(
            f"receipt state {receipt.get('state')!r} != 'completed' "
            f"(partial/corrupt receipts never count as done)"
        )
    for key, expected in (
        ("invocation_id", invocation_id),
        ("run_plan_id", run_plan_id),
        ("plan", plan),
        ("phase", phase),
        ("subset", subset),
        ("reviewed_commit", reviewed_commit),
        ("output_dir_name", output_dir_name),
        ("approval_path", approval_path),
        ("approval_sha256", approval_sha256),
        ("max_steps", max_steps),
        ("retries", retries),
    ):
        if receipt.get(key) != expected:
            errors.append(
                f"receipt {key} {receipt.get(key)!r} != invocation {expected!r}"
            )
    timestamp_error = _tz_aware_iso(receipt.get("completed_at"), "receipt completed_at")
    if timestamp_error:
        errors.append(timestamp_error)
    started_error = _tz_aware_iso(receipt.get("started_at"), "receipt started_at")
    if started_error:
        errors.append(started_error)
    counts = receipt.get("counts")
    cells = receipt.get("cells")
    if not isinstance(counts, dict) or not _is_int(counts.get("completed")):
        errors.append("receipt counts.completed must be an integer")
    if (
        not isinstance(cells, list)
        or not cells
        or not all(isinstance(cell, str) for cell in cells)
    ):
        errors.append("receipt cells must be a non-empty list of run id strings")
    elif isinstance(counts, dict) and counts.get("completed") != len(cells):
        errors.append(
            f"receipt counts.completed {counts.get('completed')!r} != "
            f"len(cells) {len(cells)}"
        )
    return errors


def receipt_binding_errors(receipt: dict, repo_root: Path) -> list[str]:
    """Recompute every recorded byte binding against the actual repo files."""
    errors: list[str] = []
    if not isinstance(receipt, dict):
        return ["receipt is not a JSON object"]
    for label in ("config_sha256", "policy_sha256"):
        bindings = receipt.get(label)
        if bindings is None:
            continue
        if not isinstance(bindings, dict):
            errors.append(f"receipt {label} must be an object of path -> sha256")
            continue
        for rel_path, recorded in bindings.items():
            if not SHA256_RE.match(str(recorded)):
                errors.append(f"receipt {label}[{rel_path}] is not a 64-hex digest")
                continue
            actual = Path(repo_root) / rel_path
            try:
                current = sha256_file(actual)
            except OSError as exc:
                errors.append(f"receipt {label}[{rel_path}]: file unreadable: {exc}")
                continue
            if current != recorded:
                errors.append(
                    f"receipt {label}[{rel_path}] digest {recorded} != actual "
                    f"{current} (file changed after the invocation)"
                )
    for label in ("uv_lock_sha256", "dataset_sha256"):
        recorded = receipt.get(label)
        if recorded is None:
            if label == "dataset_sha256":
                # No dataset is declared by the plan; nothing to bind.
                continue
            errors.append(f"receipt {label} must be a 64-hex digest")
        elif not SHA256_RE.match(str(recorded)):
            errors.append(f"receipt {label} must be a 64-hex digest")
    uv_lock = Path(repo_root) / "uv.lock"
    try:
        current = sha256_file(uv_lock)
    except OSError as exc:
        errors.append(f"uv.lock unreadable: {exc}")
    else:
        if receipt.get("uv_lock_sha256") != current:
            errors.append(
                f"receipt uv_lock_sha256 {receipt.get('uv_lock_sha256')!r} != "
                f"actual {current}"
            )
    return errors


def write_receipt(path: Path, payload: dict) -> None:
    """Write an invocation receipt atomically and immutably.

    A receipt is written exactly once: an existing path (including a
    symlinked one) is never overwritten or resealed.
    """
    path = Path(path)
    if os.path.lexists(path):
        raise GateError(
            f"refusing to write receipt {path}: it already exists "
            f"(receipts are immutable; never auto-sealed or reused)"
        )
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
    """Gate B byte bindings recorded in the plan: uv.lock and the dataset."""
    errors: list[str] = []
    uv_lock = Path(repo_root) / "uv.lock"
    try:
        current = sha256_file(uv_lock)
    except OSError as exc:
        errors.append(f"uv.lock unreadable: {exc}")
    else:
        if plan_doc.get("uv_lock_sha256") != current:
            errors.append(
                f"uv.lock SHA-256 {current} != plan-recorded "
                f"{plan_doc.get('uv_lock_sha256')!r}"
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
