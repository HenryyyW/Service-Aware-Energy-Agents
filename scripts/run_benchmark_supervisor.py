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
import json
import os
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Optional

try:
    from scripts import release_gate as rg
except ImportError:  # direct script execution
    import release_gate as rg  # type: ignore

DEFAULT_EXPERIMENT_MODULE = "experiments.run_experiment"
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
    state: str = "pending"  # pending | running | completed | failed | skipped
    attempts: int = 0
    started_at: Optional[str] = None
    finished_at: Optional[str] = None
    duration_seconds: Optional[float] = None
    exit_code: Optional[int] = None
    log: Optional[str] = None
    error: Optional[str] = None
    heartbeat: Optional[str] = None
    metrics: dict = field(default_factory=dict)


def build_plan(
    scenarios: Iterable[str],
    controllers: Iterable[str],
    seeds: Iterable[int],
) -> list[RunSpec]:
    plan: list[RunSpec] = []
    for config in scenarios:
        scenario_id = Path(config).stem
        for controller in controllers:
            for seed in seeds:
                plan.append(RunSpec(scenario_id, config, controller, seed))
    return plan


def specs_from_cells(cells: list[dict]) -> list[RunSpec]:
    """Exact per-cell specs from a plan-document inventory (no cartesian product)."""
    return [
        RunSpec(cell["scenario_id"], cell["config"], cell["controller"], cell["seed"])
        for cell in cells
    ]


def result_paths(output_dir: Path, spec: RunSpec) -> tuple[Path, Path]:
    run_dir = output_dir / spec.scenario_id / spec.run_id
    return run_dir / "result.json", run_dir / "manifest.json"


def is_complete(output_dir: Path, spec: RunSpec, require_manifest: bool = True) -> bool:
    result_file, manifest_file = result_paths(output_dir, spec)
    if not result_file.is_file() or result_file.stat().st_size == 0:
        return False
    return manifest_file.is_file() if require_manifest else True


def build_command(
    spec: RunSpec,
    output_dir: Path,
    max_steps: Optional[int],
    python: str,
    module: str,
    rl_policy: Optional[str] = None,
    regime: Optional[str] = None,
    llm_backend: Optional[str] = None,
    llm_model: Optional[str] = None,
) -> list[str]:
    cmd = [
        python,
        "-m",
        module,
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
    if spec.controller == "rl" and rl_policy:
        cmd.extend(["--rl-policy", rl_policy])
    if regime:
        cmd.extend(["--regime", regime])
    if spec.controller in ("llm_agent", "llm_agent_verified"):
        # Hosted-API arms: the backend/model come from the operator's plan, the
        # key from the environment only.
        if llm_backend:
            cmd.extend(["--llm-backend", llm_backend])
        if llm_model:
            cmd.extend(["--llm-model", llm_model])
    return cmd


def rl_policy_path(
    policy_dir: Optional[str], prefix: str, scenario_id: str
) -> Optional[str]:
    """Resolve the per-scenario RL policy JSON, if one exists.

    Mirrors ``experiments.run_benchmark.rl_policy_path`` so a missing policy
    skips the run (with a recorded reason) instead of launching
    ``run_experiment --controller rl`` without ``--rl-policy``, which dies in
    ``QLearningController`` setup.
    """
    if not policy_dir:
        return None
    candidate = Path(policy_dir) / f"{prefix}{scenario_id}.json"
    return str(candidate) if candidate.is_file() else None


def write_json_atomic(path: Path, payload: object) -> None:
    """Atomic, symlink-safe write (exclusive temp + ``os.replace``)."""
    rg.atomic_write_json(Path(path), payload)


def snapshot(
    specs: list[RunSpec],
    states: dict[str, RunState],
    output_dir: Path,
    started_at: str,
    finished: bool = False,
) -> dict:
    counts: dict[str, int] = {}
    for state in states.values():
        counts[state.state] = counts.get(state.state, 0) + 1
    return {
        "updated_at": utc_now(),
        "started_at": started_at,
        "finished": finished,
        "output_dir": str(output_dir),
        "total": len(specs),
        "counts": counts,
        "runs": [asdict(states[spec.run_id]) for spec in specs],
    }


def read_metrics(output_dir: Path, spec: RunSpec) -> dict:
    result_file, _ = result_paths(output_dir, spec)
    try:
        result = json.loads(result_file.read_text())
    except (OSError, json.JSONDecodeError):
        return {}
    metrics: dict = {}
    for block, key in (
        ("energy", "total_cost"),
        ("energy", "grid_import_kwh"),
        ("service", "ev_completion_rate"),
        ("grid", "voltage_violations_count"),
    ):
        value = (result.get(block) or {}).get(key)
        if value is not None:
            metrics[f"{block}.{key}"] = value
    return metrics


LLM_ARMS = ("llm_agent", "llm_agent_verified")


def llm_preflight(
    llm_backend: Optional[str],
    llm_model: Optional[str],
    timeout_s: int = 60,
) -> Optional[str]:
    """Probe the hosted LLM backend with ONE 1-token call before scheduling.

    Returns None when the probe succeeds or the backend needs no credential
    (``fallback``/``ollama``), otherwise a short error string.

    Why: a quota- or auth-exhausted key (HTTP 402/403) makes every step of
    every run fail, and the controller silently falls back to the deterministic
    proposer. Observed 2026-11-07: kimi-k2.7-code's free quota ran out mid-queue
    and 60 cells recorded ``llm_backend_errors=24`` with
    ``first_attempt_validity=0.0`` and ~18 s wall clock -- a matrix that had to
    be quarantined. A one-token probe turns that into an immediate, explicit
    abort instead of 100 runs of wasted retries.
    """
    if not llm_backend or not llm_backend.startswith("api:"):
        return None
    model = llm_model or llm_backend.split(":", 1)[1].strip()
    probe = (
        "import sys;"
        "from src.agents.backend.api import ApiPromptCallable;"
        f"call = ApiPromptCallable({model!r}, timeout_s={timeout_s}, max_tokens=1);"
        "call('ping');"
        "print(call.model_digest or '')"
    )
    try:
        completed = subprocess.run(
            [sys.executable, "-c", probe],
            capture_output=True,
            text=True,
            timeout=timeout_s + 30,
        )
    except subprocess.TimeoutExpired:
        return f"pre-flight probe timed out after {timeout_s + 30}s (model={model})"
    except OSError as exc:  # pragma: no cover - launch failure
        return f"pre-flight probe could not start: {exc}"
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout or "").strip().splitlines()
        tail = detail[-1] if detail else "no output"
        return f"model={model} probe failed: {tail[:300]}"
    return None


