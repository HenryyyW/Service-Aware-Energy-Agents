"""Authoritative release-artifact and approval contract for SAEA benchmarks.

The validators in this module are deliberately dependency-free: release gates
must be able to inspect a run directory without importing the simulation
stack.  They derive their identities from the runtime implementations in
``src/simulation/market.py``, ``src/simulation/settlement.py``,
``src/simulation/coupling.py`` and ``experiments/run_experiment.py``:

* aggregate market ``trades`` are kW while bilateral P2P quantities are kWh;
* a member's uniform/LMP settlement is ``-trade_kw * hours * price``;
* a P2P buyer pays ``-quantity_kwh * price`` and a seller receives the same;
* external grid flow is ``max(0, baseline_flow - matched_p2p_flow)``;
* result/manifest regime bookkeeping lives at the document root.

Every public validator returns a list of human-readable errors.  Malformed
nested input must produce errors, never an exception.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

TOLERANCE = 1e-6
APPROVAL_DIGEST_LENGTH = 64
SAFE_INTEGER_MAX = 2**53 - 1

SUPPORTED_MARKET_TYPES = frozenset(
    {
        "uniform_price",
        "weighted",
        "carbon_aware",
        "fairness_aware",
        "lmp",
        "p2p",
    }
)
SUPPORTED_COST_BASES = frozenset({"tariff", "lmp"})
SUPPORTED_PRICING_REGIMES = frozenset({"tou_solo", "pool_tou", "lmp", "p2p"})
REGIME_COST_BASIS = {
    "tou_solo": "tariff",
    "pool_tou": "tariff",
    "lmp": "lmp",
    "p2p": "tariff",
}
REGIME_MARKET_TYPES = {
    "tou_solo": frozenset({"uniform_price"}),
    "pool_tou": frozenset(
        {"uniform_price", "weighted", "carbon_aware", "fairness_aware"}
    ),
    "lmp": frozenset({"lmp"}),
    "p2p": frozenset({"p2p"}),
}
RESIDUAL_POOL_SEMANTICS = "unmatched_p2p_energy_remains_on_grid"

# The runner writes these seven fields at the root of both result.json and
# manifest.json for a release run.  timestep_minutes is compared separately
# because the runtime result carries it in energy_sharing.
RELEASE_IDENTITY_FIELDS = (
    "run_id",
    "scenario_id",
    "random_seed",
    "scenario_config_sha256",
    "git_commit",
    "pricing_regime",
    "cost_basis",
)

APPROVAL_REQUIRED_FIELDS = (
    "status",
    "launch_approved",
    "approval_id",
    "reviewed_commit",
    "plan",
    "phase",
    "subset",
    "plan_id",
    "inventory_sha256",
    "output_dir",
    "max_steps",
    "retries",
    "python_version",
    "environment_lock_sha256",
    "approver",
    "approved_at",
    "experiment_module",
    "input_bindings",
    "fallback_approved",
)

RECEIPT_REQUIRED_FIELDS = (
    "receipt_id",
    "invocation_id",
    "status",
    "plan",
    "phase",
    "subset",
    "plan_id",
    "reviewed_commit",
    "output_dir",
    "inventory_sha256",
    "approval_path",
    "approval_file_sha256",
    "config_path",
    "config_sha256",
    "policy_path",
    "policy_sha256",
    "started_at",
    "completed_at",
    "run_ids",
    "artifact_hashes",
    "python_version",
    "environment_lock_sha256",
    "experiment_module",
    "input_bindings",
)

_HEX_40 = re.compile(r"^[0-9a-f]{40}$")
_HEX_64 = re.compile(r"^[0-9a-f]{64}$")
_SAFE_COMPONENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")


# ---------------------------------------------------------------------------
# Primitive helpers.  They never mutate caller data and never raise on bad
# values; callers turn ``False`` into a validator error.
# ---------------------------------------------------------------------------


def _mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _sequence(value: Any) -> Sequence[Any]:
    if isinstance(value, (list, tuple)):
        return value
    return ()


def _is_number(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
    )


def _is_safe_int(value: Any) -> bool:
    return (
        isinstance(value, int)
        and not isinstance(value, bool)
        and -SAFE_INTEGER_MAX <= value <= SAFE_INTEGER_MAX
    )


def _number_errors(
    value: Any, field: str, *, nonnegative: bool = False, positive: bool = False
) -> List[str]:
    if not _is_number(value):
        return [f"{field} must be a finite number"]
    if nonnegative and float(value) < -TOLERANCE:
        return [f"{field} must be non-negative"]
    if positive and float(value) <= TOLERANCE:
        return [f"{field} must be positive"]
    return []


def _approx(left: Any, right: Any, tolerance: float = TOLERANCE) -> bool:
    return (
        _is_number(left)
        and _is_number(right)
        and abs(float(left) - float(right)) <= tolerance
    )


def _identity_errors(
    value: Any, field: str, *, digest: bool = False, commit: bool = False
) -> List[str]:
    if not isinstance(value, str) or not value.strip():
        return [f"{field} must be a non-empty string"]
    if digest and not _HEX_64.fullmatch(value):
        return [f"{field} must be a lowercase SHA-256 digest"]
    if commit and not _HEX_40.fullmatch(value):
        return [f"{field} must be a lowercase 40-character git commit"]
    return []


def _timestamp_errors(value: Any, field: str) -> List[str]:
    if not isinstance(value, str) or not value.strip():
        return [f"{field} must be an ISO-8601 timestamp"]
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return [f"{field} must be an ISO-8601 timestamp"]
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return [f"{field} must be timezone-aware"]
    return []


def _canonical_path(value: Any, field: str) -> Tuple[Optional[str], List[str]]:
    if not isinstance(value, (str, os.PathLike)):
        return None, [f"{field} must be a path string"]
    raw = os.fspath(value)
    if not raw or "\x00" in raw:
        return None, [f"{field} must be a valid path"]
    if not os.path.isabs(raw):
        return None, [f"{field} must be absolute"]
    try:
        canonical = os.path.normcase(os.path.abspath(os.path.normpath(raw)))
    except (OSError, ValueError):
        return None, [f"{field} must be a valid canonical path"]
    return canonical, []


def _safe_sorted(values: Iterable[Any]) -> List[Any]:
    """Sort malformed mixed-type names without raising a TypeError."""

    return sorted(values, key=lambda value: (type(value).__name__, repr(value)))


def _unexpected_key_errors(
    payload: Mapping[Any, Any], allowed: Iterable[str], label: str
) -> List[str]:
    """Return a stable error for every key outside an exact schema."""

    allowed_set = set(allowed)
    extra = [key for key in payload.keys() if key not in allowed_set]
    if not extra:
        return []
    return [f"{label} has unexpected keys: {_safe_sorted(extra)}"]


def _input_binding_errors(bindings: Any, field: str) -> List[str]:
    """Validate the exact ``{path, sha256}`` launch-input binding shape."""

    errors: List[str] = []
    if not isinstance(bindings, Mapping):
        return [f"{field} must be an object"]
    if not bindings:
        return [f"{field} must be a non-empty object"]

    allowed = {"path", "sha256"}
    for key, binding in bindings.items():
        if not isinstance(key, str) or not key.strip():
            errors.append(f"{field} keys must be non-empty strings")
            continue
        prefix = f"{field}.{key}"
        if not isinstance(binding, Mapping):
            errors.append(f"{prefix} must be an object")
            continue
        missing = allowed - set(binding.keys())
        extra = [name for name in binding.keys() if name not in allowed]
        if missing or extra:
            errors.append(f"{prefix} must contain exactly path and sha256")
        _, path_errors = _canonical_path(binding.get("path"), f"{prefix}.path")
        errors.extend(path_errors)
        errors.extend(
            _identity_errors(binding.get("sha256"), f"{prefix}.sha256", digest=True)
        )
    return errors


def _summary_binding_errors(
    bindings: Any,
    path_value: Any,
    digest_value: Any,
    field: str,
) -> List[str]:
    """Require a summary path/digest pair to match one bound input exactly."""

    if not isinstance(bindings, Mapping):
        return [f"{field} does not match an approval input binding"]

    canonical, path_errors = _canonical_path(path_value, f"{field}_path")
    path_match = False
    digest_match = False
    pair_match = False
    for binding in bindings.values():
        if not isinstance(binding, Mapping):
            continue
        bound_path, bound_path_errors = _canonical_path(
            binding.get("path"), "approval.input_bindings.path"
        )
        bound_digest = binding.get("sha256")
        same_path = (
            not path_errors
            and not bound_path_errors
            and canonical is not None
            and bound_path is not None
            and canonical == bound_path
        )
        same_digest = bound_digest == digest_value
        path_match = path_match or same_path
        digest_match = digest_match or same_digest
        pair_match = pair_match or (same_path and same_digest)

    errors: List[str] = []
    if not path_match:
        errors.append(f"{field}_path does not match an approval input binding")
    if not digest_match:
        errors.append(f"{field}_sha256 does not match an approval input binding")
    if path_match and digest_match and not pair_match:
        errors.append(
            f"{field}_path and {field}_sha256 must match the same approval input binding"
        )
    return errors


def _inside(path: str, root: str) -> bool:
    try:
        return os.path.commonpath(
            [os.path.abspath(path), os.path.abspath(root)]
        ) == os.path.abspath(root)
    except ValueError:
        return False


def canonical_json_bytes(payload: Any) -> bytes:
    """Return the stable bytes used for an in-memory approval digest."""

    return json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")


def sha256_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def read_approval(path: Any) -> Tuple[Dict[str, Any], str]:
    """Read an approval file once and hash exactly the bytes that were parsed."""

    raw = Path(path).read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"approval file is not UTF-8 JSON: {exc}") from exc
    if not isinstance(payload, dict):
        raise ValueError("approval file root must be a JSON object")
    return payload, digest


# ---------------------------------------------------------------------------
# Approval and receipt contract.
# ---------------------------------------------------------------------------


def approval_schema_errors(
    payload: Any,
    checkout_root: Any = None,
    require_fallback_for: Optional[str] = None,
) -> List[str]:
    """Return all schema/policy errors for one invocation approval record."""

    errors: List[str] = []
    if not isinstance(payload, Mapping):
        return ["approval must be a JSON object"]

    for field in APPROVAL_REQUIRED_FIELDS:
        if field not in payload:
            errors.append(f"approval.{field} is required")
    errors.extend(_unexpected_key_errors(payload, APPROVAL_REQUIRED_FIELDS, "approval"))

    if payload.get("status") != "approved":
        errors.append("approval.status must be 'approved'")
    if payload.get("launch_approved") is not True:
        errors.append("approval.launch_approved must be true")

    for field in (
        "approval_id",
        "plan",
        "phase",
        "subset",
        "plan_id",
        "approver",
    ):
        errors.extend(_identity_errors(payload.get(field), f"approval.{field}"))
        if isinstance(payload.get(field), str) and not payload[field].strip():
            errors.append(f"approval.{field} must not be blank")

    errors.extend(
        _identity_errors(
            payload.get("reviewed_commit"), "approval.reviewed_commit", commit=True
        )
    )
    for field in ("inventory_sha256", "environment_lock_sha256"):
        errors.extend(
            _identity_errors(payload.get(field), f"approval.{field}", digest=True)
        )

    if payload.get("max_steps") != 168:
        errors.append("approval.max_steps must be 168")
    if payload.get("retries") != 0:
        errors.append("approval.retries must be 0")
    if payload.get("python_version") != "3.11.17":
        errors.append("approval.python_version must be '3.11.17'")
    errors.extend(_timestamp_errors(payload.get("approved_at"), "approval.approved_at"))

    output_dir, path_errors = _canonical_path(
        payload.get("output_dir"), "approval.output_dir"
    )
    errors.extend(path_errors)

    checkout = None
    if checkout_root is not None:
        checkout, checkout_errors = _canonical_path(checkout_root, "checkout_root")
        errors.extend(checkout_errors)
    if checkout and output_dir and _inside(output_dir, checkout):
        errors.append("approval.output_dir must be outside the checkout")

    plan = payload.get("plan")
    fallback = payload.get("fallback_approved")
    if not isinstance(fallback, bool):
        errors.append("approval.fallback_approved must be a boolean")
    elif plan == "fallback":
        if fallback is not True:
            errors.append("approval.fallback_approved must be true for fallback plan")
    elif fallback:
        errors.append("approval.fallback_approved is only allowed for fallback plan")

    if require_fallback_for is not None and plan == require_fallback_for:
        if payload.get("fallback_approved") is not True:
            errors.append("approval.fallback_approved must be true for fallback plan")

    experiment_module = payload.get("experiment_module")
    if not isinstance(experiment_module, str) or not experiment_module.strip():
        errors.append("approval.experiment_module must be a non-empty string")

    errors.extend(
        _input_binding_errors(payload.get("input_bindings"), "approval.input_bindings")
    )

    return errors


def approval_identity_errors(
    approval: Any,
    expected: Any,
    *,
    approval_sha256: Optional[str] = None,
    expected_sha256: Optional[str] = None,
) -> List[str]:
    """Compare an approval with the invocation it claims to authorise.

    ``expected`` is a mapping with any of the approval identity fields plus an
    optional ``approval_sha256``.  Missing keys are ignored so callers can
    compare the fields they know, but every supplied key must match exactly.
    """

    errors: List[str] = []
    if not isinstance(approval, Mapping):
        return ["approval must be a JSON object"]
    if not isinstance(expected, Mapping):
        return ["expected approval identity must be a JSON object"]

    for field in (
        "approval_id",
        "reviewed_commit",
        "plan",
        "phase",
        "subset",
        "plan_id",
        "inventory_sha256",
        "output_dir",
        "max_steps",
        "retries",
        "python_version",
        "environment_lock_sha256",
        "approver",
        "approved_at",
        "experiment_module",
        "input_bindings",
    ):
        if field not in expected:
            continue
        wanted = expected[field]
        actual = approval.get(field)
        if field == "output_dir":
            wanted_canonical, wanted_errors = _canonical_path(
                wanted, "expected.output_dir"
            )
            actual_canonical, actual_errors = _canonical_path(
                actual, "approval.output_dir"
            )
            errors.extend(wanted_errors)
            errors.extend(actual_errors)
            if wanted_canonical != actual_canonical:
                errors.append("approval.output_dir does not match the invocation")
        elif field == "input_bindings":
            if not isinstance(wanted, Mapping) or not isinstance(actual, Mapping):
                errors.append("approval.input_bindings must be an object")
            elif set(wanted.keys()) != set(actual.keys()):
                errors.append(
                    "approval.input_bindings keys do not match the invocation"
                )
            else:
                for key in wanted:
                    if wanted[key] != actual[key]:
                        errors.append(
                            f"approval.input_bindings.{key} does not match the invocation"
                        )
        elif actual != wanted:
            errors.append(f"approval.{field} does not match the invocation")

    if expected_sha256 is not None:
        errors.extend(_identity_errors(expected_sha256, "expected_sha256", digest=True))
    if approval_sha256 is not None:
        errors.extend(_identity_errors(approval_sha256, "approval_sha256", digest=True))
    if expected_sha256 is not None and approval_sha256 is not None:
        if approval_sha256 != expected_sha256:
            errors.append("approval file digest does not match the invocation")
    elif expected_sha256 is not None and "approval_sha256" in expected:
        if approval_sha256 is None:
            errors.append("approval_sha256 is required by the invocation")

    return errors


def receipt_errors(
    receipt: Any,
    approval: Any = None,
    approval_sha256: Optional[str] = None,
    require_completed: bool = True,
    checkout_root: Any = None,
) -> List[str]:
    """Validate one invocation receipt and its own approval binding."""

    errors: List[str] = []
    if not isinstance(receipt, Mapping):
        return ["receipt must be a JSON object"]

    for field in RECEIPT_REQUIRED_FIELDS:
        if field not in receipt:
            errors.append(f"receipt.{field} is required")
    errors.extend(_unexpected_key_errors(receipt, RECEIPT_REQUIRED_FIELDS, "receipt"))
    if require_completed and receipt.get("status") != "completed":
        errors.append("receipt.status must be 'completed'")

    for field in ("receipt_id", "plan", "phase", "subset", "plan_id"):
        errors.extend(_identity_errors(receipt.get(field), f"receipt.{field}"))

    invocation_id = receipt.get("invocation_id")
    plan = receipt.get("plan")
    phase = receipt.get("phase")
    subset = receipt.get("subset")
    if all(isinstance(value, str) for value in (plan, phase, subset)):
        expected_invocation_id = f"{plan}:{phase}:{subset}"
        if invocation_id != expected_invocation_id:
            errors.append(
                "receipt.invocation_id must be "
                f"'{expected_invocation_id}' (canonical plan:phase:subset)"
            )
    errors.extend(_identity_errors(invocation_id, "receipt.invocation_id"))

    if receipt.get("python_version") != "3.11.17":
        errors.append("receipt.python_version must be '3.11.17'")

    errors.extend(
        _identity_errors(
            receipt.get("reviewed_commit"), "receipt.reviewed_commit", commit=True
        )
    )
    for field in (
        "inventory_sha256",
        "approval_file_sha256",
        "config_sha256",
        "policy_sha256",
    ):
        errors.extend(
            _identity_errors(receipt.get(field), f"receipt.{field}", digest=True)
        )
    errors.extend(_timestamp_errors(receipt.get("started_at"), "receipt.started_at"))
    errors.extend(
        _timestamp_errors(receipt.get("completed_at"), "receipt.completed_at")
    )

    run_ids = receipt.get("run_ids")
    if not isinstance(run_ids, (list, tuple)) or not run_ids:
        errors.append("receipt.run_ids must be a non-empty list")
    elif any(not isinstance(item, str) or not item.strip() for item in run_ids):
        errors.append("receipt.run_ids must contain non-empty strings")
    elif len(set(run_ids)) != len(run_ids):
        errors.append("receipt.run_ids must not contain duplicates")

    artifact_hashes = receipt.get("artifact_hashes")
    if not isinstance(artifact_hashes, Mapping) or not artifact_hashes:
        errors.append("receipt.artifact_hashes must be a non-empty object")
    else:
        for name, digest in artifact_hashes.items():
            if not isinstance(name, str) or not name.strip():
                errors.append("receipt.artifact_hashes keys must be non-empty strings")
            errors.extend(
                _identity_errors(digest, f"receipt.artifact_hashes.{name}", digest=True)
            )

    for field in ("output_dir", "approval_path", "config_path", "policy_path"):
        _, path_errors = _canonical_path(receipt.get(field), f"receipt.{field}")
        errors.extend(path_errors)

    checkout = None
    if checkout_root is not None:
        checkout, checkout_errors = _canonical_path(checkout_root, "checkout_root")
        errors.extend(checkout_errors)
    approval_path_value = receipt.get("approval_path")
    if checkout and isinstance(approval_path_value, str):
        canonical, _ = _canonical_path(approval_path_value, "receipt.approval_path")
        if canonical and _inside(canonical, checkout):
            errors.append("receipt.approval_path must be outside the checkout")
    output_value = receipt.get("output_dir")
    if checkout and isinstance(output_value, str):
        canonical, _ = _canonical_path(output_value, "receipt.output_dir")
        if canonical and _inside(canonical, checkout):
            errors.append("receipt.output_dir must be outside the checkout")

    if approval is None:
        errors.append("receipt approval record is required for binding")
        return errors
    if not isinstance(approval, Mapping):
        errors.append("receipt approval must be a JSON object")
        return errors

    errors.extend(approval_schema_errors(approval, checkout_root=checkout_root))
    identity = {
        field: receipt.get(field)
        for field in (
            "plan",
            "phase",
            "subset",
            "plan_id",
            "reviewed_commit",
            "inventory_sha256",
            "output_dir",
            "python_version",
            "environment_lock_sha256",
            "experiment_module",
            "input_bindings",
        )
        if field in receipt
    }
    errors.extend(approval_identity_errors(approval, identity))
    # Approval files normally do not repeat their own path; compare only when
    # the approval explicitly records it.
    if "approval_path" in approval and receipt.get("approval_path") != approval.get(
        "approval_path"
    ):
        errors.append("receipt.approval_path does not match its approval record")
    if approval_sha256 is not None:
        errors.extend(_identity_errors(approval_sha256, "approval_sha256", digest=True))
        if receipt.get("approval_file_sha256") != approval_sha256:
            errors.append(
                "receipt.approval_file_sha256 does not match the approval file"
            )

    errors.extend(
        _input_binding_errors(receipt.get("input_bindings"), "receipt.input_bindings")
    )

    receipt_experiment_module = receipt.get("experiment_module")
    if receipt_experiment_module != approval.get("experiment_module"):
        errors.append("receipt.experiment_module does not match approval")

    receipt_bindings = receipt.get("input_bindings")
    approval_bindings = approval.get("input_bindings")
    if isinstance(receipt_bindings, Mapping) and isinstance(approval_bindings, Mapping):
        if set(receipt_bindings.keys()) != set(approval_bindings.keys()):
            errors.append("receipt.input_bindings keys do not match approval")
        else:
            for key in receipt_bindings:
                if receipt_bindings[key] != approval_bindings[key]:
                    errors.append(
                        f"receipt.input_bindings.{key} does not match approval"
                    )
    elif receipt_bindings != approval_bindings:
        errors.append("receipt.input_bindings does not match approval")

    if isinstance(receipt_bindings, Mapping) and isinstance(artifact_hashes, Mapping):
        for key, binding in receipt_bindings.items():
            if not isinstance(binding, Mapping):
                continue
            if key not in artifact_hashes:
                errors.append(
                    f"input binding '{key}' is missing from receipt.artifact_hashes"
                )
            elif artifact_hashes[key] != binding.get("sha256"):
                errors.append(
                    f"input binding '{key}' digest does not match receipt.artifact_hashes"
                )

    if isinstance(receipt_bindings, Mapping):
        errors.extend(
            _summary_binding_errors(
                receipt_bindings,
                receipt.get("config_path"),
                receipt.get("config_sha256"),
                "receipt.config",
            )
        )
        errors.extend(
            _summary_binding_errors(
                receipt_bindings,
                receipt.get("policy_path"),
                receipt.get("policy_sha256"),
                "receipt.policy",
            )
        )

    return errors


def artifact_set_errors(
    artifact_set: Any,
    receipt: Any = None,
    approval: Any = None,
    approval_sha256: Optional[str] = None,
    expected_artifacts: Optional[Iterable[str]] = None,
    checkout_root: Any = None,
) -> List[str]:
    """Validate a completed receipt and the artifact hashes bound to it.

    The artifact set is fail-closed: there is no auto-seal, implicit completion,
    reuse of another receipt, or digest derived from anything but the listed
    files.  An artifact that is present without a receipt, missing from the
    receipt, or has a different digest leaves the set incomplete/corrupt.
    """

    errors: List[str] = []
    if not isinstance(artifact_set, Mapping):
        return ["artifact set must be a JSON object"]

    bound_receipt = receipt if receipt is not None else artifact_set.get("receipt")
    if bound_receipt is None:
        errors.append("artifact set has no matching completed receipt")
    errors.extend(
        receipt_errors(
            bound_receipt,
            approval=approval,
            approval_sha256=approval_sha256,
            require_completed=True,
            checkout_root=checkout_root,
        )
    )
    if not isinstance(bound_receipt, Mapping):
        return errors

    artifacts = artifact_set.get("artifacts", artifact_set)
    if not isinstance(artifacts, Mapping):
        errors.append("artifact set artifacts must be an object")
        return errors

    receipt_hashes = bound_receipt.get("artifact_hashes")
    if not isinstance(receipt_hashes, Mapping):
        return errors

    for name, digest in artifacts.items():
        if not isinstance(name, str) or not name.strip():
            errors.append("artifact set keys must be non-empty strings")
            continue
        if name == "receipt" or name == "artifacts":
            continue
        errors.extend(_identity_errors(digest, f"artifact.{name}", digest=True))
        if name not in receipt_hashes:
            errors.append(f"artifact.{name} has no receipt binding")
        elif digest != receipt_hashes[name]:
            errors.append(f"artifact.{name} digest does not match its receipt")

    for name, digest in receipt_hashes.items():
        if name not in artifacts:
            errors.append(f"artifact.{name} is missing from the artifact set")
        elif artifacts.get(name) != digest:
            errors.append(f"artifact.{name} digest does not match its receipt")

    if expected_artifacts is not None:
        try:
            expected_values = list(expected_artifacts)
        except TypeError:
            expected_values = []
            errors.append("expected artifact names must be an iterable of strings")
        expected = set()
        for name in expected_values:
            if not isinstance(name, str) or not name.strip():
                errors.append("expected artifact names must be non-empty strings")
                continue
            expected.add(name)
        actual = set(k for k in artifacts if k not in {"receipt", "artifacts"})
        for name in _safe_sorted(expected - actual):
            errors.append(f"artifact.{name} is required")
        for name in _safe_sorted(actual - expected):
            errors.append(f"artifact.{name} is not in the expected set")

    for identity in ("invocation_id", "phase", "subset", "plan_id", "reviewed_commit"):
        if identity in artifact_set and artifact_set.get(identity) != bound_receipt.get(
            identity
        ):
            errors.append(f"artifact set {identity} does not match its receipt")
    if "run_ids" in artifact_set and artifact_set.get("run_ids") != bound_receipt.get(
        "run_ids"
    ):
        errors.append("artifact set run_ids do not match its receipt")

    return errors


def approval_path(
    plan: str,
    phase: str,
    subset: str,
    approval_id: str,
    *,
    approval_root: Any = None,
    checkout_root: Any = None,
    root: Any = None,
) -> str:
    """Return a canonical approval-file path outside the source checkout."""

    for field, value in (
        ("plan", plan),
        ("phase", phase),
        ("subset", subset),
        ("approval_id", approval_id),
    ):
        if not isinstance(value, str) or not _SAFE_COMPONENT.fullmatch(value):
            raise ValueError(f"{field} is not a safe path component")

    root_value = approval_root or root or os.environ.get("SAEA_APPROVAL_ROOT")
    if root_value is None:
        root_value = Path.home() / ".saea-approvals"
    root, root_errors = _canonical_path(root_value, "approval_root")
    if root_errors:
        raise ValueError(root_errors[0])
    assert root is not None

    checkout = None
    if checkout_root is not None:
        checkout, checkout_errors = _canonical_path(checkout_root, "checkout_root")
        if checkout_errors:
            raise ValueError(checkout_errors[0])
    if checkout and _inside(root, checkout):
        raise ValueError("approval_root must be outside the checkout")

    result = os.path.join(root, plan, phase, subset, f"{approval_id}.json")
    canonical, path_errors = _canonical_path(result, "approval_path")
    if path_errors or canonical is None:
        raise ValueError(path_errors[0] if path_errors else "invalid approval path")
    return canonical


# ---------------------------------------------------------------------------
# P2P order/trade ledger.
# ---------------------------------------------------------------------------


def _orders_from_artifact(artifact: Mapping[str, Any]) -> List[Mapping[str, Any]]:
    orders: List[Mapping[str, Any]] = []
    raw_orders = artifact.get("orders")
    if isinstance(raw_orders, (list, tuple)):
        orders.extend(o for o in raw_orders if isinstance(o, Mapping))
    book = artifact.get("order_book")
    if isinstance(book, Mapping):
        for key in ("buy_orders", "sell_orders"):
            values = book.get(key)
            if isinstance(values, (list, tuple)):
                orders.extend(o for o in values if isinstance(o, Mapping))
    for key in ("buy_orders", "sell_orders"):
        values = artifact.get(key)
        if isinstance(values, (list, tuple)):
            orders.extend(o for o in values if isinstance(o, Mapping))
    return orders


def _trades_from_artifact(artifact: Mapping[str, Any]) -> List[Mapping[str, Any]]:
    for key in ("bilateral_trades", "p2p_trades"):
        values = artifact.get(key)
        if isinstance(values, (list, tuple)):
            return [t for t in values if isinstance(t, Mapping)]
    values = artifact.get("trades")
    if isinstance(values, (list, tuple)):
        return [t for t in values if isinstance(t, Mapping)]
    return []


def _ledger_container_errors(artifact: Mapping[str, Any]) -> List[str]:
    """Reject malformed ledger containers instead of silently dropping rows."""

    errors: List[str] = []
    order_containers: List[Tuple[str, Any]] = []
    if "orders" in artifact:
        order_containers.append(("orders", artifact.get("orders")))
    if "order_book" in artifact:
        book = artifact.get("order_book")
        if not isinstance(book, Mapping):
            errors.append("order_book must be an object")
        else:
            for key in ("buy_orders", "sell_orders"):
                if key in book:
                    order_containers.append((f"order_book.{key}", book.get(key)))
    for key in ("buy_orders", "sell_orders"):
        if key in artifact:
            order_containers.append((key, artifact.get(key)))

    for name, values in order_containers:
        if not isinstance(values, (list, tuple)):
            errors.append(f"{name} must be a list")
            continue
        for index, row in enumerate(values):
            if not isinstance(row, Mapping):
                errors.append(f"{name}[{index}] must be an object")

    trade_container: Optional[Tuple[str, Any]] = None
    for key in ("bilateral_trades", "p2p_trades"):
        if key in artifact:
            trade_container = (key, artifact.get(key))
            break
    if trade_container is None and isinstance(artifact.get("trades"), (list, tuple)):
        trade_container = ("trades", artifact.get("trades"))
    if trade_container is not None:
        name, values = trade_container
        if not isinstance(values, (list, tuple)):
            errors.append(f"{name} must be a list")
        else:
            for index, row in enumerate(values):
                if not isinstance(row, Mapping):
                    errors.append(f"{name}[{index}] must be an object")
    return errors


def _has_ledger_containers(artifact: Mapping[str, Any]) -> bool:
    return any(
        key in artifact
        for key in (
            "orders",
            "order_book",
            "buy_orders",
            "sell_orders",
            "bilateral_trades",
            "p2p_trades",
        )
    ) or isinstance(artifact.get("trades"), (list, tuple))


def _order_side(order: Mapping[str, Any]) -> Optional[str]:
    side = order.get("side")
    if isinstance(side, str):
        value = side.lower()
        if value in {"buy", "bid"}:
            return "buy"
        if value in {"sell", "ask"}:
            return "sell"
    return None


def _order_status(order: Mapping[str, Any]) -> Optional[str]:
    status = order.get("status")
    return status.lower() if isinstance(status, str) else None


def _validate_order_ledger(
    orders: Sequence[Any],
    trades: Sequence[Any],
    *,
    expected_timestamp: Optional[int] = None,
) -> Tuple[List[str], Dict[str, Mapping[str, Any]], Dict[str, List[Mapping[str, Any]]]]:
    errors: List[str] = []
    by_id: Dict[str, Mapping[str, Any]] = {}
    attributed: Dict[str, List[Mapping[str, Any]]] = {}

    for index, raw in enumerate(orders):
        prefix = f"orders[{index}]"
        if not isinstance(raw, Mapping):
            errors.append(f"{prefix} must be an object")
            continue
        order_id = raw.get("order_id")
        if not isinstance(order_id, str) or not order_id.strip():
            errors.append(f"{prefix}.order_id must be a non-empty string")
            continue
        if order_id in by_id:
            errors.append(f"duplicate order_id {order_id!r}")
            continue
        by_id[order_id] = raw
        if _order_side(raw) is None:
            errors.append(f"{prefix}.side must be buy or sell")
        if (
            not isinstance(raw.get("building_id"), str)
            or not raw["building_id"].strip()
        ):
            errors.append(f"{prefix}.building_id must be a non-empty string")
        errors.extend(
            _number_errors(
                raw.get("price_per_kwh"), f"{prefix}.price_per_kwh", nonnegative=True
            )
        )
        errors.extend(
            _number_errors(
                raw.get("quantity_kwh"), f"{prefix}.quantity_kwh", positive=True
            )
        )
        filled = raw.get("filled_quantity_kwh", raw.get("filled_kwh", 0.0))
        errors.extend(
            _number_errors(filled, f"{prefix}.filled_quantity_kwh", nonnegative=True)
        )
        if _is_number(raw.get("quantity_kwh")) and _is_number(filled):
            if float(filled) > float(raw["quantity_kwh"]) + TOLERANCE:
                errors.append(f"{prefix} is overfilled")
        if not _is_safe_int(raw.get("timestamp")):
            errors.append(f"{prefix}.timestamp must be a safe integer")
        elif (
            expected_timestamp is not None
            and raw.get("timestamp") != expected_timestamp
        ):
            errors.append(f"{prefix}.timestamp does not match the market timestep")
        status = _order_status(raw)
        if status not in {
            None,
            "pending",
            "partial",
            "filled",
            "cancelled",
            "rejected",
        }:
            errors.append(f"{prefix}.status is not recognised")
        if status == "cancelled" and raw.get("filled_quantity_kwh") not in (None, 0.0):
            errors.append(f"{prefix} cancelled order must have zero filled quantity")
        if (
            status == "filled"
            and _is_number(raw.get("quantity_kwh"))
            and _is_number(filled)
        ):
            if not _approx(filled, raw["quantity_kwh"]):
                errors.append(f"{prefix} filled status does not match its quantity")

    trade_ids: set[str] = set()
    for index, raw in enumerate(trades):
        prefix = f"trades[{index}]"
        if not isinstance(raw, Mapping):
            errors.append(f"{prefix} must be an object")
            continue
        trade_id = raw.get("trade_id")
        if not isinstance(trade_id, str) or not trade_id.strip():
            errors.append(f"{prefix}.trade_id must be a non-empty string")
        elif trade_id in trade_ids:
            errors.append(f"duplicate trade_id {trade_id!r}")
        else:
            trade_ids.add(trade_id)
        buyer_id = raw.get("buyer_id")
        seller_id = raw.get("seller_id")
        if not isinstance(buyer_id, str) or not buyer_id.strip():
            errors.append(f"{prefix}.buyer_id must be a non-empty string")
        if not isinstance(seller_id, str) or not seller_id.strip():
            errors.append(f"{prefix}.seller_id must be a non-empty string")
        if buyer_id == seller_id:
            errors.append(f"{prefix} buyer and seller must differ")
        errors.extend(
            _number_errors(
                raw.get("quantity_kwh"), f"{prefix}.quantity_kwh", positive=True
            )
        )
        errors.extend(
            _number_errors(
                raw.get("price_per_kwh"), f"{prefix}.price_per_kwh", nonnegative=True
            )
        )
        if not _is_safe_int(raw.get("timestamp")):
            errors.append(f"{prefix}.timestamp must be a safe integer")
        elif (
            expected_timestamp is not None
            and raw.get("timestamp") != expected_timestamp
        ):
            errors.append(f"{prefix}.timestamp does not match the market timestep")

        buyer_order_id = raw.get("buyer_order_id")
        seller_order_id = raw.get("seller_order_id")
        for side, order_id, expected_building in (
            ("buy", buyer_order_id, buyer_id),
            ("sell", seller_order_id, seller_id),
        ):
            if not isinstance(order_id, str) or not order_id.strip():
                errors.append(f"{prefix}.{side}_order_id must be a non-empty string")
                continue
            order = by_id.get(order_id)
            if order is None:
                errors.append(f"{prefix}.{side}_order_id does not resolve to an order")
                continue
            if _order_side(order) != side:
                errors.append(f"{prefix}.{side}_order_id references the wrong side")
            if order.get("building_id") != expected_building:
                errors.append(f"{prefix}.{side}_order_id references another building")
            errors.extend(
                _number_errors(
                    order.get("price_per_kwh"),
                    f"{prefix}.{side}_order_id.price_per_kwh",
                    nonnegative=True,
                )
            )
            if _is_number(raw.get("price_per_kwh")) and _is_number(
                order.get("price_per_kwh")
            ):
                ask = float(order["price_per_kwh"])
                if side == "buy":
                    if float(raw["price_per_kwh"]) > ask + TOLERANCE:
                        errors.append(f"{prefix} price exceeds the buyer bid")
                else:
                    if float(raw["price_per_kwh"]) < ask - TOLERANCE:
                        errors.append(f"{prefix} price is below the seller ask")
            attributed.setdefault(order_id, []).append(raw)

        if _is_number(raw.get("quantity_kwh")):
            buyer_payment = raw.get("buyer_payment_usd")
            seller_revenue = raw.get("seller_revenue_usd")
            expected_value = float(raw["quantity_kwh"]) * float(
                raw.get("price_per_kwh", 0.0)
            )
            if buyer_payment is not None and not _approx(buyer_payment, expected_value):
                errors.append(f"{prefix}.buyer_payment_usd is inconsistent")
            if seller_revenue is not None and not _approx(
                seller_revenue, expected_value
            ):
                errors.append(f"{prefix}.seller_revenue_usd is inconsistent")
            if buyer_payment is not None and seller_revenue is not None:
                if not _approx(buyer_payment, seller_revenue):
                    errors.append(f"{prefix} payment and revenue differ")

    for order_id, order in by_id.items():
        filled = order.get("filled_quantity_kwh", order.get("filled_kwh", 0.0))
        if not _is_number(filled):
            continue
        trades_for_order = attributed.get(order_id, [])
        if float(filled) > 0 and not trades_for_order:
            errors.append(f"filled order {order_id!r} has no bilateral trade")
        total = sum(
            float(t.get("quantity_kwh", 0.0))
            for t in trades_for_order
            if _is_number(t.get("quantity_kwh"))
        )
        if not _approx(total, filled):
            errors.append(f"filled order {order_id!r} does not reconcile to its trades")
        status = _order_status(order)
        if status == "pending" and float(filled) > 0:
            errors.append(f"order {order_id!r} is pending but has fills")
        if status == "partial" and not (
            0 < float(filled) < float(order.get("quantity_kwh", 0.0)) - TOLERANCE
        ):
            errors.append(f"order {order_id!r} partial status is inconsistent")

    return errors, by_id, attributed


def _validate_p2p_price_and_volume(
    trades: Sequence[Mapping[str, Any]],
    *,
    clearing_price: Any,
    total_volume_kwh: Any,
) -> List[str]:
    errors: List[str] = []
    volume = sum(
        float(t.get("quantity_kwh", 0.0))
        for t in trades
        if _is_number(t.get("quantity_kwh"))
    )
    if _is_number(total_volume_kwh) and not _approx(total_volume_kwh, volume):
        errors.append("total_volume_kwh does not equal bilateral trade volume")
    if trades:
        if not _is_number(clearing_price):
            errors.append("clearing_price must be a finite number when trades exist")
        else:
            prices = [
                float(t["price_per_kwh"])
                for t in trades
                if _is_number(t.get("price_per_kwh"))
            ]
            if len(prices) != len(trades):
                errors.append("every trade must have a finite price_per_kwh")
            else:
                if any(
                    abs(price - float(clearing_price)) > TOLERANCE for price in prices
                ):
                    errors.append("trade prices are not uniform at clearing_price")
    elif _is_number(clearing_price) and abs(float(clearing_price)) > TOLERANCE:
        errors.append("zero-volume batch must have clearing_price 0")
    return errors


def validate_p2p_artifact(
    artifact: Any,
    *,
    expected_members: Optional[Iterable[str]] = None,
    timestep_hours: Optional[float] = None,
    expected_timestep: Optional[int] = None,
) -> List[str]:
    """Validate a bilateral order/trade artifact in isolation."""

    if not isinstance(artifact, Mapping):
        return ["p2p artifact must be a JSON object"]
    errors: List[str] = []
    errors.extend(_ledger_container_errors(artifact))
    orders = _orders_from_artifact(artifact)
    trades = _trades_from_artifact(artifact)
    if not orders and not trades:
        errors.append("p2p artifact must contain orders or bilateral trades")
        return errors

    ledger_errors, by_id, _ = _validate_order_ledger(
        orders, trades, expected_timestamp=expected_timestep
    )
    errors.extend(ledger_errors)
    errors.extend(
        _validate_p2p_price_and_volume(
            trades,
            clearing_price=artifact.get("clearing_price"),
            total_volume_kwh=artifact.get(
                "total_volume_kwh",
                sum(
                    float(t.get("quantity_kwh", 0.0))
                    for t in trades
                    if _is_number(t.get("quantity_kwh"))
                ),
            ),
        )
    )

    if expected_members is not None:
        expected = {str(m) for m in expected_members}
        listed = {
            str(o.get("building_id"))
            for o in by_id.values()
            if isinstance(o.get("building_id"), str)
        }
        if listed and not listed.issubset(expected):
            errors.append("p2p orders contain unexpected members")

    if timestep_hours is not None:
        errors.extend(_number_errors(timestep_hours, "timestep_hours", positive=True))
        if expected_timestep is None:
            timestamps = {t.get("timestamp") for t in trades}
            if len(timestamps) > 1:
                errors.append("bilateral trades span more than one timestep")

    total_bought = sum(
        float(t.get("quantity_kwh", 0.0))
        for t in trades
        if _is_number(t.get("quantity_kwh"))
    )
    total_sold = sum(
        float(t.get("quantity_kwh", 0.0))
        for t in trades
        if _is_number(t.get("quantity_kwh"))
    )
    if not _approx(total_bought, total_sold):
        errors.append("bilateral buyer and seller quantities are not conserved")
    return errors


# ---------------------------------------------------------------------------
# Market artifact.
# ---------------------------------------------------------------------------


def _external_grid_payload(artifact: Mapping[str, Any]) -> Optional[Mapping[str, Any]]:
    for key in ("external_grid", "external_grid_residual"):
        value = artifact.get(key)
        if isinstance(value, Mapping):
            return value
    return None


def _member_flow(row: Mapping[str, Any], *names: str) -> Optional[float]:
    for name in names:
        value = row.get(name)
        if _is_number(value):
            return float(value)
    return None


def _unmatched_order_flows(
    orders: Sequence[Mapping[str, Any]], timestep_hours: float
) -> Tuple[Dict[str, float], Dict[str, float]]:
    unmatched_import: Dict[str, float] = {}
    unmatched_export: Dict[str, float] = {}
    for order in orders:
        side = _order_side(order)
        member = order.get("building_id")
        if side is None or not isinstance(member, str):
            continue
        status = _order_status(order)
        if status in {"cancelled", "rejected"}:
            continue
        quantity = order.get("quantity_kwh")
        filled = order.get("filled_quantity_kwh", order.get("filled_kwh", 0.0))
        if not _is_number(quantity) or not _is_number(filled):
            continue
        remaining_kwh = max(0.0, float(quantity) - float(filled))
        if remaining_kwh <= TOLERANCE:
            continue
        remaining_kw = remaining_kwh / timestep_hours
        target = unmatched_import if side == "buy" else unmatched_export
        target[member] = target.get(member, 0.0) + remaining_kw
    return unmatched_import, unmatched_export


def _validate_external_grid(
    payload: Mapping[str, Any],
    *,
    trades: Mapping[str, Any],
    orders: Sequence[Mapping[str, Any]],
    expected_members: Optional[set[str]],
    timestep_hours: float,
    errors: List[str],
) -> None:
    if payload.get("residual_pool_semantics") != RESIDUAL_POOL_SEMANTICS:
        errors.append(
            f"external_grid.residual_pool_semantics must be {RESIDUAL_POOL_SEMANTICS!r}"
        )
    members = payload.get("members", payload.get("by_member"))
    if not isinstance(members, Mapping):
        errors.append("external_grid.members must be an object")
        return
    member_ids = {str(key) for key in members}
    if expected_members is not None and member_ids != expected_members:
        errors.append("external_grid members do not match expected members")
    unmatched_import, unmatched_export = _unmatched_order_flows(orders, timestep_hours)

    for member, raw in members.items():
        prefix = f"external_grid.members.{member}"
        if not isinstance(raw, Mapping):
            errors.append(f"{prefix} must be an object")
            continue
        baseline_import = _member_flow(
            raw, "baseline_import_kw", "baseline_grid_import_kw"
        )
        baseline_export = _member_flow(
            raw, "baseline_export_kw", "baseline_grid_export_kw"
        )
        matched_import = _member_flow(
            raw, "matched_p2p_import_kw", "p2p_import_kw", "matched_import_kw"
        )
        matched_export = _member_flow(
            raw, "matched_p2p_export_kw", "p2p_export_kw", "matched_export_kw"
        )
        grid_import = _member_flow(
            raw, "grid_import_kw", "import_kw", "actual_import_kw"
        )
        grid_export = _member_flow(
            raw, "grid_export_kw", "export_kw", "actual_export_kw"
        )
        if None in (
            baseline_import,
            baseline_export,
            matched_import,
            matched_export,
            grid_import,
            grid_export,
        ):
            errors.append(f"{prefix} is missing an external-grid flow field")
            continue
        assert baseline_import is not None
        assert baseline_export is not None
        assert matched_import is not None
        assert matched_export is not None
        assert grid_import is not None
        assert grid_export is not None
        if (
            min(
                baseline_import,
                baseline_export,
                matched_import,
                matched_export,
                grid_import,
                grid_export,
            )
            < -TOLERANCE
        ):
            errors.append(f"{prefix} flows must be non-negative")
        trade_kw = (
            float(trades.get(member, 0.0))
            if _is_number(trades.get(member, 0.0))
            else 0.0
        )
        expected_import = max(0.0, trade_kw)
        expected_export = max(0.0, -trade_kw)
        if not _approx(matched_import, expected_import):
            errors.append(
                f"{prefix}.matched_p2p_import_kw does not match aggregate trade"
            )
        if not _approx(matched_export, expected_export):
            errors.append(
                f"{prefix}.matched_p2p_export_kw does not match aggregate trade"
            )
        expected_grid_import = max(0.0, baseline_import - matched_import)
        expected_grid_export = max(0.0, baseline_export - matched_export)
        if not _approx(grid_import, expected_grid_import):
            errors.append(f"{prefix}.grid_import_kw residual arithmetic is wrong")
        if not _approx(grid_export, expected_grid_export):
            errors.append(f"{prefix}.grid_export_kw residual arithmetic is wrong")

        member_unmatched_import = unmatched_import.get(str(member), 0.0)
        member_unmatched_export = unmatched_export.get(str(member), 0.0)
        if baseline_import + TOLERANCE < matched_import + member_unmatched_import:
            errors.append(
                f"{prefix}.baseline_import_kw does not retain unmatched P2P demand"
            )
        if grid_import + TOLERANCE < member_unmatched_import:
            errors.append(
                f"{prefix} unmatched P2P demand must remain on the external grid"
            )
        if baseline_export + TOLERANCE < matched_export + member_unmatched_export:
            errors.append(
                f"{prefix}.baseline_export_kw does not retain unmatched P2P supply"
            )
        if grid_export + TOLERANCE < member_unmatched_export:
            errors.append(
                f"{prefix} unmatched P2P supply must remain on the external grid"
            )
        if _is_number(raw.get("baseline_import_kwh")) or _is_number(
            raw.get("grid_import_kwh")
        ):
            bi = raw.get("baseline_import_kwh")
            gi = raw.get("grid_import_kwh")
            if not _approx(bi, baseline_import * timestep_hours):
                errors.append(f"{prefix}.baseline_import_kwh arithmetic is wrong")
            if not _approx(gi, grid_import * timestep_hours):
                errors.append(f"{prefix}.grid_import_kwh arithmetic is wrong")

    residual_pool = payload.get("residual_pool_kwh", payload.get("residual_pool", 0.0))
    if _is_number(residual_pool) and abs(float(residual_pool)) > TOLERANCE:
        errors.append("external_grid must not invent a residual energy pool")
    elif isinstance(residual_pool, Mapping):
        for name, value in residual_pool.items():
            if _is_number(value) and abs(float(value)) > TOLERANCE:
                errors.append(
                    f"external_grid.residual_pool.{name} must be zero; unmatched P2P energy stays on the grid"
                )


def validate_market_artifact(
    artifact: Any,
    *,
    expected_members: Optional[Iterable[str]] = None,
    timestep_hours: float = 0.25,
    expected_market_type: Optional[str] = None,
    expected_timestep: Optional[int] = None,
) -> List[str]:
    """Validate one market row using the runtime's kW/kWh conventions."""

    errors: List[str] = []
    if not isinstance(artifact, Mapping):
        return ["market artifact must be a JSON object"]

    errors.extend(_number_errors(timestep_hours, "timestep_hours", positive=True))
    hours = float(timestep_hours) if _is_number(timestep_hours) else 0.25
    if "timestep" in artifact and not _is_safe_int(artifact.get("timestep")):
        errors.append("timestep must be a safe integer")

    market_type = artifact.get("market_type")
    if not isinstance(market_type, str) or market_type not in SUPPORTED_MARKET_TYPES:
        errors.append("market_type is not a supported runtime market type")
    if expected_market_type is not None and market_type != expected_market_type:
        errors.append("market_type does not match the pricing regime")

    trades_raw = artifact.get("trades")
    settlements_raw = artifact.get("settlements")
    if not isinstance(trades_raw, Mapping):
        errors.append("trades must be an object")
        trades: Mapping[str, Any] = {}
    else:
        trades = trades_raw
    if not isinstance(settlements_raw, Mapping):
        errors.append("settlements must be an object")
        settlements: Mapping[str, Any] = {}
    else:
        settlements = settlements_raw

    expected: Optional[set[str]] = None
    if expected_members is not None:
        expected = {str(member) for member in expected_members}
        if not expected:
            errors.append("expected_members must not be empty")
        trade_members = {str(member) for member in trades}
        if trade_members != expected:
            errors.append("trades members do not match expected members")
        settlement_members = {str(member) for member in settlements}
        if market_type == "p2p":
            # The runtime P2P path creates settlement keys only for matched
            # participants.  A missing zero-trade member is the canonical zero;
            # an unknown or missing active participant is still an error.
            active = {
                str(member)
                for member, trade in trades.items()
                if _is_number(trade) and abs(float(trade)) > TOLERANCE
            }
            if not active.issubset(settlement_members):
                errors.append(
                    "settlements members do not match active P2P participants"
                )
            if not settlement_members.issubset(expected):
                errors.append("settlements contain unexpected members")
        elif settlement_members != expected:
            errors.append("settlements members do not match expected members")

    for member, trade in trades.items():
        if not isinstance(member, str) or not member:
            errors.append("trade keys must be non-empty strings")
        errors.extend(_number_errors(trade, f"trades.{member}"))
    for member, amount in settlements.items():
        if not isinstance(member, str) or not member:
            errors.append("settlement keys must be non-empty strings")
        errors.extend(_number_errors(amount, f"settlements.{member}"))

    if all(_is_number(value) for value in trades.values()) and trades:
        if abs(sum(float(value) for value in trades.values())) > TOLERANCE:
            errors.append("trades do not conserve power (sum must be zero)")
    elif not trades:
        errors.append("trades must include every member, including zero trades")

    clearing_price = artifact.get("clearing_price")
    errors.extend(_number_errors(clearing_price, "clearing_price", nonnegative=True))
    total_volume = artifact.get("total_volume_kwh")
    errors.extend(_number_errors(total_volume, "total_volume_kwh", nonnegative=True))

    total_kw = sum(abs(float(value)) for value in trades.values() if _is_number(value))
    expected_volume = total_kw / 2.0 * hours
    if _is_number(total_volume) and not _approx(total_volume, expected_volume):
        errors.append("total_volume_kwh does not equal net kW trades times hours")
    if expected_volume <= TOLERANCE:
        if _is_number(clearing_price) and abs(float(clearing_price)) > TOLERANCE:
            errors.append("zero-volume market must have clearing_price 0")
        for member, amount in settlements.items():
            if _is_number(amount) and abs(float(amount)) > TOLERANCE:
                errors.append(f"zero-volume settlement for {member} must be zero")

    if _is_number(clearing_price):
        price = float(clearing_price)
        if market_type == "p2p":
            for member, amount in settlements.items():
                trade_kw = trades.get(member)
                if not _is_number(trade_kw):
                    continue
                expected_amount = -float(trade_kw) * hours * price
                if not _approx(amount, expected_amount):
                    errors.append(
                        f"settlements.{member} does not match P2P trade x hours x price"
                    )
            # A zero-trade member that is present must be exactly zero.
            for member in settlements:
                if (
                    _is_number(trades.get(member))
                    and abs(float(trades[member])) <= TOLERANCE
                ):
                    if not _approx(settlements[member], 0.0):
                        errors.append(
                            f"zero-trade settlement for {member} must be zero"
                        )
        else:
            for member, trade in trades.items():
                if not _is_number(trade):
                    continue
                expected_amount = -float(trade) * hours * price
                if not _approx(settlements.get(member, 0.0), expected_amount):
                    errors.append(
                        f"settlements.{member} does not match -trade x hours x price"
                    )
                if abs(float(trade)) <= TOLERANCE and not _approx(
                    settlements.get(member, 0.0), 0.0
                ):
                    errors.append(f"zero-trade settlement for {member} must be zero")
            if settlements and any(
                _is_number(v) and abs(float(v)) > TOLERANCE
                for v in settlements.values()
            ):
                if (
                    abs(sum(float(v) for v in settlements.values() if _is_number(v)))
                    > TOLERANCE
                ):
                    errors.append("settlements do not conserve money")

    bilateral = _trades_from_artifact(artifact)
    orders = _orders_from_artifact(artifact)
    if _has_ledger_containers(artifact):
        errors.extend(
            validate_p2p_artifact(
                artifact,
                expected_members=expected,
                timestep_hours=hours,
                expected_timestep=expected_timestep,
            )
        )
    if orders or bilateral:
        if bilateral:
            ledger_errors, _, attributed = _validate_order_ledger(
                orders, bilateral, expected_timestamp=expected_timestep
            )
            # _validate_order_ledger is already reported by validate_p2p_artifact;
            # reuse only attribution for the cross-ledger identity below.
            del ledger_errors
            derived_kw: Dict[str, float] = {}
            for trade in bilateral:
                quantity = trade.get("quantity_kwh")
                if not _is_number(quantity):
                    continue
                buyer = trade.get("buyer_id")
                seller = trade.get("seller_id")
                if isinstance(buyer, str):
                    derived_kw[buyer] = (
                        derived_kw.get(buyer, 0.0) + float(quantity) / hours
                    )
                if isinstance(seller, str):
                    derived_kw[seller] = (
                        derived_kw.get(seller, 0.0) - float(quantity) / hours
                    )
            for member in set(derived_kw) | set(trades):
                if not _approx(derived_kw.get(member, 0.0), trades.get(member, 0.0)):
                    errors.append(
                        f"trades.{member} does not match bilateral quantities / timestep_hours"
                    )
            for order_id, rows in attributed.items():
                if len(rows) != len({t.get("trade_id") for t in rows}):
                    errors.append(f"order {order_id!r} has duplicate attributed trades")
            if _is_number(total_volume) and not _approx(
                total_volume,
                sum(
                    float(t["quantity_kwh"])
                    for t in bilateral
                    if _is_number(t.get("quantity_kwh"))
                ),
            ):
                errors.append("total_volume_kwh does not equal bilateral quantity")

    external = _external_grid_payload(artifact)
    if external is not None:
        _validate_external_grid(
            external,
            trades=trades,
            orders=orders,
            expected_members=expected,
            timestep_hours=hours,
            errors=errors,
        )

    return errors


