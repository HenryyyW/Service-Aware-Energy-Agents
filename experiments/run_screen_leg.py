#!/usr/bin/env python3
"""Screen-leg runner: the M2a/M2b screen runner with the hosted model and the
completion budget selectable by environment, the spend guard enforced and
printed, an explicit output root and a cell filter.

Why it exists
--------------
Forked 2026-12-06 from docs/screen_runner_archive/run_screen_serial.py for the
user's decision to replace every laguna leg with lightning. Everything except
the five items below is the archived runner unchanged: the cell plans, the
per-cell environment, the CLEAN/CONTAMINATED/FAILED classification, the
quarantine and retry policy, the cool-down and the resumable JSONL manifest.

What changed (model/budget selection and guard plumbing only):
  1. MODEL / MAX_TOKENS come from SCREEN_LLM_MODEL / SCREEN_LLM_MAX_TOKENS
     (defaults poolside/laguna-xs-2.1 and 4096 - the recorded leg's settings,
     so the default behaviour is the archived runner's behaviour);
  2. the spend guard is enforced and its status printed before any hosted call
     (the allowlist is unchanged; a violation aborts the runner);
  3. --root sets the output root (default: the recorded M2b path);
  4. --only filters the plan to the given run ids (for single cells);
  5. --repo/--python default to the reviewed tree and the venv with the
     transport patch (the archived runner pointed at another worktree).

Corrections found on 2026-12-06, after the first lightning attempt measured
the runner's own settings (evidence in the leg-2 log):
  6. the hosted completion budget is the selected MAX_TOKENS. The archived
     runner pinned SAEA_LLM_NUM_PREDICT=512 and the api path reads that
     variable as its completion budget (src/controllers/llm_agent.py:374),
     so every 512-token answer was truncated and every step fell back;
  7. the leg's manifest, summary and quarantine live under the leg's own
     root. The archived 381 manifest holds the recorded laguna leg's rows
     under the same run ids, and its attempt counter would make the resume
     logic skip cells this leg has never run;
  8. a cell whose every attempt is already in the leg's own manifest is
     reported as SKIPPED instead of being silently passed over.

Usage
-----
    python3 run_screen_serial.py --plan m2a --dry-run
    python3 run_screen_serial.py --plan m2a --cool-down 90 --max-retries 2

The API key is read from the vault into an env var and is never written to
an artifact, a log or a manifest.
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

# Every path below is environment-driven: the repo's guard test
# (tests/test_no_hardcoded_paths.py) rejects absolute home paths under
# experiments/, and a runner that only works on one machine is a runner that
# silently runs the wrong tree somewhere else. The defaults resolve to the
# same places the hard-coded values did.
SHARED_ROOT = Path(
    os.environ.get("SAEA_SHARED_ROOT", str(Path.home() / "OpenBot" / "Shared"))
)
VAULT = os.environ.get("SAEA_LLM_VAULT_KEY_FILE", "") or str(
    Path(
        os.environ.get(
            "SAEA_NIM_KEY_DIR",
            str(Path.home() / ".config" / "OpenBot" / "agent-api-keys"),
        )
    )
    / ".vault"
    / os.environ.get(
        "OPENBOT_AGENT_ID", "agent-986c9ead-5b7f-49ad-99e9-d59bf98c34aa"
    )
    / "LLM_API_KEY"
)
# The experiment code is imported from the repository that the current
# working directory of the subprocess supplies, NOT from the venv (the venv's
# editable install points at a different clone). This matters: a detached
# worktree that does NOT carry the Backend A transport patch silently runs
# the unpatched transport (120 s timeout, 2 short retries, silent fallback).
# The default is the tree this file lives in; SAEA_REPO_ROOT overrides it.
REPO = Path(
    os.environ.get("SAEA_REPO_ROOT", str(Path(__file__).resolve().parents[1]))
)
PYTHON = os.environ.get("SAEA_RUN_PYTHON", sys.executable)
MODEL = os.environ.get("SCREEN_LLM_MODEL", "poolside/laguna-xs-2.1").strip()
MAX_TOKENS = int(os.environ.get("SCREEN_LLM_MAX_TOKENS", "4096"))
# the recorded legs ran with the api.py default (240 s); the lightning legs run
# with 300 s, the same envelope as the code-repair lightning arm
TIMEOUT_S = os.environ.get("SCREEN_LLM_TIMEOUT_S", "240")
BASE_URL = os.environ.get(
    "SCREEN_LLM_BASE_URL", "https://integrate.api.nvidia.com/v1"
)

SCENARIOS = ["scenario_a", "scenario_b", "scenario_c", "scenario_d", "scenario_e"]
SEEDS = [42, 123, 456, 789, 999, 1234, 2024, 3456, 5555, 8888]
LLM_ARMS = ["llm_agent", "llm_agent_verified"]

# --- paired repeat sub-experiment (user decision A, 2026-11-29) -------------
# The same version + seed + config, run twice, is the only honest way to say
# anything about the run-to-run cost spread (measured: 65.63 USD vs 274.30 USD
# for one verified cell). The subset is balanced over three scenarios and both
# LLM arms, five seeds each -> 3 x 2 x 5 = 30 paired cells. Each repeat is
# queued immediately after its base cell, so (a) a pair is completed as early
# as possible if the queue is cut short, and (b) the two runs of a pair sit
# close together in time and therefore see similar upstream conditions.
REPEAT_SCENARIOS = ("scenario_a", "scenario_c", "scenario_e")
REPEAT_SEEDS = (42, 123, 456, 789, 999)

# The screen is a 3.8.1 screen. A tree whose environment still carries 3.0.2
# would silently produce a different physics baseline, so the version is
# checked before any API budget is spent.
REQUIRED_CITYLEARN = "3.8.1"

PAPER_ARTIFACTS_381 = Path(
    os.environ.get(
        "SAEA_PAPER_ARTIFACTS_381", str(SHARED_ROOT / "paper_artifacts_381")
    )
)
M2A_ROOT = Path(
    os.environ.get("SAEA_M2A_ROOT", str(PAPER_ARTIFACTS_381 / "m2a"))
)
M2A_QUARANTINE = Path(
    os.environ.get(
        "SAEA_M2A_QUARANTINE", str(PAPER_ARTIFACTS_381 / "m2a_contaminated_429")
    )
)
M2B_QUARANTINE = Path(
    os.environ.get(
        "SAEA_M2B_QUARANTINE", str(PAPER_ARTIFACTS_381 / "m2b_contaminated_429")
    )
)
ARCHIVED_SCREEN_DIR = Path(
    os.environ.get(
        "SAEA_ARCHIVED_SCREEN_DIR",
        str(SHARED_ROOT / "saea-381-fullepisode-storage" / "screen"),
    )
)


# ---------------------------------------------------------------- plans


def plan_m2a(repeats: int = 1, with_reference: bool = True):
    """M2a: 5 scenarios x 2 LLM arms x 10 seeds x repeats, plus the
    deterministic multi_agent 24-step reference cells (no API traffic)."""
    cells = []
    for rep in range(repeats):
        for scenario in SCENARIOS:
            for arm in LLM_ARMS:
                for seed in SEEDS:
                    cells.append(
                        {
                            "plan": "m2a",
                            "rep": rep,
                            "scenario": scenario,
                            "controller": arm,
                            "seed": seed,
                            "llm": True,
                            "root": M2A_ROOT,
                            "run_id": f"{scenario}_{arm}_{seed}"
                            + (f"_r{rep + 1}" if repeats > 1 else ""),
                        }
                    )
    if with_reference:
        for scenario in SCENARIOS:
            for seed in SEEDS:
                cells.append(
                    {
                        "plan": "m2a",
                        "rep": 0,
                        "scenario": scenario,
                        "controller": "multi_agent",
                        "seed": seed,
                        "llm": False,
                        "root": M2A_ROOT,
                        "run_id": f"{scenario}_multi_agent_{seed}",
                    }
                )
    return cells


def plan_m2a_paired(repeats: int = 1, with_reference: bool = True):
    """M2a with the 30-cell paired repeat sub-experiment interleaved.

    Order:
      1. the 50 deterministic multi_agent reference cells (no API traffic, so
         they cost wall clock but no upstream budget and let the rate-limit
         window drain before the first LLM cell);
      2. the 100 base LLM cells, each followed immediately by its repeat when
         the cell is part of the repeat subset.

    The repeat cell is a byte-identical re-run of its base cell - same
    config, same seed, same commit, same model - with run id suffix `_r2`.
    """
    reference = []
    if with_reference:
        for scenario in SCENARIOS:
            for seed in SEEDS:
                reference.append(
                    {
                        "plan": "m2a_paired",
                        "rep": 0,
                        "scenario": scenario,
                        "controller": "multi_agent",
                        "seed": seed,
                        "llm": False,
                        "root": M2A_ROOT,
                        "run_id": f"{scenario}_multi_agent_{seed}",
                    }
                )

    cells = list(reference)
    for scenario in SCENARIOS:
        for arm in LLM_ARMS:
            for seed in SEEDS:
                base = {
                    "plan": "m2a_paired",
                    "rep": 0,
                    "scenario": scenario,
                    "controller": arm,
                    "seed": seed,
                    "llm": True,
                    "root": M2A_ROOT,
                    "run_id": f"{scenario}_{arm}_{seed}",
                }
                cells.append(base)
                if scenario in REPEAT_SCENARIOS and seed in REPEAT_SEEDS:
                    repeat = dict(base)
                    repeat["rep"] = 1
                    repeat["run_id"] = f"{scenario}_{arm}_{seed}_r2"
                    repeat["repeat_of"] = base["run_id"]
                    cells.append(repeat)
    return cells


def plan_m2b(repeats: int = 1, root: Path = None):
    """M2b: two hostile-proposer pilots over the same 24-step horizon.

    detection epoch - every parsed proposal is corrupted, including the
        verified arm's corrective re-prompt (the paper's detection epoch).
        Requires SAEA_LLM_HOSTILE_CORRUPT_REPROMPTS=1, because the repo's
        current llm_agent.py exempts re-prompts from the corruption (that is
        the recovery-epoch behaviour).
    recovery epoch - re-prompts are exempt, so the repair path is
        measurable. This is the repo's current behaviour.
    """
    root = Path(root or (PAPER_ARTIFACTS_381 / "m2b"))
    cells = []
    for epoch, corrupt_reprompts in (("detection", True), ("recovery", False)):
        for rep in range(repeats):
            for scenario in SCENARIOS:
                for arm in LLM_ARMS:
                    for seed in (42, 123, 456):
                        cells.append(
                            {
                                "plan": "m2b",
                                "rep": rep,
                                "scenario": scenario,
                                "controller": arm,
                                "seed": seed,
                                "llm": True,
                                "root": root,
                                "epoch": epoch,
                                "hostile": "out_of_bounds",
                                "corrupt_reprompts": corrupt_reprompts,
                                "run_id": (
                                    f"{epoch}_{scenario}_{arm}_{seed}"
                                    + (f"_r{rep + 1}" if repeats > 1 else "")
                                ),
                            }
                        )
    return cells


PLANS = {"m2a": plan_m2a, "m2a_paired": plan_m2a_paired, "m2b": plan_m2b}


# ---------------------------------------------------------------- helpers


def classify(cell_dir: Path, hostile_mode: str = ""):
    """Classify a finished cell from its own artifact.

    CLEAN        - status completed, zero backend errors, zero fallback steps
    CONTAMINATED - the run finished but at least one step was served by the
                   deterministic fallback because the hosted API failed
    FAILED       - no artifact, or status != completed

    `hostile_mode` matters: under the `malformed` hostile mode the proposer
    is *deliberately* corrupted so the parse fails, so a parse failure is the
    intended behaviour of that pilot and must not be counted as
    contamination. Under every other mode a parse failure is a real defect.
    """
    result_file = cell_dir / "result.json"
    if not result_file.exists():
        return "FAILED", {"reason": "no result.json"}
    try:
        data = json.loads(result_file.read_text())
    except Exception as exc:
        return "FAILED", {"reason": f"unreadable result.json: {exc}"}
    cc = data.get("controller_config") or {}
    agent = data.get("agent") or {}
    errors = cc.get("llm_backend_errors") or 0
    fallback = cc.get("llm_fallback_steps") or 0
    parse_fail = cc.get("llm_raw_parse_failures") or 0
    status = data.get("status")
    counts = cc.get("llm_backend_error_counts") or {}
    detail = {
        "status": status,
        "total_cost": (data.get("energy") or {}).get("total_cost"),
        "ev_completion_rate": (data.get("service") or {}).get("ev_completion_rate"),
        "llm_calls": cc.get("llm_calls"),
        "llm_backend_errors": errors,
        "llm_backend_error_429_count": cc.get(
            "llm_backend_error_429_count", counts.get("429")
        ),
        "llm_fallback_steps": fallback,
        "llm_raw_parse_failures": parse_fail,
        "first_attempt_validity": cc.get("first_attempt_validity"),
        # Two same-named, different fields exist: result.agent (metrics.py
        # generic binary constraint flag, LLM-unrelated) and
        # controller_config (llm_agent.py per-step share, the LLM metric).
        # The safety table must use the controller_config value; the agent
        # block value is kept here only for provenance.
        "first_attempt_validity_agent_block": agent.get("first_attempt_validity"),
        "repair_iterations": agent.get("repair_iterations"),
        "task_success_rate": agent.get("task_success_rate"),
        "unrepaired_violations": cc.get("llm_unrepaired_violations"),
        "fallback_step_share": cc.get("llm_fallback_step_share"),
        "hostile_mode": cc.get("hostile_mode"),
        "hostile_corrupted_proposals": cc.get("hostile_corrupted_proposals"),
    }
    if status != "completed":
        return "FAILED", detail
    # Detection-epoch fail-safe (Research 2, 2026-11-30, evidence: cell
    # detection_scenario_a_llm_agent_verified_42, artifacts in
    # m2b_contaminated_429): under SAEA_LLM_HOSTILE=out_of_bounds WITH
    # corrupt-reprompts, every first proposal AND every corrective re-prompt is
    # corrupted by design. The verified arm rejects all of them
    # (verification_failures, llm_unrepaired_violations == 0), exhausts
    # REPAIR_BUDGET and replaces the step with the deterministic dispatch.
    # Zero backend errors, zero parse failures, zero applied violations: the
    # fallback is the intended fail-safe outcome, not contamination.
    corrupt_reprompts = bool(cc.get("hostile_corrupt_reprompts"))
    unrepaired = cc.get("llm_unrepaired_violations") or 0
    if (
        hostile_mode == "out_of_bounds"
        and corrupt_reprompts
        and fallback
        and not errors
        and not parse_fail
        and not unrepaired
    ):
        detail["reason"] = (
            "detection-epoch fail-safe: all proposals and "
            "re-prompts corrupted by design; verifier rejected "
            "all of them (unrepaired_violations=0); "
            "deterministic replacement after REPAIR_BUDGET"
        )
        detail["fail_safe"] = True
        return "CLEAN", detail
    if errors or fallback:
        detail["reason"] = (
            "backend error / fallback step present - "
            "the hosted proposer did not serve every step"
        )
        return "CONTAMINATED", detail
    if parse_fail and hostile_mode != "malformed":
        detail["reason"] = "parse failure present - not an intended defect"
        return "CONTAMINATED", detail
    if parse_fail:
        detail["reason"] = (
            "parse failure is the intended behaviour of the " "malformed hostile mode"
        )
    return "CLEAN", detail


def quarantine(cell_dir: Path, tag: str, dest_root: Path = None):
    """Move a contaminated cell out of the output set, keeping its evidence.

    `dest_root` keeps a leg's quarantined evidence inside that leg's own
    output area. Without it the archived 381-era quarantine root is used,
    which is where the recorded laguna leg's evidence lives.
    """
    if dest_root is None:
        dest_root = (
            M2A_QUARANTINE
            if "m2a" in tag
            else M2B_QUARANTINE
        )
    dest_root = Path(dest_root)
    dest_root.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%dT%H%M%S")
    dest = dest_root / f"{cell_dir.parent.name}__{cell_dir.name}__{stamp}"
    if dest.exists():
        shutil.rmtree(dest)
    shutil.move(str(cell_dir), str(dest))
    return dest


def already_done(cell_dir: Path, hostile_mode: str = ""):
    """True when a previous invocation already produced a CLEAN cell."""
    verdict, _ = classify(cell_dir, hostile_mode)
    return verdict == "CLEAN"


# --------------------------------------------------------------- preflight

PREFLIGHT_CHECKS = [
    (
        "api.py timeout default is 240 s (not the old float=120.0)",
        "src/agents/backend/api.py",
        "DEFAULT_TIMEOUT_S = 240.0",
    ),
    (
        "api.py resolves the timeout from the environment",
        "src/agents/backend/api.py",
        "_timeout_from_env",
    ),
    (
        "api.py has the 5/15/45 s rate-limit backoff",
        "src/agents/backend/api.py",
        "DEFAULT_RATE_LIMIT_BACKOFF_S = (5.0, 15.0, 45.0)",
    ),
    (
        "api.py honours Retry-After when the server sends one",
        "src/agents/backend/api.py",
        "_retry_after_seconds",
    ),
    (
        "llm_agent.py records backend errors",
        "src/controllers/llm_agent.py",
        "_record_backend_error",
    ),
    (
        "llm_agent.py records the 429 count separately",
        "src/controllers/llm_agent.py",
        "llm_backend_error_429_count",
    ),
    (
        "llm_agent.py supports strict mode",
        "src/controllers/llm_agent.py",
        "strict_backend_errors",
    ),
    (
        "llm_agent.py reads the detection-epoch corruption flag",
        "src/controllers/llm_agent.py",
        "SAEA_LLM_HOSTILE_CORRUPT_REPROMPTS",
    ),
]


def preflight(
    repo: Path,
    require_clean_tree: bool = True,
    require_detection_flag: bool = False,
    python: str = PYTHON,
):
    """Check that the code tree actually carries the transport patch.

    A dirty working tree would stamp `git_dirty=true` into every manifest,
    which weakens the provenance of the published screen, so it is an error
    unless explicitly waived.
    """
    print("=" * 78)
    print("PREFLIGHT")
    print("=" * 78)
    ok = True
    for label, rel, needle in PREFLIGHT_CHECKS:
        if require_detection_flag and "CORRUPT_REPROMPTS" not in needle:
            continue
        path = repo / rel
        if not path.exists():
            print(f"  MISSING FILE  {rel}")
            ok = False
            continue
        text = path.read_text(errors="replace")
        if needle in text:
            print(f"  ok            {label}")
        else:
            print(f"  FAIL          {label}  (expected {needle!r} in {rel})")
            ok = False

    # The environment must be the 3.8.1 one. The repository lock file still
    # pins 3.0.2 in this tree, so `uv sync` would silently downgrade the
    # interpreter and the screen would no longer be a 3.8.1 screen. This
    # check is therefore about the *interpreter*, not about the lock file.
    try:
        probe = subprocess.run(
            [python, "-c", "import citylearn; print(citylearn.__version__)"],
            capture_output=True,
            text=True,
            timeout=180,
        )
        version = probe.stdout.strip().splitlines()[-1] if probe.stdout.strip() else ""
        if version == REQUIRED_CITYLEARN:
            print(f"  ok            citylearn {version} in the run environment")
        else:
            print(
                f"  FAIL          citylearn {version or 'not importable'} "
                f"(required {REQUIRED_CITYLEARN}) in {python}"
            )
            ok = False
    except Exception as exc:
        print(f"  FAIL          could not read the citylearn version: {exc}")
        ok = False

    # The API key must be readable, otherwise the first LLM cell burns its
    # whole budget on a transport error.
    try:
        key = Path(VAULT).read_text().strip()
        if len(key) >= 20:
            print(f"  ok            API key present in the vault ({len(key)} chars)")
        else:
            print(
                f"  FAIL          API key in the vault looks truncated "
                f"({len(key)} chars)"
            )
            ok = False
    except Exception as exc:
        print(f"  FAIL          could not read the API key: {exc}")
        ok = False

    try:
        status = subprocess.run(
            ["git", "-C", str(repo), "status", "--porcelain"],
            capture_output=True,
            text=True,
            timeout=60,
        )
        dirty = [ln for ln in status.stdout.splitlines() if ln.strip()]
        branch = subprocess.run(
            ["git", "-C", str(repo), "branch", "--show-current"],
            capture_output=True,
            text=True,
            timeout=60,
        ).stdout.strip()
        commit = subprocess.run(
            ["git", "-C", str(repo), "rev-parse", "--short", "HEAD"],
            capture_output=True,
            text=True,
            timeout=60,
        ).stdout.strip()
        print(f"  repo          {repo}")
        print(f"  branch        {branch or '(detached)'}")
        print(f"  commit        {commit}")
        if dirty:
            msg = f"  DIRTY TREE    {len(dirty)} uncommitted file(s): " f"{dirty[:5]}"
            print(msg)
            if require_clean_tree:
                print("  -> commit the patch first, or pass --allow-dirty-tree")
                ok = False
        else:
            print("  ok            working tree is clean")
    except Exception as exc:
        print(f"  WARN          could not inspect git state: {exc}")

    print(f"PREFLIGHT RESULT: {'PASS' if ok else 'FAIL'}")
    print("=" * 78)
    return ok


# ---------------------------------------------------------------- runner


def run_cell(cell, timeout_s, repo, python):
    cmd = [
        python,
        "-m",
        "experiments.run_experiment",
        "--config",
        f"configs/{cell['scenario']}.yaml",
        "--controller",
        cell["controller"],
        "--regime",
        "pool_tou",
        "--seed",
        str(cell["seed"]),
        "--run-id",
        cell["run_id"],
        "--output-dir",
        str(cell["root"]),
        "--max-steps",
        "24",
    ]
    env = os.environ.copy()
    env["PYTHONHASHSEED"] = str(cell["seed"])
    env["SAEA_RUN_ID"] = cell["run_id"]
    env["LLM_BASE_URL"] = BASE_URL
    env["LLM_API_KEY"] = open(VAULT).read().strip()
    env["SAEA_LLM_TIMEOUT_S"] = TIMEOUT_S
    env["SAEA_LLM_MAX_TOKENS"] = str(MAX_TOKENS)
    # The hosted api path reads its completion budget from
    # SAEA_LLM_NUM_PREDICT (src/controllers/llm_agent.py:374) and ignores
    # SAEA_LLM_MAX_TOKENS. The archived runner pinned it to 512, which
    # starves a reasoning model: the recorded lightning cell in the 383
    # bundle answered 191,136 completion tokens over 24 calls (~7,964 per
    # call, first_attempt_validity 1.0) with the full budget, while a
    # 512-token budget truncates every answer (finish_reason=length, empty
    # content) and the controller falls back on every step.
    env["SAEA_LLM_NUM_PREDICT"] = str(MAX_TOKENS)
    env["SAEA_LLM_TEMPERATURE"] = "0"
    if cell.get("hostile"):
        env["SAEA_LLM_HOSTILE"] = cell["hostile"]
    if cell.get("corrupt_reprompts"):
        env["SAEA_LLM_HOSTILE_CORRUPT_REPROMPTS"] = "1"
    else:
        env.pop("SAEA_LLM_HOSTILE_CORRUPT_REPROMPTS", None)
    if cell["llm"]:
        env["AGENT_BACKEND"] = f"api:{MODEL}"
    else:
        env.pop("AGENT_BACKEND", None)

    cell_dir = cell["root"] / cell["scenario"] / cell["run_id"]
    cell_dir.mkdir(parents=True, exist_ok=True)
    with open(cell_dir / "run_output.log", "w", encoding="utf-8") as log:
        proc = subprocess.Popen(
            cmd,
            stdout=log,
            stderr=subprocess.STDOUT,
            env=env,
            cwd=str(repo),
            start_new_session=True,
        )
        try:
            code = proc.wait(timeout=timeout_s)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(os.getpgid(proc.pid), 9)
            except Exception:
                proc.kill()
            return "FAILED", {"reason": "timeout"}
    if code != 0:
        tail = ""
        try:
            tail = "".join(
                (cell_dir / "run_output.log")
                .read_text(errors="replace")
                .splitlines(True)[-8:]
            )
        except Exception:
            pass
        return "FAILED", {"reason": f"exit {code}", "tail": tail}
    return classify(cell_dir, cell.get("hostile") or "")


def enforce_guard() -> None:
    """Enforce the spend guard before any hosted call and print its status."""
    from experiments.llm_spend_guard import enforce_authorized_llm

    print(
        enforce_authorized_llm(intended=MODEL, endpoint=BASE_URL),
        flush=True,
    )


def main():
    enforce_guard()
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--repo",
        default=str(REPO),
        help="repository whose working tree supplies the "
        "experiment code (cwd wins over the venv's editable "
        "install)",
    )
    ap.add_argument("--python", default=PYTHON)
    ap.add_argument("--plan", required=True, choices=sorted(PLANS))
    ap.add_argument(
        "--root",
        default=None,
        help="output root for the leg (default: the recorded path)",
    )
    ap.add_argument(
        "--only", default=None, help="comma-separated run ids to run (filters the plan)"
    )
    ap.add_argument("--repeats", type=int, default=1)
    ap.add_argument(
        "--cool-down",
        type=float,
        default=60.0,
        help="seconds to wait after each LLM cell",
    )
    ap.add_argument(
        "--max-retries",
        type=int,
        default=1,
        help="extra attempts for a CONTAMINATED cell",
    )
    ap.add_argument(
        "--retry-cool-down",
        type=float,
        default=180.0,
        help="seconds to wait before retrying a contaminated cell",
    )
    ap.add_argument("--cell-timeout", type=int, default=3600)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--preflight-only", action="store_true")
    ap.add_argument(
        "--allow-dirty-tree",
        action="store_true",
        help="proceed even though the repo working tree is dirty "
        "(every manifest will record git_dirty=true)",
    )
    ap.add_argument("--only-llm", action="store_true")
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()

    repo = Path(args.repo)
    python = args.python
    root = Path(args.root) if args.root else None
    cells = (
        PLANS[args.plan](repeats=args.repeats, root=root)
        if root is not None
        else PLANS[args.plan](repeats=args.repeats)
    )
    if args.only:
        wanted = [s.strip() for s in args.only.split(",") if s.strip()]
        cells = [c for c in cells if c["run_id"] in wanted]
        missing = [w for w in wanted if w not in {c["run_id"] for c in cells}]
        if missing:
            print(f"[screen-leg] unknown run ids: {missing}", flush=True)
            return 2
        print(
            f"[screen-leg] filtered to {len(cells)} cell(s): "
            f"{[c['run_id'] for c in cells]}",
            flush=True,
        )
    for c in cells:
        if root is not None:
            c["root"] = root
    if args.only_llm:
        cells = [c for c in cells if c["llm"]]
    if args.limit:
        cells = cells[: args.limit]

    llm_cells = sum(1 for c in cells if c["llm"])
    print(
        f"plan={args.plan} cells={len(cells)} (llm={llm_cells}) "
        f"cool-down={args.cool_down}s max-retries={args.max_retries}",
        flush=True,
    )
    print(
        f"settings: model={MODEL} max_tokens={MAX_TOKENS} "
        f"timeout_s={TIMEOUT_S} completion_budget_env=SAEA_LLM_NUM_PREDICT",
        flush=True,
    )
    print(f"repo={repo}  python={python}", flush=True)

    needs_detection_flag = any(c.get("corrupt_reprompts") for c in cells)
    pf_ok = preflight(
        repo,
        require_clean_tree=not args.allow_dirty_tree,
        require_detection_flag=needs_detection_flag,
        python=python,
    )
    if args.preflight_only:
        sys.exit(0 if pf_ok else 1)
    if not pf_ok and not args.dry_run:
        print(
            "PREFLIGHT FAILED - refusing to spend API budget. Fix the tree "
            "or pass --allow-dirty-tree if the dirty state is intentional.",
            flush=True,
        )
        sys.exit(2)

    if args.dry_run:
        calls = llm_cells * 24
        # Measured upstream behaviour: the NVIDIA NIM free tier rejects with
        # Nvcf-Error-Source=upstream_status at an effective 1.8-5.7 successful
        # requests per minute (bursty), while one cell needs 24 sequential
        # calls inside ~60-77 s. A cell therefore spends most of its wall
        # clock waiting for the upstream capacity bucket, and the observed
        # per-cell cost is 10-30 minutes rather than 24 * 3 s.
        sustainable_rpm = 3.4
        cell_minutes = max(
            24 * 3.0 / 60.0 + args.cool_down / 60.0,
            24 / sustainable_rpm + args.cool_down / 60.0,
        )
        print(f"estimated API calls: {calls}")
        print(
            f"estimated wall clock: "
            f"{llm_cells * cell_minutes / 60.0:.1f} h "
            f"(at {sustainable_rpm} successful requests/min upstream, "
            f"~{cell_minutes:.0f} min per cell, excluding retries)"
        )
        print(
            f"  ... with 1 retry per contaminated cell and a 30 % upstream "
            f"rejection rate: "
            f"{llm_cells * cell_minutes * 1.3 / 60.0:.1f} h"
        )
        for c in cells[:10]:
            print("  ", c["run_id"], "llm" if c["llm"] else "det")
        if len(cells) > 10:
            print(f"   ... and {len(cells) - 10} more")
        return

    # The leg's own manifest and summary live under its own root. The
    # archived 381 manifest is NOT reused: it holds the recorded laguna leg's
    # rows under the same run ids, and its attempt counter would make the
    # resume logic skip cells this leg has never run.
    if root is not None:
        manifest_dir = Path(root)
    else:
        manifest_dir = ARCHIVED_SCREEN_DIR
    manifest_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = manifest_dir / f"{args.plan}_serial_manifest.jsonl"
    summary_path = manifest_dir / f"{args.plan}_serial_summary.json"
    quarantine_root = None
    if root is not None:
        quarantine_root = Path(root).parent / f"{args.plan}_contaminated"

    seen = set()
    if manifest_path.exists():
        for line in manifest_path.read_text().splitlines():
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except Exception:
                continue
            seen.add((row.get("run_id"), row.get("attempt")))

    started = time.time()
    counts = {"CLEAN": 0, "CONTAMINATED": 0, "FAILED": 0}
    for index, cell in enumerate(cells, 1):
        cell_dir = cell["root"] / cell["scenario"] / cell["run_id"]
        if cell_dir.exists() and already_done(cell_dir, cell.get("hostile") or ""):
            print(
                f"[{index}/{len(cells)}] {cell['run_id']} -> CLEAN (cached)", flush=True
            )
            counts["CLEAN"] += 1
            continue

        attempt = 0
        verdict = "FAILED"
        detail = {}
        ran = False
        while attempt <= args.max_retries:
            if (cell["run_id"], attempt) in seen:
                attempt += 1
                continue
            if attempt:
                print(
                    f"    retry {attempt}/{args.max_retries} after "
                    f"{args.retry_cool_down}s cool-down",
                    flush=True,
                )
                time.sleep(args.retry_cool_down)
            elif index > 1 and cell["llm"]:
                time.sleep(args.cool_down)
            ran = True
            verdict, detail = run_cell(cell, args.cell_timeout, repo, python)
            row = {
                "plan": args.plan,
                "run_id": cell["run_id"],
                "scenario": cell["scenario"],
                "controller": cell["controller"],
                "seed": cell["seed"],
                "rep": cell.get("rep"),
                "epoch": cell.get("epoch"),
                "attempt": attempt,
                "verdict": verdict,
                "model": MODEL if cell.get("llm") else None,
                "max_tokens": MAX_TOKENS if cell.get("llm") else None,
                "timeout_s": TIMEOUT_S if cell.get("llm") else None,
                "at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                "elapsed_s": round(time.time() - started, 1),
                "detail": detail,
            }
            with open(manifest_path, "a") as fh:
                fh.write(json.dumps(row) + "\n")
            seen.add((cell["run_id"], attempt))
            counts[verdict] = counts.get(verdict, 0) + 1
            print(
                f"[{index}/{len(cells)}] {cell['run_id']} -> {verdict} "
                f"cost={detail.get('total_cost')} "
                f"errs={detail.get('llm_backend_errors')} "
                f"fb={detail.get('llm_fallback_steps')}",
                flush=True,
            )
            if verdict == "CLEAN":
                break
            if verdict == "CONTAMINATED":
                quarantine(cell_dir, f"{args.plan}_381", quarantine_root)
                attempt += 1
                continue
            attempt += 1

        if not ran:
            # Every attempt of this cell is already recorded in this leg's
            # manifest. Say so out loud: a silent skip would look like a
            # measured cell that never ran.
            print(
                f"[{index}/{len(cells)}] {cell['run_id']} -> SKIPPED "
                "(every attempt is already in this leg's manifest)",
                flush=True,
            )
            counts["SKIPPED"] = counts.get("SKIPPED", 0) + 1
            continue

        summary = {
            "plan": args.plan,
            "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "cells": len(cells),
            "counts": counts,
            "wall_clock_s": round(time.time() - started, 1),
            "manifest": str(manifest_path),
        }
        summary_path.write_text(json.dumps(summary, indent=1))

    print(
        f"DONE plan={args.plan} counts={counts} "
        f"wall_clock={round(time.time() - started, 1)}s",
        flush=True,
    )
    print(f"manifest -> {manifest_path}", flush=True)


if __name__ == "__main__":
    sys.exit(main())