# --------------------------------------------------------------------------- #
# protected release contract
# --------------------------------------------------------------------------- #
def invocation_id_for(plan: str, phase: str, subset: str) -> str:
    return f"{plan}:{phase}:{subset}"


def receipt_path_for(output_dir: Path, subset: str) -> Path:
    return Path(output_dir) / "receipts" / f"{subset}.json"


def _artifact_evidence(output_dir: Path, specs: list[RunSpec]) -> list[str]:
    """Run ids that already have a cell directory (any partial artifact)."""
    evidence: list[str] = []
    for spec in specs:
        run_dir = Path(output_dir) / spec.scenario_id / spec.run_id
        if run_dir.exists():
            evidence.append(spec.run_id)
    return evidence


def invocation_state_errors(
    args: argparse.Namespace,
    specs: list[RunSpec],
    approval: rg.ApprovalRecord,
    plan_doc: dict,
) -> tuple[list[str], bool]:
    """Receipt/artifact state machine for a protected launch (read-only).

    Returns ``(errors, idempotent_complete)``. A valid completed receipt with
    a complete artifact set makes the exact repeat idempotent (nothing is
    relaunched or rewritten). Anything else that smells partial — a corrupt
    receipt, a receipt that fails its own approval identity or byte
    bindings, or a complete artifact set without a receipt — fails closed.
    """
    errors: list[str] = []
    output_dir = Path(args.output_dir)
    receipt_path = receipt_path_for(output_dir, args.subset)
    invocation_id = invocation_id_for(args.plan, args.phase, args.subset)
    if not os.path.lexists(receipt_path):
        present = _artifact_evidence(output_dir, specs)
        if present:
            errors.append(
                f"artifact evidence without a matching completed receipt "
                f"({len(present)} cell(s), e.g. {present[0]}): incomplete, "
                f"partial or corrupt invocation; failing closed with zero "
                f"writes and no relaunch (receipts are never auto-sealed or "
                f"reused; recovery needs a newly reviewed plan ID)"
            )
        return errors, False
    try:
        receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        errors.append(f"existing receipt {receipt_path} unreadable/corrupt: {exc}")
        return errors, False
    identity = dict(
        invocation_id=invocation_id,
        run_plan_id=plan_doc.get("run_plan_id"),
        plan=args.plan,
        phase=args.phase,
        subset=args.subset,
        reviewed_commit=args.commit,
        output_dir_name=Path(args.output_dir).name,
        approval_path=approval.path,
        approval_sha256=approval.sha256,
        max_steps=args.max_steps,
        retries=args.retries,
    )
    identity_errors = rg.receipt_identity_errors(receipt, **identity)
    binding_errors = rg.receipt_binding_errors(receipt, REPO)
    if identity_errors or binding_errors:
        errors.extend(identity_errors)
        errors.extend(binding_errors)
        errors.append(
            "existing receipt fails its stored approval identity or byte "
            "bindings: failing closed without relaunch or mutation"
        )
        return errors, False
    missing = [spec.run_id for spec in specs if not is_complete(output_dir, spec)]
    if missing:
        errors.append(
            f"completed receipt but artifact sets missing/incomplete for "
            f"{len(missing)} cell(s), e.g. {missing[0]}"
        )
        return errors, False
    return errors, True