# ---------------------------------------------------------------------------
# Settlement artifact.
# ---------------------------------------------------------------------------


def _market_rows(market_results: Any) -> List[Mapping[str, Any]]:
    if isinstance(market_results, Mapping):
        for key in ("rows", "market_results", "results"):
            value = market_results.get(key)
            if isinstance(value, (list, tuple)):
                return [row for row in value if isinstance(row, Mapping)]
        return [market_results] if market_results.get("trades") is not None else []
    if isinstance(market_results, (list, tuple)):
        return [row for row in market_results if isinstance(row, Mapping)]
    return []


def _interval_for_timestep(
    intervals: Sequence[Mapping[str, Any]], timestep: int
) -> Optional[int]:
    for position, interval in enumerate(intervals):
        start = interval.get("start_timestep")
        end = interval.get("end_timestep")
        if _is_safe_int(start) and _is_safe_int(end) and start <= timestep <= end:
            return position
    return None


def validate_settlement_artifact(
    artifact: Any,
    *,
    market_results: Any = None,
    expected_members: Optional[Iterable[str]] = None,
    timestep_minutes: Optional[int] = None,
    expected_cost_basis: Optional[str] = None,
    expected_market_type: Optional[str] = None,
) -> List[str]:
    """Validate per-member settlement formulas and interval linkage."""

    errors: List[str] = []
    if not isinstance(artifact, Mapping):
        return ["settlement artifact must be a JSON object"]

    members_raw = artifact.get("building_settlements")
    if not isinstance(members_raw, Mapping):
        return ["building_settlements must be an object"]
    members: Mapping[str, Any] = members_raw

    expected: Optional[set[str]] = None
    if expected_members is not None:
        expected = {str(member) for member in expected_members}
        if {str(key) for key in members} != expected:
            errors.append("building_settlements members do not match expected members")

    metadata = artifact.get("metadata")
    if not isinstance(metadata, Mapping):
        errors.append("settlement.metadata must be an object")
        metadata = {}
    interval_timesteps = metadata.get("settlement_interval_timesteps")
    if interval_timesteps is not None and not _is_safe_int(interval_timesteps):
        errors.append("metadata.settlement_interval_timesteps must be a safe integer")
    settings_timestep = metadata.get("effective_timestep_minutes")
    if settings_timestep is None:
        # Backward compatibility for artifacts written before the native step
        # was recorded explicitly.
        settings_timestep = metadata.get("timestep_minutes")
    if timestep_minutes is None and _is_safe_int(settings_timestep):
        timestep_minutes = int(settings_timestep)
    if timestep_minutes is None:
        errors.append("timestep_minutes is required for settlement validation")
    else:
        errors.extend(
            _number_errors(timestep_minutes, "timestep_minutes", positive=True)
        )
        if _is_safe_int(settings_timestep) and settings_timestep != timestep_minutes:
            errors.append("metadata effective timestep does not match the run")
    market_type = metadata.get("market_type")
    if not isinstance(market_type, str) or market_type not in SUPPORTED_MARKET_TYPES:
        errors.append("settlement.metadata.market_type is invalid")
    if expected_market_type is not None and market_type != expected_market_type:
        errors.append("settlement market_type does not match the pricing regime")

    total_bought = 0.0
    total_sold = 0.0
    total_net = 0.0
    total_cost = 0.0
    total_revenue = 0.0
    baseline_bills: Dict[str, float] = {}
    actual_grid_bills: Dict[str, float] = {}
    actual_total_bills: Dict[str, float] = {}
    savings: Dict[str, float] = {}
    interval_member_totals: Dict[int, Dict[str, float]] = {}

    for member, raw in members.items():
        prefix = f"building_settlements.{member}"
        if not isinstance(raw, Mapping):
            errors.append(f"{prefix} must be an object")
            continue
        numeric_fields = (
            "net_settlement",
            "total_bought_kwh",
            "total_sold_kwh",
            "total_grid_import_kwh",
            "total_grid_export_kwh",
            "baseline_grid_import_kwh",
            "baseline_grid_export_kwh",
            "peak_grid_import_kw",
            "baseline_peak_grid_import_kw",
            "demand_charge_rate",
            "actual_demand_charge",
            "baseline_demand_charge",
            "total_grid_import_cost",
            "total_grid_export_revenue",
            "baseline_grid_import_cost",
            "baseline_grid_export_revenue",
            "total_community_import_cost",
            "total_community_export_revenue",
            "total_community_import_kwh",
            "total_community_export_kwh",
        )
        values: Dict[str, float] = {}
        for field in numeric_fields:
            if field not in raw:
                errors.append(f"{prefix}.{field} is required")
                continue
            field_errors = _number_errors(raw[field], f"{prefix}.{field}")
            errors.extend(field_errors)
            if not field_errors:
                values[field] = float(raw[field])
        for field in (
            "total_bought_kwh",
            "total_sold_kwh",
            "total_grid_import_kwh",
            "total_grid_export_kwh",
            "baseline_grid_import_kwh",
            "baseline_grid_export_kwh",
            "peak_grid_import_kw",
            "baseline_peak_grid_import_kw",
            "demand_charge_rate",
            "actual_demand_charge",
            "baseline_demand_charge",
            "total_grid_import_cost",
            "total_grid_export_revenue",
            "baseline_grid_import_cost",
            "baseline_grid_export_revenue",
            "total_community_import_cost",
            "total_community_export_revenue",
            "total_community_import_kwh",
            "total_community_export_kwh",
        ):
            if field in values and values[field] < -TOLERANCE:
                errors.append(f"{prefix}.{field} must be non-negative")
        if "total_bought_kwh" in values and "total_community_import_kwh" in values:
            if not _approx(
                values["total_bought_kwh"], values["total_community_import_kwh"]
            ):
                errors.append(f"{prefix} bought kWh does not equal community import")
            total_bought += values["total_bought_kwh"]
        if "total_sold_kwh" in values and "total_community_export_kwh" in values:
            if not _approx(
                values["total_sold_kwh"], values["total_community_export_kwh"]
            ):
                errors.append(f"{prefix} sold kWh does not equal community export")
            total_sold += values["total_sold_kwh"]
        if "net_settlement" in values:
            total_net += values["net_settlement"]
        if "total_community_import_cost" in values:
            total_cost += values["total_community_import_cost"]
        if "total_community_export_revenue" in values:
            total_revenue += values["total_community_export_revenue"]

        cost_basis = raw.get("cost_basis")
        if cost_basis not in SUPPORTED_COST_BASES:
            errors.append(f"{prefix}.cost_basis must be tariff or lmp")
        elif expected_cost_basis is not None and cost_basis != expected_cost_basis:
            errors.append(f"{prefix}.cost_basis does not match the run")
        if cost_basis == "lmp":
            for field in ("lmp_cost_usd", "lmp_revenue_usd"):
                if field not in raw:
                    errors.append(f"{prefix}.{field} is required for lmp settlement")
                else:
                    errors.extend(_number_errors(raw[field], f"{prefix}.{field}"))

        member_metadata = raw.get("metadata")
        if not isinstance(member_metadata, Mapping):
            errors.append(f"{prefix}.metadata must be an object")
            continue
        for field in (
            "baseline_grid_bill",
            "actual_grid_bill",
            "actual_total_bill",
            "savings_vs_baseline",
            "self_sufficiency",
        ):
            if field not in member_metadata:
                errors.append(f"{prefix}.metadata.{field} is required")
                continue
            errors.extend(
                _number_errors(member_metadata[field], f"{prefix}.metadata.{field}")
            )

        if all(
            field in values
            for field in (
                "baseline_grid_import_cost",
                "baseline_grid_export_revenue",
                "baseline_peak_grid_import_kw",
                "demand_charge_rate",
                "baseline_demand_charge",
                "total_grid_import_cost",
                "total_grid_export_revenue",
                "peak_grid_import_kw",
                "actual_demand_charge",
                "total_community_import_cost",
                "total_community_export_revenue",
            )
        ):
            expected_baseline_charge = (
                values["baseline_peak_grid_import_kw"] * values["demand_charge_rate"]
            )
            expected_actual_charge = (
                values["peak_grid_import_kw"] * values["demand_charge_rate"]
            )
            if not _approx(values["baseline_demand_charge"], expected_baseline_charge):
                errors.append(f"{prefix}.baseline_demand_charge formula is wrong")
            if not _approx(values["actual_demand_charge"], expected_actual_charge):
                errors.append(f"{prefix}.actual_demand_charge formula is wrong")
            baseline_bill = (
                values["baseline_grid_import_cost"]
                - values["baseline_grid_export_revenue"]
                + values["baseline_demand_charge"]
            )
            actual_grid_bill = (
                values["total_grid_import_cost"]
                - values["total_grid_export_revenue"]
                + values["actual_demand_charge"]
            )
            actual_total_bill = (
                actual_grid_bill
                + values["total_community_import_cost"]
                - values["total_community_export_revenue"]
            )
            baseline_bills[str(member)] = baseline_bill
            actual_grid_bills[str(member)] = actual_grid_bill
            actual_total_bills[str(member)] = actual_total_bill
            member_savings = baseline_bill - actual_total_bill
            savings[str(member)] = member_savings
            if _is_number(member_metadata.get("baseline_grid_bill")) and not _approx(
                member_metadata["baseline_grid_bill"], baseline_bill
            ):
                errors.append(f"{prefix}.metadata.baseline_grid_bill formula is wrong")
            if _is_number(member_metadata.get("actual_grid_bill")) and not _approx(
                member_metadata["actual_grid_bill"], actual_grid_bill
            ):
                errors.append(f"{prefix}.metadata.actual_grid_bill formula is wrong")
            if _is_number(member_metadata.get("actual_total_bill")) and not _approx(
                member_metadata["actual_total_bill"], actual_total_bill
            ):
                errors.append(f"{prefix}.metadata.actual_total_bill formula is wrong")
            if _is_number(member_metadata.get("savings_vs_baseline")) and not _approx(
                member_metadata["savings_vs_baseline"], member_savings
            ):
                errors.append(f"{prefix}.metadata.savings_vs_baseline formula is wrong")

        if "total_community_import_kwh" in values and "total_grid_import_kwh" in values:
            denominator = (
                values["total_grid_import_kwh"] + values["total_community_import_kwh"]
            )
            expected_self_sufficiency = (
                1.0
                if denominator <= TOLERANCE
                else min(1.0, values["total_community_import_kwh"] / denominator)
            )
            if _is_number(member_metadata.get("self_sufficiency")) and not _approx(
                member_metadata["self_sufficiency"], expected_self_sufficiency
            ):
                errors.append(f"{prefix}.metadata.self_sufficiency formula is wrong")

        if all(
            field in values
            for field in (
                "total_community_import_cost",
                "total_community_export_revenue",
                "net_settlement",
            )
        ):
            expected_net = (
                values["total_community_export_revenue"]
                - values["total_community_import_cost"]
            )
            if not _approx(values["net_settlement"], expected_net):
                errors.append(f"{prefix}.net_settlement sign/cost identity is wrong")

        if all(
            field in values
            for field in (
                "baseline_grid_import_kwh",
                "total_grid_import_kwh",
                "total_bought_kwh",
            )
        ):
            if not _approx(
                values["baseline_grid_import_kwh"] - values["total_grid_import_kwh"],
                values["total_bought_kwh"],
                max(TOLERANCE, 1e-5),
            ):
                errors.append(
                    f"{prefix} import residual does not equal community imports"
                )
        if all(
            field in values
            for field in (
                "baseline_grid_export_kwh",
                "total_grid_export_kwh",
                "total_sold_kwh",
            )
        ):
            if not _approx(
                values["baseline_grid_export_kwh"] - values["total_grid_export_kwh"],
                values["total_sold_kwh"],
                max(TOLERANCE, 1e-5),
            ):
                errors.append(
                    f"{prefix} export residual does not equal community exports"
                )

        interval_settlements = raw.get("interval_settlements")
        if not isinstance(interval_settlements, Mapping):
            errors.append(f"{prefix}.interval_settlements must be an object")
        else:
            for key, amount in interval_settlements.items():
                try:
                    index = int(key)
                except (TypeError, ValueError):
                    errors.append(
                        f"{prefix}.interval_settlements has a non-integer key"
                    )
                    continue
                errors.extend(
                    _number_errors(amount, f"{prefix}.interval_settlements.{key}")
                )
                if _is_number(amount):
                    interval_member_totals.setdefault(index, {})[str(member)] = float(
                        amount
                    )

    if not _approx(total_bought, total_sold, max(TOLERANCE, 1e-5)):
        errors.append("community bought and sold energy are not conserved")
    if not _approx(total_net, 0.0, max(TOLERANCE, 1e-5)):
        errors.append("member net settlements do not sum to zero")
    if not _approx(total_cost, total_revenue, max(TOLERANCE, 1e-5)):
        errors.append("community import cost and export revenue differ")

    volume = artifact.get("total_community_volume_kwh")
    errors.extend(
        _number_errors(volume, "total_community_volume_kwh", nonnegative=True)
    )
    if _is_number(volume) and not _approx(volume, total_bought, max(TOLERANCE, 1e-5)):
        errors.append("total_community_volume_kwh does not equal bought energy")
    revenue = artifact.get("total_community_revenue")
    errors.extend(_number_errors(revenue, "total_community_revenue", nonnegative=True))
    if _is_number(revenue) and not _approx(
        revenue, max(total_net, 0.0), max(TOLERANCE, 1e-5)
    ):
        # The runtime computes this as the signed sum; for a conserved market
        # it is zero.  Accept a zero signed sum only.
        if not _approx(revenue, total_net, max(TOLERANCE, 1e-5)):
            errors.append("total_community_revenue does not match net settlements")

    interval_results_raw = artifact.get("interval_results")
    if not isinstance(interval_results_raw, (list, tuple)):
        errors.append("interval_results must be a list")
        interval_results: List[Mapping[str, Any]] = []
    else:
        interval_results = [
            item for item in interval_results_raw if isinstance(item, Mapping)
        ]
        if len(interval_results) != len(interval_results_raw):
            errors.append("every interval result must be an object")

    seen_indices: set[int] = set()
    rows = _market_rows(market_results)
    rows_by_timestep: Dict[int, Mapping[str, Any]] = {}
    for row in rows:
        timestep = row.get("timestep")
        if _is_safe_int(timestep):
            rows_by_timestep[int(timestep)] = row
        else:
            errors.append("market result timestep must be a safe integer")

    previous_end: Optional[int] = None
    covered: set[int] = set()
    for position, interval in enumerate(interval_results):
        prefix = f"interval_results[{position}]"
        index = interval.get("interval_idx")
        start = interval.get("start_timestep")
        end = interval.get("end_timestep")
        if not _is_safe_int(index):
            errors.append(f"{prefix}.interval_idx must be a safe integer")
            continue
        if index in seen_indices:
            errors.append(f"{prefix}.interval_idx is duplicated")
        seen_indices.add(int(index))
        if not _is_safe_int(start) or not _is_safe_int(end):
            errors.append(f"{prefix} timestep bounds must be safe integers")
            continue
        if start > end:
            errors.append(f"{prefix} start_timestep exceeds end_timestep")
        if previous_end is not None and start != previous_end + 1:
            errors.append("interval results are not contiguous")
        previous_end = int(end)
        covered.update(range(int(start), int(end) + 1))

        interval_members = interval.get("building_settlements")
        if not isinstance(interval_members, Mapping):
            errors.append(f"{prefix}.building_settlements must be an object")
            interval_members = {}
        if expected is not None and {str(k) for k in interval_members} != expected:
            errors.append(f"{prefix} members do not match expected members")
        for member, amount in interval_members.items():
            errors.extend(
                _number_errors(amount, f"{prefix}.building_settlements.{member}")
            )
            stored = interval_member_totals.get(int(index), {}).get(str(member))
            if stored is None:
                errors.append(
                    f"{prefix} member {member} is missing from interval_settlements"
                )
            elif _is_number(amount) and not _approx(amount, stored):
                errors.append(
                    f"{prefix} member {member} disagrees with interval_settlements"
                )

        interval_volume = interval.get("total_volume_kwh")
        errors.extend(
            _number_errors(
                interval_volume, f"{prefix}.total_volume_kwh", nonnegative=True
            )
        )
        avg_price = interval.get("avg_clearing_price")
        errors.extend(
            _number_errors(avg_price, f"{prefix}.avg_clearing_price", nonnegative=True)
        )

        if rows:
            interval_rows = [
                row
                for timestep, row in rows_by_timestep.items()
                if int(start) <= timestep <= int(end)
            ]
            if len(interval_rows) != int(end) - int(start) + 1:
                errors.append(
                    f"{prefix} has no matching market result for every timestep"
                )
            if interval_rows:
                expected_volume = sum(
                    float(row.get("total_volume_kwh", 0.0))
                    for row in interval_rows
                    if _is_number(row.get("total_volume_kwh"))
                )
                if _is_number(interval_volume) and not _approx(
                    interval_volume, expected_volume, max(TOLERANCE, 1e-5)
                ):
                    errors.append(
                        f"{prefix}.total_volume_kwh does not match market rows"
                    )
                prices = [
                    float(row["clearing_price"])
                    for row in interval_rows
                    if _is_number(row.get("clearing_price"))
                    and float(row["clearing_price"]) > 0
                ]
                expected_avg = sum(prices) / len(prices) if prices else 0.0
                if _is_number(avg_price) and not _approx(avg_price, expected_avg):
                    errors.append(
                        f"{prefix}.avg_clearing_price does not match market clearings"
                    )
                for member in interval_members:
                    expected_amount = sum(
                        float(row.get("settlements", {}).get(member, 0.0))
                        for row in interval_rows
                        if isinstance(row.get("settlements"), Mapping)
                        and _is_number(row["settlements"].get(member, 0.0))
                    )
                    if _is_number(interval_members[member]) and not _approx(
                        interval_members[member], expected_amount, max(TOLERANCE, 1e-5)
                    ):
                        errors.append(
                            f"{prefix} member {member} does not match market settlements"
                        )

    if len(seen_indices) != len(interval_results):
        errors.append("interval results contain invalid indices")
    if interval_results and sorted(seen_indices) != list(range(len(interval_results))):
        errors.append("interval indices must be contiguous from zero")
    if rows and covered != set(rows_by_timestep):
        errors.append("interval results do not cover every market timestep")

    for member, raw in members.items():
        if not isinstance(raw, Mapping):
            continue
        interval_settlements = raw.get("interval_settlements")
        if isinstance(interval_settlements, Mapping):
            keys = set()
            for key in interval_settlements:
                try:
                    keys.add(int(key))
                except (TypeError, ValueError):
                    continue
            if keys != set(seen_indices):
                errors.append(
                    f"building_settlements.{member}.interval_settlements does not cover every interval"
                )

    return errors


