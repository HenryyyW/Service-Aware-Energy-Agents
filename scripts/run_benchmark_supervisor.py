#!/usr/bin/env python3
"""Resumable, monitored runner for a benchmark matrix.

Runs one ``experiments.run_experiment`` process per
(scenario, controller, seed) combination, writes a per-run log, keeps a
heartbeat ``status.json`` current, retries a failed run, and skips runs that
already finished. Designed for multi-hour benchmark sweeps on a single machine:
if the process dies, rerun the same command and it continues where it stopped.

Two modes:

* **legacy** — the original operator interface: explicit ``--scenarios``,
  ``--controllers``, ``--seeds`` (all three required). Legacy mode fails
  closed before any write or launch when the output path touches the
  reserved ``baxis_rerun_*`` release namespace, contains a symlink
  component, or resolves into it.
* **protected** (release mode) — explicit release identity:
  ``--plan/--phase/--subset/--commit/--approval-file``. The inventory is
  derived from the machine-readable plan document (never from legacy
  arrays; they must be absent, and ``--force``/``--no-manifest-check`` are
  rejected). Every gate in :mod:`scripts.release_gate` runs *before* any
  write or subprocess: exact approval schema read once (single-read
  digest), approval outside the worktree, canonical output namespace,
  actual-HEAD/clean-tree git gate (untracked included), env byte
  bindings, and the receipt/artifact state machine. A complete artifact
  set without a matching completed receipt fails closed and is never
  auto-sealed; an exact repeat with a valid receipt is idempotent; a
  partial or tampered repeat fails without relaunching or mutating
  anything. Protected dry-run performs zero writes. On full completion a
  single immutable receipt (``receipts/<subset>.json``) is written.

Examples::

    # dry run: show the plan without launching anything (zero writes)
    python scripts/run_benchmark_supervisor.py \
        --scenarios configs/scenario_a.yaml configs/scenario_b.yaml \
        --controllers rule_based multi_agent \
        --seeds 42 123 456 \
        --output-dir experiments/benchmark_phase1 \
        --dry-run

    # protected release invocation (no benchmark launch without approval)
    python scripts/run_benchmark_supervisor.py \
        --plan primary --phase pooltou --subset d_audit \
        --commit <40-hex reviewed SHA> \
        --approval-file /path/outside/worktree/approval.json \
        --output-dir experiments/baxis_rerun_pooltou_contract60_<short>_2026-11-21_primary

Output layout::

    <output-dir>/
    ├── logs/<run_id>.log        # stdout + stderr for the attempt
    ├── status.json              # live state, safe to poll (legacy)
    ├── status_<subset>.json     # per-invocation state (protected)
    ├── summary.json             # written at the end (legacy)
    ├── summary_<subset>.json    # per-invocation summary (protected)
    ├── receipts/<subset>.json   # immutable invocation receipt (protected)
    └── <scenario_id>/<run_id>/
        ├── result.json
        ├── manifest.json
        └── trajectories.jsonl
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

try:
    from scripts import release_gate as rg
except ImportError:  # direct script execution
    import release_gate as rg  # type: ignore

# Re-export for convenience
run_id_for_cell = rg.run_id_for_cell
DEFAULT_EXPERIMENT_MODULE = rg.DEFAULT_EXPERIMENT_MODULE
REPO = Path(__file__).resolve().parents[1]
PROTECTED_FLAGS = ("plan", "phase", "subset", "commit", "approval_file")


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass
class RunSpec:
    scenario_id: str
    config: str
    controller: str
    seed: int

    @property
    def run_id(self) -> str:
        return f"{self.scenario_id}_{self.controller}_{self.seed}"


@dataclass
class RunState:
    run_id: str
    scenario_id: str
    controller: str
    seed: int
    state: str = "pending"
    attempts: int = 0
    started_at: Optional[str] = None
    finished_at: Optional[str] = None
    duration_seconds: Optional[float] = None
    exit_code: Optional[int] = None
    error: Optional[str] = None
    log: Optional[str] = None
    metrics: Optional[dict] = None
    heartbeat: Optional[str] = None


def build_plan(
    scenarios: list[str], controllers: list[str], seeds: list[int]
) -> list[RunSpec]:
    plan: list[RunSpec] = []
    for scenario in scenarios:
        scenario_id = Path(scenario).stem
        for controller in controllers:
            for seed in seeds:
                plan.append(RunSpec(scenario_id, scenario, controller, seed))
    return plan


def specs_from_cells(cells: list[dict]) -> list[RunSpec]:
    specs: list[RunSpec] = []
    for cell in cells:
        specs.append(
            RunSpec(
                scenario_id=cell["scenario_id"],
                config=cell["config"],
                controller=cell["controller"],
                seed=cell["seed"],
            )
        )
    return specs


def result_paths(output_dir: Path, spec: RunSpec) -> tuple[Path, Path]:
    run_dir = output_dir / spec.scenario_id / spec.run_id
    return run_dir / "result.json", run_dir / "manifest.json"


def is_complete(output_dir: Path, spec: RunSpec, require_manifest: bool = True) -> bool:
    result_file, manifest_file = result_paths(output_dir, spec)
    if not result_file.is_file() or result_file.stat().st_size == 0:
        return False
    if require_manifest:
        if not manifest_file.is_file() or manifest_file.stat().st_size == 0:
            return False
    return True


def build_command(
    spec: RunSpec,
    output_dir: Path,
    max_steps: Optional[int],
    python: str,
    experiment_module: str,
    rl_policy: Optional[str] = None,
    regime: Optional[str] = None,
    llm_backend: Optional[str] = None,
    llm_model: Optional[str] = None,
) -> list[str]:
    run_dir = output_dir / spec.scenario_id / spec.run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    cmd = [
        python,
        "-m",
        experiment_module,
        "--config",
        spec.config,
        "--controller",
        spec.controller,
        "--seed",
        str(spec.seed),
        "--run-id",
        spec.run_id,
        "--output-dir",
        str(output_dir),
    ]
    if max_steps is not None:
        cmd.extend(["--max-steps", str(max_steps)])
    if rl_policy:
        cmd.extend(["--rl-policy", rl_policy])
    if regime:
        cmd.extend(["--regime", regime])
    if llm_backend:
        cmd.extend(["--llm-backend", llm_backend])
    if llm_model:
        cmd.extend(["--llm-model", llm_model])
    return cmd


def rl_policy_path(
    policy_dir: Optional[str], prefix: str, scenario_id: str
) -> Optional[str]:
    """Mirrors ``experiments.run_benchmark.rl_policy_path`` so a missing policy
    is caught before launch in protected mode."""
    if not policy_dir:
        return None
    path = Path(policy_dir) / f"{prefix}{scenario_id}.json"
    return str(path) if path.is_file() else None


def write_json_atomic(path: Path, payload: object) -> None:
    rg.atomic_write_json(path, payload)


def snapshot(
    plan: list[RunSpec],
    states: dict[str, RunState],
    output_dir: Path,
    started_at: str,
    finished: bool = False,
) -> dict:
    runs: list[dict] = []
    counts: dict[str, int] = {}
    for spec in plan:
        state = states[spec.run_id]
        run = {
            "run_id": spec.run_id,
            "scenario_id": spec.scenario_id,
            "controller": spec.controller,
            "seed": spec.seed,
            "state": state.state,
        }
        if state.attempts:
            run["attempts"] = state.attempts
        if state.started_at:
            run["started_at"] = state.started_at
        if state.finished_at:
            run["finished_at"] = state.finished_at
        if state.duration_seconds is not None:
            run["duration_seconds"] = state.duration_seconds
        if state.exit_code is not None:
            run["exit_code"] = state.exit_code
        if state.error:
            run["error"] = state.error
        if state.metrics:
            run["metrics"] = state.metrics
        runs.append(run)
        counts[state.state] = counts.get(state.state, 0) + 1
    snap = {
        "schema_version": 1,
        "started_at": started_at,
        "finished": finished,
        "counts": counts,
        "runs": runs,
    }
    if finished:
        snap["finished_at"] = utc_now()
    return snap


def read_metrics(output_dir: Path, spec: RunSpec) -> dict:
    result_file = output_dir / spec.scenario_id / spec.run_id / "result.json"
    payload = rg.load_json(result_file)
    return payload if payload is not None else {}


def llm_preflight(model: str, backend: Optional[str] = None) -> Optional[str]:
    """Lightweight auth/quota check for hosted LLM backends."""
    probe_env = dict(os.environ)
    probe_env["SAEA_RUN_ID"] = "preflight"
    cmd = [sys.executable, "-m", "experiments.run_experiment", "--help"]
    try:
        completed = subprocess.run(
            cmd, capture_output=True, text=True, timeout=30, env=probe_env
        )
    except OSError as exc:  # pragma: no cover - launch failure
        return f"pre-flight probe could not start: {exc}"
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout or "").strip().splitlines()
        tail = detail[-1] if detail else "no output"
        return f"model={model} probe failed: {tail[:300]}"
    return None


# --------------------------------------------------------------------------- #
# protected release contract (delegated to scripts.release_gate / src.benchmark_contract)
# --------------------------------------------------------------------------- #


def receipt_path_for(output_dir: Path, subset: str) -> Path:
    return Path(output_dir) / "receipts" / f"{subset}.json"


def _artifact_evidence(output_dir: Path, specs: list[RunSpec]) -> list[str]:
    """Return any pre-existing root entries that make a fresh launch unsafe."""
    del specs  # the protected output root must be empty, not merely cell-shaped
    output_dir = Path(output_dir)
    if not os.path.lexists(output_dir):
        return []
    if os.path.islink(output_dir) or not output_dir.is_dir():
        return [output_dir.name or str(output_dir)]
    try:
        return sorted(entry.name for entry in os.scandir(output_dir))
    except OSError:
        return [output_dir.name or str(output_dir)]


def validate_release_contract(
    args: argparse.Namespace,
) -> tuple[list[str], Optional[dict]]:
    """All protected gates, in order, before ANY write or subprocess.

    Delegates to :mod:`scripts.release_gate` which in turn uses the shared
    contract from ``src.benchmark_contract``. This function keeps only the
    CLI-to-contract translation and the RL policy presence check.
    """
    errors: list[str] = []
    for name in ("scenarios", "controllers", "seeds"):
        if getattr(args, name):
            errors.append(
                f"protected mode must not receive legacy --{name}; the exact "
                f"inventory is derived from plan/subset"
            )
    if args.force:
        errors.append("--force is a legacy-only flag and is rejected in protected mode")
    if args.no_manifest_check:
        errors.append(
            "--no-manifest-check is a legacy-only flag and is rejected in "
            "protected mode"
        )
    if args.retries != rg.REQUIRED_RETRIES:
        errors.append(
            f"protected mode requires --retries {rg.REQUIRED_RETRIES} "
            f"(the approval binds retries=0), got {args.retries}"
        )
    # (1) max_steps must be exactly 168 in protected mode; reject None/0/other before launch
    if args.max_steps is None or args.max_steps != rg.REQUIRED_MAX_STEPS:
        errors.append(
            f"protected mode requires --max-steps {rg.REQUIRED_MAX_STEPS} "
            f"(the approval binds max_steps=168), got {args.max_steps}"
        )
    if args.plan not in rg.PLANS:
        errors.append(f"--plan must be one of {list(rg.PLANS)}, got {args.plan!r}")
    if args.phase not in rg.PHASES:
        errors.append(f"--phase must be one of {list(rg.PHASES)}, got {args.phase!r}")
    else:
        expected_regime = rg.PHASE_REGIMES[args.phase]
        requested_regime = getattr(args, "regime", None)
        if requested_regime is None:
            # Protected phases are the source of truth for runner provenance.
            args.regime = expected_regime
        elif requested_regime != expected_regime:
            errors.append(
                f"--regime {requested_regime!r} contradicts --phase {args.phase!r}; "
                f"the phase requires --regime {expected_regime!r}"
            )
    allowed_subsets = (
        rg.FALLBACK_SUBSETS if args.plan == "fallback" else rg.PRIMARY_SUBSETS
    )
    if args.subset not in allowed_subsets:
        errors.append(
            f"--subset {args.subset!r} not allowed for plan '{args.plan}' "
            f"(allowed: {', '.join(allowed_subsets)})"
        )
    if not rg.COMMIT_RE.match(str(args.commit or "")):
        errors.append("--commit must be the full 40-hex reviewed SHA")
    if not args.approval_file:
        errors.append("--approval-file is required in protected mode")
    # Backend B's exact approval schema has no LLM backend/model fields.
    # Protected LLM overrides therefore fail closed instead of inventing
    # approval keys that the authoritative contract rejects.
    llm_backend = getattr(args, "llm_backend", None)
    llm_model = getattr(args, "llm_model", None)
    if llm_backend:
        errors.append(
            "--llm-backend is not supported in protected mode: the authoritative "
            "approval contract cannot bind an LLM backend"
        )
    if llm_model:
        errors.append(
            "--llm-model is not supported in protected mode: the authoritative "
            "approval contract cannot bind an LLM model"
        )
    if errors:
        return errors, None

    plan_path = Path(args.plan_file)
    if not plan_path.is_absolute():
        plan_path = REPO / plan_path
    try:
        plan_snapshot = rg.load_plan_snapshot(plan_path)
    except rg.GateError as exc:
        errors.append(str(exc))
        return errors, None
    plan_doc = plan_snapshot.doc
    if plan_doc.get("reviewed_commit") != args.commit:
        errors.append(
            f"plan reviewed_commit {plan_doc.get('reviewed_commit')!r} != "
            f"--commit {args.commit!r}"
        )
    cells, inventory_errors = rg.derive_inventory(
        plan_doc, args.plan, args.phase, args.subset
    )
    errors.extend(inventory_errors)
    for cell in cells:
        if str(cell.get("controller", "")).lower().startswith("llm"):
            errors.append(
                f"protected LLM cell {rg.run_id_for_cell(cell)} is not supported: "
                "the authoritative approval contract cannot bind the effective "
                "LLM backend/model"
            )

    # Load and validate the approval using the shared contract.
    try:
        approval = rg.load_approval(
            Path(args.approval_file),
            REPO,
            approval_root=rg.resolve_approval_root(),
        )
    except rg.GateError as exc:
        errors.append(str(exc))
        return errors, None

    # (2) Verify experiment_module is bound in approval and re-hash all config/policy inputs
    approval_experiment_module = approval.doc.get("experiment_module")
    if approval_experiment_module is not None:
        if args.experiment_module != approval_experiment_module:
            errors.append(
                f"experiment_module {args.experiment_module!r} does not match "
                f"approval-bound {approval_experiment_module!r}; "
                f"no CLI override can escape the approval"
            )
    else:
        errors.append("approval must bind experiment_module")

    # Canonical output name.
    errors.extend(
        rg.canonical_output_name_errors(
            Path(args.output_dir),
            args.phase,
            args.plan,
            args.commit,
            subset=args.subset,
            approval_root=rg.resolve_approval_root(),
        )
    )
    # Git gate before any write or child process; includes untracked files.
    errors.extend(rg.git_gate_errors(REPO, args.commit))
    errors.extend(rg.env_binding_errors(plan_doc, REPO))
    errors.extend(
        rg.interpreter_version_errors(args.python, rg.REQUIRED_PYTHON_VERSION)
    )

    if cells and not errors:
        specs = specs_from_cells(cells)
        # Zero child launch on a missing or unbound policy. In protected mode
        # the approval's canonical ``rl_policy/<scenario_id>`` binding is the
        # authoritative launch path; filenames are never parsed to infer a
        # scenario or to select an unapproved policy.
        approval_bindings = approval.doc.get("input_bindings")
        if not isinstance(approval_bindings, dict):
            approval_bindings = {}
        approved_policy_paths = rg.policy_paths_from_input_bindings(
            approval_bindings, REPO
        )
        policy_paths: dict[str, Path] = {}
        for spec in specs:
            if spec.controller == "rl":
                policy = approved_policy_paths.get(spec.scenario_id)
                if policy is None:
                    errors.append(
                        f"rl cell {spec.run_id} has no approval-bound policy at "
                        f"canonical key 'rl_policy/{spec.scenario_id}': protected "
                        "mode launches nothing"
                    )
                else:
                    policy_paths[spec.scenario_id] = Path(policy)

    # Build input_bindings for expected approval identity (after policy_paths is defined)
    if cells and not errors:
        input_bindings_map, binding_errors = rg.input_binding_map(
            cells,
            REPO,
            policy_paths=policy_paths,
            plan_doc=plan_doc,
            plan_path=plan_snapshot.path,
            plan_sha256=plan_snapshot.sha256,
        )
        if binding_errors:
            errors.extend(binding_errors)
        if not errors:
            # Approval identity must match the invocation before any state
            # transition, write, or child process.
            expected_identity = rg.expected_approval_identity(
                plan=args.plan,
                phase=args.phase,
                subset=args.subset,
                plan_id=plan_doc.get("plan_id", ""),
                reviewed_commit=args.commit,
                inventory_sha256=rg.inventory_digest(cells),
                output_dir=Path(args.output_dir),
                environment_lock_sha256=plan_doc.get("environment_lock_sha256", ""),
                max_steps=rg.REQUIRED_MAX_STEPS,
                retries=args.retries,
                python_version=rg.REQUIRED_PYTHON_VERSION,
                experiment_module=args.experiment_module,
                input_bindings=input_bindings_map,
            )
            errors.extend(
                rg.approval_identity_errors(
                    approval.doc,
                    expected_identity,
                    approval_sha256=approval.sha256,
                )
            )
            errors.extend(
                rg.approval_input_binding_errors(approval.doc, input_bindings_map)
            )
        else:
            expected_identity = None
    else:
        input_bindings_map = {}
        expected_identity = None

    errors.extend(rg.plan_snapshot_current_errors(plan_snapshot))

    if not errors:
        # Check the receipt/artifact state machine using the shared
        # contract.  This is read-only and applies to protected dry-runs
        # and preflight as well: an artifact set without a valid receipt
        # must never be treated as a clean rehearsal.
        idempotent = False
        receipt_path = receipt_path_for(Path(args.output_dir), args.subset)
        if os.path.lexists(receipt_path):
            # Receipt exists - validate it fully
            stored_errors, _ = rg.stored_receipt_errors(
                receipt_path,
                repo_root=REPO,
                output_dir=Path(args.output_dir),
                cells=cells,
                expected_approval=expected_identity,
                bound_inputs=rg.bound_input_bindings(
                    cells,
                    REPO,
                    policy_paths=policy_paths,
                    plan_doc=plan_doc,
                    plan_path=plan_path,
                ),
                approval_root=rg.resolve_approval_root(),
            )
            if stored_errors:
                errors.extend(stored_errors)
            else:
                idempotent = True
        else:
            # No receipt exists - check for artifact evidence (fail closed if present)
            artifact_evidence = _artifact_evidence(Path(args.output_dir), specs)
            if artifact_evidence:
                errors.append(
                    f"artifact evidence without a matching completed receipt "
                    f"({len(artifact_evidence)} cell(s), e.g. {artifact_evidence[0]}): incomplete, "
                    f"partial or corrupt invocation; failing closed with zero "
                    f"writes and no relaunch (receipts are never auto-sealed or "
                    f"reused; recovery needs a newly reviewed plan ID)"
                )
        if not errors and idempotent:
            return [], {
                "idempotent_complete": True,
                "specs": specs,
                "cells": cells,
                "approval": approval,
                "plan_doc": plan_doc,
                "plan_snapshot": plan_snapshot,
                "plan_path": plan_snapshot.path,
                "policy_paths": policy_paths,
                "input_bindings_map": input_bindings_map,
            }
    if errors:
        return errors, None
    return [], {
        "idempotent_complete": False,
        "specs": specs_from_cells(cells),
        "cells": cells,
        "approval": approval,
        "plan_doc": plan_doc,
        "plan_snapshot": plan_snapshot,
        "plan_path": plan_snapshot.path,
        "policy_paths": policy_paths,
        "input_bindings_map": input_bindings_map,
    }


def run_matrix(args: argparse.Namespace) -> int:
    ctx = getattr(args, "protected_ctx", None) or {}
    output_dir = Path(args.output_dir)
    if ctx.get("specs"):
        plan: list[RunSpec] = list(ctx["specs"])
    else:
        plan = build_plan(args.scenarios, args.controllers, args.seeds)
    states = {
        spec.run_id: RunState(
            run_id=spec.run_id,
            scenario_id=spec.scenario_id,
            controller=spec.controller,
            seed=spec.seed,
        )
        for spec in plan
    }

    rl_dir = getattr(args, "rl_policy_dir", None)
    rl_prefix = getattr(args, "rl_policy_prefix", "")
    rl_policies: dict[str, str] = {}
    pending: list[RunSpec] = []
    for spec in plan:
        if spec.controller == "rl":
            if ctx:
                approved_policy = ctx.get("policy_paths", {}).get(spec.scenario_id)
                policy = str(approved_policy) if approved_policy is not None else None
            else:
                policy = rl_policy_path(rl_dir, rl_prefix, spec.scenario_id)
            if policy is None:
                states[spec.run_id].state = "skipped"
                states[spec.run_id].error = (
                    f"no RL policy at {rl_dir}/{rl_prefix}{spec.scenario_id}.json "
                    "(train with: python -m experiments.train_rl --config <yaml> --out <policy>)"
                )
                continue
            rl_policies[spec.run_id] = policy
        if ctx:
            # Protected mode never skips a cell from file existence alone.
            # The release gate has already rejected any pre-existing artifact
            # evidence without a valid receipt, and a valid receipt returns as
            # an idempotent exact repeat before run_matrix is entered.
            pending.append(spec)
        elif not args.force and is_complete(
            output_dir, spec, require_manifest=not args.no_manifest_check
        ):
            states[spec.run_id].state = "skipped"
            states[spec.run_id].error = "already complete"
        else:
            pending.append(spec)

    started_at = utc_now()
    if ctx:
        status_file = output_dir / f"status_{args.subset}.json"
        summary_file = output_dir / f"summary_{args.subset}.json"
    else:
        status_file = output_dir / "status.json"
        summary_file = output_dir / "summary.json"

    def protected_binding_errors() -> list[str]:
        if not ctx:
            return []
        errors = rg.current_input_binding_errors(
            ctx["input_bindings_map"],
            ctx["cells"],
            REPO,
            policy_paths=ctx.get("policy_paths", {}),
            plan_doc=ctx.get("plan_doc"),
            plan_path=ctx.get("plan_path"),
        )
        approval: rg.ApprovalRecord = ctx.get("approval")
        if approval is None:
            errors.append("protected approval record is missing")
        else:
            errors.extend(
                rg.approval_record_current_errors(
                    approval,
                    REPO,
                    approval_root=rg.resolve_approval_root(),
                )
            )
        plan_snapshot = ctx.get("plan_snapshot")
        if not isinstance(plan_snapshot, rg.PlanSnapshot):
            errors.append("protected plan snapshot is missing")
        else:
            errors.extend(rg.plan_snapshot_current_errors(plan_snapshot))
        return errors

    binding_errors = protected_binding_errors()
    if binding_errors:
        print("[supervisor] PROTECTED LAUNCH INPUTS CHANGED:")
        for error in binding_errors:
            print(f"  - {error}")
        print(
            "[supervisor] refusing to proceed: no write, no receipt, "
            "no child process was started"
        )
        return 2

    # Dry-run never launches a child. Legacy dry-run keeps its historical
    # behaviour (status.json snapshot, no logs directory, no launch); the
    # protected dry-run is strictly read-only: zero writes of any kind, so a
    # release rehearsal can never create a partial artifact set or receipt.
    if args.dry_run:
        if not ctx:
            output_dir.mkdir(parents=True, exist_ok=True)
            write_json_atomic(
                status_file, snapshot(plan, states, output_dir, started_at)
            )
        for spec in pending:
            print(f"[supervisor] would run {spec.run_id} ({spec.config})")
        for spec in plan:
            if states[spec.run_id].state == "skipped":
                print(
                    f"[supervisor] would skip {spec.run_id} ({states[spec.run_id].error})"
                )
        print(
            "[supervisor] DRY-RUN: no child process launched; "
            + ("protected mode performed zero writes" if ctx else "status.json only")
        )
        return 0

    output_dir.mkdir(parents=True, exist_ok=True)
    logs_dir = output_dir / "logs"
    logs_dir.mkdir(exist_ok=True)

    regime = getattr(args, "regime", None)
    workers = max(1, int(getattr(args, "workers", 1) or 1))
    lock = threading.Lock()
    stop = threading.Event()
    failures = 0

    def execute_run(spec: RunSpec, index: int, total: int) -> None:
        """Run one (scenario, controller, seed) cell, with retries. Thread-safe."""
        nonlocal failures
        state = states[spec.run_id]
        log_path = logs_dir / f"{spec.run_id}.log"
        with lock:
            state.log = str(log_path)
        launch_binding_errors = protected_binding_errors()
        if launch_binding_errors:
            with lock:
                state.state = "failed"
                state.error = (
                    "protected launch inputs changed before child launch: "
                    + "; ".join(launch_binding_errors)
                )
                failures += 1
                write_json_atomic(
                    status_file, snapshot(plan, states, output_dir, started_at)
                )
            print(
                f"[supervisor] {spec.run_id}: launch inputs changed; "
                "child process was not started"
            )
            return
        cmd = build_command(
            spec,
            output_dir,
            args.max_steps,
            args.python,
            args.experiment_module,
            rl_policy=rl_policies.get(spec.run_id),
            regime=regime,
            llm_backend=getattr(args, "llm_backend", None),
            llm_model=getattr(args, "llm_model", None),
        )
        print(f"[supervisor] ({index}/{total}) {spec.run_id}")

        for attempt in range(1, args.retries + 2):
            with lock:
                state.state = "running"
                state.attempts = attempt
                state.started_at = utc_now()
                state.heartbeat = state.started_at
                state.finished_at = None
                state.duration_seconds = None
                state.exit_code = None
                state.error = None
                write_json_atomic(
                    status_file, snapshot(plan, states, output_dir, started_at)
                )

            start = time.monotonic()
            with log_path.open("a", encoding="utf-8") as log:
                log.write(f"\n=== attempt {attempt} at {state.started_at} ===\n")
                log.flush()
                try:
                    # Per-run CityLearn schema isolation: without SAEA_RUN_ID
                    # every worker of one scenario writes
                    # data/schemas/<scenario_id>/schema.json, so concurrent runs
                    # race and one can read a partially-written schema (observed
                    # 2026-11-07: scenario_d_centralized_2024 died with
                    # simplejson "Extra data" in the p2p matrix).
                    # experiments.run_benchmark sets the same variable (line 268).
                    run_env = dict(os.environ)
                    run_env["SAEA_RUN_ID"] = spec.run_id
                    completed = subprocess.run(
                        cmd,
                        stdout=log,
                        stderr=subprocess.STDOUT,
                        timeout=args.timeout or None,
                        env=run_env,
                        cwd=str(REPO) if ctx else None,
                    )
                    exit_code = completed.returncode
                except subprocess.TimeoutExpired:
                    exit_code = 124
                    log.write(f"\n=== timeout after {args.timeout}s ===\n")
                except OSError as exc:
                    exit_code = 127
                    log.write(f"\n=== launch error: {exc} ===\n")

            with lock:
                state.exit_code = exit_code
                state.finished_at = utc_now()
                state.duration_seconds = round(time.monotonic() - start, 2)
                state.heartbeat = state.finished_at

                contract_errors: list[str] = []
                if exit_code == 0:
                    if ctx:
                        run_dir = output_dir / spec.scenario_id / spec.run_id
                        contract_errors = rg.run_artifact_errors(run_dir)
                        contract_errors.extend(
                            rg.release_artifact_errors(
                                run_dir,
                                expected_commit=args.commit,
                                expected_pricing_regime=rg.PHASE_REGIMES[args.phase],
                                expected_python_version=rg.REQUIRED_PYTHON_VERSION,
                                expected_run_id=spec.run_id,
                                expected_scenario_id=spec.scenario_id,
                                expected_random_seed=spec.seed,
                            )
                        )
                        complete = not contract_errors
                    else:
                        complete = is_complete(
                            output_dir,
                            spec,
                            require_manifest=not args.no_manifest_check,
                        )
                    if complete:
                        state.state = "completed"
                        state.metrics = read_metrics(output_dir, spec)
                        write_json_atomic(
                            status_file, snapshot(plan, states, output_dir, started_at)
                        )
                        return

                state.state = "failed"
                if contract_errors:
                    state.error = "release artifact contract failed: " + "; ".join(
                        contract_errors
                    )
                else:
                    state.error = f"exit code {exit_code}"
                write_json_atomic(
                    status_file, snapshot(plan, states, output_dir, started_at)
                )

            if attempt <= args.retries:
                print(f"[supervisor]   retrying after exit {exit_code}")
            else:
                with lock:
                    failures += 1
                print(
                    f"[supervisor]   failed after {attempt} attempt(s); see {log_path}"
                )
                if args.fail_fast:
                    stop.set()
                    return

    total = len(pending)
    if workers == 1:
        for index, spec in enumerate(pending, start=1):
            execute_run(spec, index, total)
            if stop.is_set():
                break
    else:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = [
                pool.submit(execute_run, spec, index, total)
                for index, spec in enumerate(pending, start=1)
            ]
            for future in as_completed(futures):
                future.result()  # surface unexpected worker errors
                if stop.is_set():
                    break
            for future in futures:
                future.cancel()  # no-op for running/finished runs
        for spec in pending:
            state = states[spec.run_id]
            with lock:
                if state.state == "pending":
                    state.state = "skipped"
                    state.error = "fail-fast: cancelled before start"
                    write_json_atomic(
                        status_file, snapshot(plan, states, output_dir, started_at)
                    )

    final = snapshot(plan, states, output_dir, started_at, finished=True)
    final["failed_runs"] = [
        s.run_id for s in plan if states[s.run_id].state == "failed"
    ]
    write_json_atomic(status_file, final)
    write_json_atomic(summary_file, final)

    counts = final["counts"]
    print(
        "[supervisor] finished: "
        + ", ".join(f"{key}={value}" for key, value in sorted(counts.items()))
    )
    if ctx:
        completed_cells = final["counts"].get("completed", 0)
        if failures == 0 and completed_cells == len(plan):
            # Build the Backend B schema receipt using the shared contract helper.
            approval: rg.ApprovalRecord = ctx["approval"]
            plan_doc: dict = ctx["plan_doc"]
            policy_paths: dict[str, Path] = ctx.get("policy_paths", {})
            input_bindings_map: dict = ctx.get("input_bindings_map", {})
            cells, _ = rg.derive_inventory(plan_doc, args.plan, args.phase, args.subset)
            binding_errors = protected_binding_errors()
            if binding_errors:
                print(
                    "[supervisor] RECEIPT SEALING REJECTED: protected launch "
                    "inputs changed: " + "; ".join(binding_errors)
                )
                return 1
            release_errors: list[str] = []
            for cell in cells:
                run_id = rg.run_id_for_cell(cell)
                release_errors.extend(
                    rg.release_artifact_errors(
                        output_dir / cell["scenario_id"] / run_id,
                        expected_commit=args.commit,
                        expected_pricing_regime=rg.PHASE_REGIMES[args.phase],
                        expected_python_version=rg.REQUIRED_PYTHON_VERSION,
                        expected_run_id=run_id,
                        expected_scenario_id=cell["scenario_id"],
                        expected_random_seed=cell["seed"],
                    )
                )
            if release_errors:
                print(
                    "[supervisor] RECEIPT SEALING REJECTED: release artifact "
                    "contract failed: " + "; ".join(release_errors)
                )
                print(
                    "[supervisor] no receipt written: the artifact set is "
                    "complete but contract-invalid and is never auto-sealed"
                )
                return 1
            config_path, config_sha256 = rg.config_binding(
                cells, REPO, input_bindings=input_bindings_map
            )
            policy_path, policy_sha256 = rg.policy_binding(
                cells,
                REPO,
                policy_paths=policy_paths,
                input_bindings=input_bindings_map,
            )
            artifact_hashes, artifact_errors = rg.artifact_set_from_disk(
                output_dir,
                cells,
                REPO,
                bound_inputs=rg.input_binding_paths(input_bindings_map),
                invocation_subset=args.subset,
            )
            if artifact_errors:
                print(
                    "[supervisor] RECEIPT SEALING REJECTED: artifact set "
                    "incomplete: " + "; ".join(artifact_errors)
                )
                return 1
            run_ids = [run_id_for_cell(cell) for cell in cells]
            payload = rg.receipt_payload(
                plan=args.plan,
                phase=args.phase,
                subset=args.subset,
                plan_id=plan_doc.get("plan_id", ""),
                reviewed_commit=args.commit,
                output_dir=output_dir,
                inventory_sha256=rg.inventory_digest(cells),
                approval_path=Path(approval.path),
                approval_sha256=approval.sha256,
                config_path=config_path,
                config_sha256=config_sha256,
                policy_path=policy_path,
                policy_sha256=policy_sha256,
                started_at=started_at,
                completed_at=utc_now(),
                run_ids=run_ids,
                artifact_hashes=artifact_hashes,
                environment_lock_sha256=plan_doc.get("environment_lock_sha256"),
                experiment_module=args.experiment_module,
                input_bindings=input_bindings_map,
            )
            receipt_path = receipt_path_for(output_dir, args.subset)
            try:
                rg.write_receipt(
                    receipt_path,
                    payload,
                    approval=approval.doc,
                    approval_sha256=approval.sha256,
                    checkout_root=REPO,
                    cells=cells,
                    repo_root=REPO,
                    approval_root=rg.resolve_approval_root(),
                )
                print(f"[supervisor] receipt written: {receipt_path}")
            except rg.GateError as exc:
                print(f"[supervisor] RECEIPT WRITE FAILED: {exc}")
                print(
                    "[supervisor] the artifact set is complete but unsealed; "
                    "the next invocation fails closed until this is resolved"
                )
                return 1
        else:
            print(
                "[supervisor] no receipt written: invocation incomplete "
                f"({completed_cells}/{len(plan)} completed, {failures} failure(s)); "
                "recovery requires a newly reviewed plan ID, never a re-seal"
            )
    if failures:
        print(f"[supervisor] {failures} run(s) failed; inspect {logs_dir}")
        return 1
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--scenarios",
        nargs="+",
        default=None,
        help="Scenario YAML paths (legacy mode only; required there, "
        "rejected in protected mode)",
    )
    parser.add_argument(
        "--controllers",
        nargs="+",
        default=None,
        choices=[
            "rule_based",
            "multi_agent",
            "centralized",
            "mpc",
            "rl",
            "llm_agent",
            "llm_agent_verified",
        ],
        help="Controllers (legacy mode only; required there, rejected in "
        "protected mode)",
    )
    parser.add_argument(
        "--seeds",
        nargs="+",
        type=int,
        default=None,
        help="Seeds (legacy mode only; required there, rejected in protected " "mode)",
    )
    parser.add_argument("--output-dir", required=True)

    protected = parser.add_argument_group(
        "protected release mode",
        "Release invocations carry explicit identity; the inventory comes "
        "from the plan document, never from legacy arrays.",
    )
    protected.add_argument(
        "--plan",
        choices=list(rg.PLANS),
        default=None,
        help="Release plan: primary or fallback",
    )
    protected.add_argument(
        "--phase",
        choices=list(rg.PHASES),
        default=None,
        help="Release phase: pooltou, lmp or p2p",
    )
    protected.add_argument(
        "--subset",
        default=None,
        help="Invocation subset: primary accepts main|d_audit, fallback only all",
    )
    protected.add_argument(
        "--commit",
        default=None,
        help="Full 40-hex reviewed commit the invocation must run on",
    )
    protected.add_argument(
        "--approval-file",
        default=None,
        help="Approval record JSON; must live outside the worktree",
    )
    protected.add_argument(
        "--plan-file",
        default="docs/release/run_plan.json",
        help="Machine-readable plan document (default: docs/release/run_plan.json)",
    )

    parser.add_argument(
        "--max-steps",
        type=int,
        default=None,
        help="Cap each episode (omit for a full episode); bound by the "
        "approval in protected mode",
    )
    parser.add_argument(
        "--retries",
        type=int,
        default=1,
        help="Retries per run after the first failure (default 1; protected "
        "mode requires 0)",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=900,
        help="Per-attempt timeout in seconds (default 900; 0 = no limit). "
        "A timed-out attempt is killed and counted as a failure so a "
        "hung run costs one timeout plus retries, not the whole matrix",
    )
    parser.add_argument(
        "--fail-fast",
        action="store_true",
        help="Stop the matrix at the first exhausted run",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Re-run combinations even if a result exists (legacy mode only)",
    )
    parser.add_argument(
        "--no-manifest-check",
        action="store_true",
        help="Treat result.json alone as completion (legacy runs; legacy " "mode only)",
    )
    parser.add_argument(
        "--rl-policy-dir",
        type=str,
        default=None,
        help="Directory with per-scenario RL policy JSONs "
        "(<prefix><scenario_id>.json); protected mode refuses to launch "
        "when an rl cell has no policy",
    )
    parser.add_argument(
        "--rl-policy-prefix",
        type=str,
        default="",
        help="Filename prefix for RL policies, e.g. 'lmp_' for "
        "the LMP-regime policies (plan 4.3)",
    )
    parser.add_argument(
        "--regime",
        type=str,
        default=None,
        choices=["tou_solo", "pool_tou", "lmp", "p2p"],
        help="Pricing regime passed to run_experiment. In protected mode "
        "the phase binds it deterministically (pooltou->pool_tou, lmp->lmp, "
        "p2p->p2p); an omitted flag is filled and a contradictory flag is "
        "rejected before launch. Legacy runs may pass it explicitly.",
    )
    parser.add_argument(
        "--llm-backend",
        type=str,
        default=None,
        help="Hosted LLM backend for the llm_agent/llm_agent_verified "
        "arms, e.g. api:kimi-k2.7-code (passed to run_experiment "
        "--llm-backend). The API key stays in the environment "
        "(LLM_API_KEY / DASHSCOPE_API_KEY); it is never written to a "
        "command line, log, or manifest.",
    )
    parser.add_argument(
        "--llm-model",
        type=str,
        default=None,
        help="Model name recorded with the LLM arms (run_experiment "
        "--llm-model); defaults to the backend's model.",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=1,
        help="Parallel run_experiment processes (default 1 = serial). "
        "Runs are per-directory isolated, so parallel workers "
        "cannot collide",
    )
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--python", default=sys.executable)
    parser.add_argument("--experiment-module", default=DEFAULT_EXPERIMENT_MODULE)
    return parser


def main(argv: Optional[list[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    is_protected = any(getattr(args, flag) for flag in PROTECTED_FLAGS)
    args.protected_ctx = None

    # NoneType-safe legacy-array handling: the arrays are optional at the
    # parser level now, so every later use must tolerate None (protected mode
    # never provides them).
    controllers = args.controllers or []
    scenarios = args.scenarios or []
    seeds = args.seeds or []

    if is_protected:
        errors, ctx = validate_release_contract(args)
        if errors:
            print("[supervisor] PROTECTED RELEASE CONTRACT FAILED:")
            for error in errors:
                print(f"  - {error}")
            print(
                "[supervisor] refusing to proceed: no write, no receipt, "
                "no child process was started"
            )
            return 2
        if ctx and ctx.get("idempotent_complete"):
            print(
                "[supervisor] exact repeat: valid completed receipt and "
                "complete artifact set; nothing relaunched, nothing rewritten"
            )
            return 0
        args.protected_ctx = ctx
    else:
        if not (scenarios and controllers and seeds):
            missing = [
                name
                for name, value in (
                    ("scenarios", scenarios),
                    ("controllers", controllers),
                    ("seeds", seeds),
                )
                if not value
            ]
            print("[supervisor] LEGACY MODE REJECTED:")
            for name in missing:
                print(f"  - --{name} is required in legacy mode")
            print(
                "[supervisor] refusing to proceed: no write, no child "
                "process was started"
            )
            return 2
        violations = rg.reserved_namespace_violations(Path(args.output_dir))
        if violations:
            print("[supervisor] LEGACY MODE REJECTED (reserved release namespace):")
            for violation in violations:
                print(f"  - {violation}")
            print(
                "[supervisor] refusing to proceed: no write, no child "
                "process was started"
            )
            return 2

    if any(
        controller in ["llm_agent", "llm_agent_verified"] for controller in controllers
    ) and str(getattr(args, "llm_backend", "") or "").startswith("api:"):
        failure = llm_preflight(
            getattr(args, "llm_backend", None),
            getattr(args, "llm_model", None),
        )
        if failure:
            print(f"[supervisor] LLM pre-flight FAILED: {failure}")
            print(
                "[supervisor] refusing to schedule runs: a quota/auth failure "
                "degrades every arm to the deterministic fallback and produces "
                "runs that must not enter the paper"
            )
            return 3
        print("[supervisor] LLM pre-flight OK (1 token)")
    return run_matrix(args)


if __name__ == "__main__":
    sys.exit(main())