def validate_release_contract(
    args: argparse.Namespace,
) -> tuple[list[str], Optional[dict]]:
    """All protected gates, in order, before ANY write or subprocess."""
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
    if args.plan not in rg.PLANS:
        errors.append(f"--plan must be one of {list(rg.PLANS)}, got {args.plan!r}")
    if args.phase not in rg.PHASES:
        errors.append(f"--phase must be one of {list(rg.PHASES)}, got {args.phase!r}")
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
    if errors:
        return errors, None

    plan_path = Path(args.plan_file)
    if not plan_path.is_absolute():
        plan_path = REPO / plan_path
    try:
        plan_doc = rg.load_plan_file(plan_path)
    except rg.GateError as exc:
        errors.append(str(exc))
        return errors, None
    if plan_doc.get("reviewed_commit") != args.commit:
        errors.append(
            f"plan reviewed_commit {plan_doc.get('reviewed_commit')!r} != "
            f"--commit {args.commit!r}"
        )
    cells, inventory_errors = rg.derive_inventory(
        plan_doc, args.plan, args.phase, args.subset
    )
    errors.extend(inventory_errors)

    try:
        approval = rg.load_approval(Path(args.approval_file), REPO)
    except rg.GateError as exc:
        errors.append(str(exc))
        return errors, None
    doc = approval.doc
    if doc.get("run_plan_id") != plan_doc.get("run_plan_id"):
        errors.append(
            f"approval run_plan_id {doc.get('run_plan_id')!r} != plan "
            f"{plan_doc.get('run_plan_id')!r}"
        )
    for key in ("plan", "phase", "subset"):
        if doc.get(key) != getattr(args, key):
            errors.append(
                f"approval {key} {doc.get(key)!r} != invocation "
                f"{getattr(args, key)!r}"
            )
    if doc.get("reviewed_commit") != args.commit:
        errors.append("approval reviewed_commit != --commit")
    if doc.get("output_dir_name") != Path(args.output_dir).name:
        errors.append(
            f"approval output_dir_name {doc.get('output_dir_name')!r} != output "
            f"dir name {Path(args.output_dir).name!r}"
        )
    if args.max_steps is not None and args.max_steps != doc.get("max_steps"):
        errors.append(
            f"--max-steps {args.max_steps} != approval-bound " f"{doc.get('max_steps')}"
        )
    if args.python != doc.get("python"):
        errors.append(
            f"approval python binding {doc.get('python')!r} != interpreter "
            f"{args.python!r}"
        )
    # The invocation runs exactly the approval-bound parameters.
    args.max_steps = doc.get("max_steps")

    errors.extend(
        rg.canonical_output_name_errors(
            Path(args.output_dir), args.phase, args.plan, args.commit
        )
    )
    # Git gate before any write or child process; includes untracked files.
    errors.extend(rg.git_gate_errors(REPO, args.commit))
    errors.extend(rg.env_binding_errors(plan_doc, REPO))

    if cells and not errors:
        specs = specs_from_cells(cells)
        # Zero child launch on missing policy: an rl cell without its policy
        # file aborts the invocation before anything is launched.
        for spec in specs:
            if (
                spec.controller == "rl"
                and rl_policy_path(
                    args.rl_policy_dir, args.rl_policy_prefix, spec.scenario_id
                )
                is None
            ):
                errors.append(
                    f"rl cell {spec.run_id} has no policy at "
                    f"{args.rl_policy_dir}/{args.rl_policy_prefix}"
                    f"{spec.scenario_id}.json: protected mode launches nothing"
                )
        if not errors and not args.dry_run:
            state_errors, idempotent = invocation_state_errors(
                args, specs, approval, plan_doc
            )
            errors.extend(state_errors)
            if not errors and idempotent:
                return [], {
                    "idempotent_complete": True,
                    "specs": specs,
                    "approval": approval,
                    "plan_doc": plan_doc,
                }
    if errors:
        return errors, None
    return [], {
        "idempotent_complete": False,
        "specs": specs_from_cells(cells),
        "approval": approval,
        "plan_doc": plan_doc,
    }