# ---------------------------------------------------------------------------
# Result, manifest and release reconciliation.
# ---------------------------------------------------------------------------


def validate_result_artifact(
    result: Any,
    *,
    manifest: Any = None,
    settlement: Any = None,
    market_results: Any = None,
    expected_members: Optional[Iterable[str]] = None,
    expected_market_type: Optional[str] = None,
    expected_commit: Optional[str] = None,
    expected_python_version: Optional[str] = None,
    expected_pricing_regime: Optional[str] = None,
) -> List[str]:
    """Validate a runner-shaped result and its optional release companions."""

    errors: List[str] = []
    if not isinstance(result, Mapping):
        return ["result artifact must be a JSON object"]

    for field in RELEASE_IDENTITY_FIELDS:
        if field not in result:
            errors.append(f"result.{field} is required")
    errors.extend(_identity_errors(result.get("run_id"), "result.run_id"))
    errors.extend(_identity_errors(result.get("scenario_id"), "result.scenario_id"))
    if not _is_safe_int(result.get("random_seed")):
        errors.append("result.random_seed must be a safe integer")
    errors.extend(
        _identity_errors(
            result.get("scenario_config_sha256"),
            "result.scenario_config_sha256",
            digest=True,
        )
    )
    errors.extend(
        _identity_errors(result.get("git_commit"), "result.git_commit", commit=True)
    )
    if expected_commit is not None:
        errors.extend(_identity_errors(expected_commit, "expected_commit", commit=True))
        if result.get("git_commit") != expected_commit:
            errors.append("result.git_commit does not match the reviewed commit")

    pricing_regime = result.get("pricing_regime")
    if pricing_regime not in SUPPORTED_PRICING_REGIMES:
        errors.append("result.pricing_regime is not a runner regime")
    if expected_pricing_regime is not None:
        if expected_pricing_regime not in SUPPORTED_PRICING_REGIMES:
            errors.append("expected_pricing_regime is not a runner regime")
        elif pricing_regime != expected_pricing_regime:
            errors.append("result.pricing_regime does not match the release phase")
    expected_cost_basis = REGIME_COST_BASIS.get(pricing_regime)
    if result.get("cost_basis") != expected_cost_basis:
        errors.append("result.cost_basis does not match pricing_regime")

    if result.get("status") != "completed":
        errors.append("result.status must be 'completed'")
    if (
        not isinstance(result.get("controller_type"), str)
        or not result["controller_type"]
    ):
        errors.append("result.controller_type must be a non-empty string")
    if not isinstance(result.get("controller_config"), Mapping):
        errors.append("result.controller_config must be an object")

    energy_sharing = result.get("energy_sharing")
    if not isinstance(energy_sharing, Mapping):
        errors.append("result.energy_sharing must be an object for Scenario D")
        energy_sharing = {}

    if "pricing_regime" in energy_sharing:
        errors.append("pricing_regime must be at the result root, not energy_sharing")
    regime_market = REGIME_MARKET_TYPES.get(pricing_regime)
    sharing_market = energy_sharing.get("market_type")
    if (
        not isinstance(sharing_market, str)
        or sharing_market not in SUPPORTED_MARKET_TYPES
    ):
        errors.append("result.energy_sharing.market_type is invalid")
    elif regime_market is not None and sharing_market not in regime_market:
        errors.append("energy_sharing.market_type does not match pricing_regime")
    if expected_market_type is not None and sharing_market != expected_market_type:
        errors.append("energy_sharing.market_type does not match expected")

    sharing_timestep = energy_sharing.get("effective_timestep_minutes")
    if sharing_timestep is None:
        sharing_timestep = energy_sharing.get("timestep_minutes")
    if not _is_safe_int(sharing_timestep) or sharing_timestep <= 0:
        errors.append("result.energy_sharing.timestep_minutes must be positive")

    per_member = energy_sharing.get("per_member")
    if not isinstance(per_member, Mapping):
        errors.append("result.energy_sharing.per_member must be an object")
        per_member = {}
    expected_set = (
        {str(member) for member in expected_members}
        if expected_members is not None
        else {str(member) for member in per_member}
    )
    if expected_members is not None and {str(k) for k in per_member} != expected_set:
        errors.append("result per_member members do not match expected members")

    for member, metrics in per_member.items():
        prefix = f"energy_sharing.per_member.{member}"
        if not isinstance(metrics, Mapping):
            errors.append(f"{prefix} must be an object")
            continue
        for field in (
            "baseline_grid_bill",
            "actual_grid_bill",
            "actual_total_bill",
            "settlement_savings",
            "baseline_grid_import_kwh",
            "baseline_grid_export_kwh",
            "grid_import_kwh",
            "grid_export_kwh",
            "grid_import_cost",
            "grid_export_revenue",
            "demand_charge",
            "community_import_cost",
            "community_export_revenue",
            "net_settlement",
        ):
            if field not in metrics:
                errors.append(f"{prefix}.{field} is required")
            else:
                errors.extend(_number_errors(metrics[field], f"{prefix}.{field}"))

    for field in (
        "total_community_volume_kwh",
        "total_community_revenue",
        "baseline_grid_bill",
        "actual_grid_bill",
        "actual_total_bill",
        "total_savings_vs_baseline",
    ):
        if field not in energy_sharing:
            errors.append(f"energy_sharing.{field} is required")
        else:
            errors.extend(
                _number_errors(energy_sharing[field], f"energy_sharing.{field}")
            )

    member_sums = {
        "baseline_grid_bill": "baseline_grid_bill",
        "actual_grid_bill": "actual_grid_bill",
        "actual_total_bill": "actual_total_bill",
        "total_savings_vs_baseline": "settlement_savings",
    }
    for total_field, member_field in member_sums.items():
        member_values = [
            float(metrics[member_field])
            for metrics in per_member.values()
            if isinstance(metrics, Mapping) and _is_number(metrics.get(member_field))
        ]
        if len(member_values) != len(per_member):
            continue
        if not _approx(energy_sharing.get(total_field), sum(member_values)):
            errors.append(f"energy_sharing.{total_field} does not equal its member sum")

    if manifest is not None:
        errors.extend(
            _manifest_comparison_errors(
                result,
                manifest,
                expected_commit=expected_commit,
                expected_python_version=expected_python_version,
            )
        )

    rows = _market_rows(market_results)
    hours = float(sharing_timestep) / 60.0 if _is_safe_int(sharing_timestep) else 0.25
    for index, row in enumerate(rows):
        row_errors = validate_market_artifact(
            row,
            expected_members=expected_set,
            timestep_hours=hours,
            expected_market_type=sharing_market,
            expected_timestep=(
                row.get("timestep") if _is_safe_int(row.get("timestep")) else None
            ),
        )
        errors.extend(f"market_results[{index}]: {error}" for error in row_errors)

    if settlement is not None:
        errors.extend(
            validate_settlement_artifact(
                settlement,
                market_results=rows,
                expected_members=expected_set,
                timestep_minutes=(
                    sharing_timestep if _is_safe_int(sharing_timestep) else None
                ),
                expected_cost_basis=result.get("cost_basis"),
                expected_market_type=sharing_market,
            )
        )
        errors.extend(_result_settlement_identity_errors(result, settlement))

    return errors


def _manifest_comparison_errors(
    result: Mapping[str, Any],
    manifest: Any,
    *,
    expected_commit: Optional[str],
    expected_python_version: Optional[str],
) -> List[str]:
    errors: List[str] = []
    if not isinstance(manifest, Mapping):
        return ["manifest artifact must be a JSON object"]
    for field in RELEASE_IDENTITY_FIELDS:
        if field not in manifest:
            errors.append(f"manifest.{field} is required")
        elif field in result and manifest[field] != result[field]:
            errors.append(f"manifest.{field} does not match result")
    errors.extend(
        _identity_errors(
            manifest.get("scenario_config_sha256"),
            "manifest.scenario_config_sha256",
            digest=True,
        )
    )
    errors.extend(
        _identity_errors(manifest.get("git_commit"), "manifest.git_commit", commit=True)
    )
    if expected_commit is not None and manifest.get("git_commit") != expected_commit:
        errors.append("manifest.git_commit does not match the reviewed commit")
    if manifest.get("git_dirty") is not False:
        errors.append("manifest.git_dirty must be false for a release")
    errors.extend(_identity_errors(manifest.get("python"), "manifest.python"))
    if (
        expected_python_version is not None
        and manifest.get("python") != expected_python_version
    ):
        errors.append("manifest.python does not match the release runtime")
    if (
        not _is_safe_int(manifest.get("timestep_minutes"))
        or manifest.get("timestep_minutes", 0) <= 0
    ):
        errors.append("manifest.timestep_minutes must be a positive safe integer")

    energy_sharing = result.get("energy_sharing")
    if isinstance(energy_sharing, Mapping):
        timestep = energy_sharing.get("timestep_minutes")
        if _is_safe_int(manifest.get("timestep_minutes")) and _is_safe_int(timestep):
            if manifest["timestep_minutes"] != timestep:
                errors.append("manifest.timestep_minutes does not match result")
        effective = energy_sharing.get("effective_timestep_minutes")
        manifest_effective = manifest.get("effective_timestep_minutes")
        if effective is not None or manifest_effective is not None:
            if not _is_safe_int(effective) or effective <= 0:
                errors.append("result effective_timestep_minutes must be positive")
            if not _is_safe_int(manifest_effective) or manifest_effective <= 0:
                errors.append("manifest effective_timestep_minutes must be positive")
            if effective != manifest_effective:
                errors.append("manifest effective timestep does not match result")
    if manifest.get("run_id") != result.get("run_id"):
        errors.append("manifest.run_id does not match result")
    return errors