def _receipt_payload(
    args: argparse.Namespace,
    ctx: dict,
    specs: list[RunSpec],
    final: dict,
    started_at: str,
) -> dict:
    approval: rg.ApprovalRecord = ctx["approval"]
    plan_doc: dict = ctx["plan_doc"]
    config_digests: dict[str, str] = {}
    policy_digests: dict[str, str] = {}
    for spec in specs:
        if spec.config not in config_digests:
            try:
                config_digests[spec.config] = rg.sha256_file(REPO / spec.config)
            except OSError as exc:
                print(
                    f"[supervisor] config digest unavailable for {spec.config}: {exc}"
                )
        if spec.controller == "rl":
            policy = rl_policy_path(
                args.rl_policy_dir, args.rl_policy_prefix, spec.scenario_id
            )
            if policy and policy not in policy_digests:
                try:
                    policy_digests[policy] = rg.sha256_file(Path(policy))
                except OSError as exc:
                    print(f"[supervisor] policy digest unavailable for {policy}: {exc}")
    return {
        "schema_version": rg.RECEIPT_SCHEMA_VERSION,
        "invocation_id": invocation_id_for(args.plan, args.phase, args.subset),
        "run_plan_id": plan_doc.get("run_plan_id"),
        "plan": args.plan,
        "phase": args.phase,
        "subset": args.subset,
        "reviewed_commit": args.commit,
        "output_dir_name": Path(args.output_dir).name,
        "approval_path": approval.path,
        "approval_sha256": approval.sha256,
        "state": "completed",
        "max_steps": args.max_steps,
        "retries": args.retries,
        "started_at": started_at,
        "completed_at": utc_now(),
        "counts": {
            "completed": final["counts"].get("completed", 0),
            "total": len(specs),
        },
        "cells": [spec.run_id for spec in specs],
        "config_sha256": config_digests,
        "policy_sha256": policy_digests,
        "uv_lock_sha256": plan_doc.get("uv_lock_sha256"),
        "dataset_sha256": plan_doc.get("dataset_sha256"),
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
            policy = rl_policy_path(rl_dir, rl_prefix, spec.scenario_id)
            if policy is None:
                states[spec.run_id].state = "skipped"
                states[spec.run_id].error = (
                    f"no RL policy at {rl_dir}/{rl_prefix}{spec.scenario_id}.json "
                    "(train with: python -m experiments.train_rl --config <yaml> --out <policy>)"
                )
                continue
            rl_policies[spec.run_id] = policy
        if not args.force and is_complete(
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

                if exit_code == 0 and is_complete(
                    output_dir, spec, require_manifest=not args.no_manifest_check
                ):
                    state.state = "completed"
                    state.metrics = read_metrics(output_dir, spec)
                    write_json_atomic(
                        status_file, snapshot(plan, states, output_dir, started_at)
                    )
                    return

                state.state = "failed"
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
            receipt_path = receipt_path_for(output_dir, args.subset)
            payload = _receipt_payload(args, ctx, plan, final, started_at)
            try:
                rg.write_receipt(receipt_path, payload)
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
        help="Phase 2 pricing regime, passed to run_experiment "
        "--regime (applies pricing overrides and records "
        "pricing_regime/cost_basis in result.json; p2p is "
        "SCHEDULE-LATER)",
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

    if any(controller in LLM_ARMS for controller in controllers) and str(
        getattr(args, "llm_backend", "") or ""
    ).startswith("api:"):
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