def _result_settlement_identity_errors(
    result: Mapping[str, Any], settlement: Any
) -> List[str]:
    errors: List[str] = []
    if not isinstance(settlement, Mapping):
        return ["settlement artifact must be an object"]
    for field in RELEASE_IDENTITY_FIELDS:
        if field in settlement and settlement.get(field) != result.get(field):
            errors.append(f"settlement {field} does not match result")
    energy_sharing = result.get("energy_sharing")
    if not isinstance(energy_sharing, Mapping):
        return errors
    if not _approx(
        settlement.get("total_community_volume_kwh"),
        energy_sharing.get("total_community_volume_kwh"),
    ):
        errors.append("settlement volume does not match result energy_sharing")
    if not _approx(
        settlement.get("total_community_revenue"),
        energy_sharing.get("total_community_revenue"),
    ):
        errors.append("settlement revenue does not match result energy_sharing")
    members = settlement.get("building_settlements")
    per_member = energy_sharing.get("per_member")
    if not isinstance(members, Mapping) or not isinstance(per_member, Mapping):
        errors.append("settlement/result member identities are malformed")
        return errors
    if {str(k) for k in members} != {str(k) for k in per_member}:
        errors.append("settlement and result member identities differ")
        return errors
    for member, settlement_row in members.items():
        metrics = per_member.get(member)
        if not isinstance(settlement_row, Mapping) or not isinstance(metrics, Mapping):
            errors.append(f"member {member} settlement/result row is malformed")
            continue
        mapping = {
            "baseline_grid_bill": (
                settlement_row.get("metadata", {}).get("baseline_grid_bill")
                if isinstance(settlement_row.get("metadata"), Mapping)
                else None
            ),
            "actual_grid_bill": (
                settlement_row.get("metadata", {}).get("actual_grid_bill")
                if isinstance(settlement_row.get("metadata"), Mapping)
                else None
            ),
            "actual_total_bill": (
                settlement_row.get("metadata", {}).get("actual_total_bill")
                if isinstance(settlement_row.get("metadata"), Mapping)
                else None
            ),
            "settlement_savings": (
                settlement_row.get("metadata", {}).get("savings_vs_baseline")
                if isinstance(settlement_row.get("metadata"), Mapping)
                else None
            ),
            "baseline_grid_import_kwh": settlement_row.get("baseline_grid_import_kwh"),
            "baseline_grid_export_kwh": settlement_row.get("baseline_grid_export_kwh"),
            "grid_import_kwh": settlement_row.get("total_grid_import_kwh"),
            "grid_export_kwh": settlement_row.get("total_grid_export_kwh"),
            "grid_import_cost": settlement_row.get("total_grid_import_cost"),
            "grid_export_revenue": settlement_row.get("total_grid_export_revenue"),
            "demand_charge": settlement_row.get("actual_demand_charge"),
            "community_import_cost": settlement_row.get("total_community_import_cost"),
            "community_export_revenue": settlement_row.get(
                "total_community_export_revenue"
            ),
            "net_settlement": settlement_row.get("net_settlement"),
        }
        for field, expected in mapping.items():
            if not _approx(metrics.get(field), expected):
                errors.append(
                    f"result energy_sharing member {member}.{field} does not match settlement"
                )

    baseline = sum(
        float(metrics.get("baseline_grid_bill", 0.0))
        for metrics in per_member.values()
        if isinstance(metrics, Mapping)
        and _is_number(metrics.get("baseline_grid_bill"))
    )
    actual_grid = sum(
        float(metrics.get("actual_grid_bill", 0.0))
        for metrics in per_member.values()
        if isinstance(metrics, Mapping) and _is_number(metrics.get("actual_grid_bill"))
    )
    actual_total = sum(
        float(metrics.get("actual_total_bill", 0.0))
        for metrics in per_member.values()
        if isinstance(metrics, Mapping) and _is_number(metrics.get("actual_total_bill"))
    )
    savings = sum(
        float(metrics.get("settlement_savings", 0.0))
        for metrics in per_member.values()
        if isinstance(metrics, Mapping)
        and _is_number(metrics.get("settlement_savings"))
    )
    for field, expected in (
        ("baseline_grid_bill", baseline),
        ("actual_grid_bill", actual_grid),
        ("actual_total_bill", actual_total),
        ("total_savings_vs_baseline", savings),
    ):
        if not _approx(energy_sharing.get(field), expected):
            errors.append(f"energy_sharing.{field} does not equal its member sum")
    return errors


def reconcile_release_artifacts(
    result: Any = None,
    manifest: Any = None,
    settlement: Any = None,
    market_results: Any = None,
    *,
    expected_members: Optional[Iterable[str]] = None,
    expected_market_type: Optional[str] = None,
    expected_commit: Optional[str] = None,
    expected_python_version: Optional[str] = None,
    expected_pricing_regime: Optional[str] = None,
) -> List[str]:
    """Fail-closed reconciliation after bytes were read once.

    A bundle mapping with ``result``, ``manifest``, ``settlement`` and
    ``market_results`` keys is accepted for convenience.  Malformed or missing
    companions are errors; this function never raises.
    """

    try:
        if (
            isinstance(result, Mapping)
            and any(
                key in result
                for key in ("result", "manifest", "settlement", "market_results")
            )
            and manifest is None
            and settlement is None
            and market_results is None
        ):
            bundle = result
            result = bundle.get("result")
            manifest = bundle.get("manifest")
            settlement = bundle.get("settlement")
            market_results = bundle.get("market_results")
        errors: List[str] = []
        if result is None:
            errors.append("result artifact is required")
        if manifest is None:
            errors.append("manifest artifact is required")
        if settlement is None:
            errors.append("settlement artifact is required")
        if market_results is None:
            errors.append("market_results artifact is required")
        if errors:
            return errors

        rows = _market_rows(market_results)
        if not rows:
            return ["market_results must contain at least one object row"]
        errors.extend(
            validate_result_artifact(
                result,
                manifest=manifest,
                settlement=settlement,
                market_results=rows,
                expected_members=expected_members,
                expected_market_type=expected_market_type,
                expected_commit=expected_commit,
                expected_python_version=expected_python_version,
                expected_pricing_regime=expected_pricing_regime,
            )
        )
        # Release identity must be complete in both documents even when the
        # optional manifest comparison above was bypassed by a bad result.
        for field in RELEASE_IDENTITY_FIELDS:
            if not isinstance(result, Mapping) or field not in result:
                errors.append(f"result.{field} is required for release")
            if not isinstance(manifest, Mapping) or field not in manifest:
                errors.append(f"manifest.{field} is required for release")
            if (
                isinstance(result, Mapping)
                and isinstance(manifest, Mapping)
                and field in result
                and field in manifest
                and result[field] != manifest[field]
            ):
                errors.append(
                    f"release identity {field} differs between result and manifest"
                )
        return errors
    except Exception as exc:  # Defensive fail-closed boundary for complex input.
        return [f"release reconciliation failed closed: {type(exc).__name__}: {exc}"]
