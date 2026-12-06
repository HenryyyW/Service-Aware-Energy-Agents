#!/usr/bin/env python3
"""Two-cell lightning coder-preflight; DO NOT RUN before the laguna arm finishes.

This is deliberately capped at task_4 + task_8, one repair iteration each. With
the coder's one probe per cell the ceiling is four calls. It measures the repair
prompt, not the dispatch prompt: HTTP status, finish reason, content/reasoning
sizes, reasoning fallback, parser route, latency, and completion tokens.

Launch after the Project Partner's GO:

    python -m experiments.preflight_code_repair_lightning

Credentials come from SAEA_NIM_KEY_FILE, or SAEA_NIM_KEY_DIR /
OPENBOT_AGENT_ID using run_code_repair's existing key-store convention. No key
or response body is printed. JSON and cell artifacts default to /tmp/opencode.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import time
from pathlib import Path
from typing import Optional

from src.agents.backend.api import ApiPromptCallable

LIGHTNING_MODEL = "nvidia/nemotron-3.5-lightning-30b-a3b"
LIGHTNING_MAX_TOKENS = 32768
PREFLIGHT_TASKS = ("task_4_import_limit", "task_8_flex_deadline")
DEFAULT_OUTPUT = Path("/tmp/opencode/code_repair_lightning_preflight.json")
DEFAULT_CELLS = Path("/tmp/opencode/code_repair_lightning_preflight_cells")


class RecordingNimBackend(ApiPromptCallable):
    """ApiPromptCallable plus per-call response-shape telemetry, same parser."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.preflight_calls = []
        self._reset_response_metadata()

    def _reset_response_metadata(self) -> None:
        self._finish_reason: Optional[str] = None
        self._content_len = 0
        self._reasoning_len = 0
        self._reasoning_fallback = False
        self._call_completion_tokens = 0

    def _extract_and_record(self, body: dict) -> str:
        choices = body.get("choices") or []
        choice = choices[0] if choices else {}
        message = choice.get("message") or {}
        content = message.get("content")
        reasoning = message.get("reasoning_content")
        self._finish_reason = choice.get("finish_reason")
        self._content_len = len(content) if isinstance(content, str) else 0
        self._reasoning_len = len(reasoning) if isinstance(reasoning, str) else 0
        self._reasoning_fallback = (
            content is None or (isinstance(content, str) and not content.strip())
        ) and reasoning is not None
        usage = body.get("usage") or {}
        self._call_completion_tokens = int(usage.get("completion_tokens") or 0)
        return super()._extract_and_record(body)

    def _record_call(self, prompt: str, started: float, error: Optional[str]) -> None:
        self.preflight_calls.append(
            {
                "http_status": self.last_http_status,
                "finish_reason": self._finish_reason,
                "content_len": self._content_len,
                "reasoning_len": self._reasoning_len,
                "reasoning_content_fallback": self._reasoning_fallback,
                "latency_ms": round((time.perf_counter() - started) * 1000.0, 1),
                "completion_tokens": self._call_completion_tokens,
                "prompt_hash": hashlib.sha256(prompt.encode("utf-8")).hexdigest(),
                "error": error,
            }
        )

    def __call__(self, prompt: str) -> str:
        if len(self.preflight_calls) >= 2:
            raise RuntimeError("preflight per-cell call ceiling (2) exceeded")
        self._reset_response_metadata()
        started = time.perf_counter()
        try:
            result = super().__call__(prompt)
        except Exception as exc:
            self._record_call(prompt, started, f"{type(exc).__name__}: {exc}")
            raise
        self._record_call(prompt, started, None)
        return result


def classify_coder_notes(notes: Optional[str], change_count: int) -> str:
    """Label the parser route without inferring success from a non-empty reply."""
    if not change_count:
        return "unparsed/no change"
    text = notes or ""
    if "unified diff" in text:
        return "unified diff"
    if "function replacement" in text:
        return "function replacement"
    return "changed/unknown parser route"


def _markdown_table(rows: list) -> str:
    header = (
        "| task | call | http | finish | content | reasoning | fallback | parser | "
        "latency ms | completion tokens | error |\n"
        "|---|---:|---:|---|---:|---:|---|---|---:|---:|---|"
    )
    lines = [header]
    for row in rows:
        lines.append(
            "| {task_id} | {call} | {http_status} | {finish_reason} | {content_len} "
            "| {reasoning_len} | {reasoning_content_fallback} | {parser} "
            "| {latency_ms} | {completion_tokens} | {error} |".format(**row)
        )
    return "\n".join(lines)


def run_preflight(output: Path = DEFAULT_OUTPUT, cells: Path = DEFAULT_CELLS) -> dict:
    """Run the capped live preflight. Importing this module never calls NIM."""
    # Set these before importing the runner, whose settings are resolved once.
    os.environ["CODE_REPAIR_ARM"] = "llm"
    os.environ["CODE_REPAIR_MODEL"] = LIGHTNING_MODEL
    os.environ["CODE_REPAIR_MAX_TOKENS"] = str(LIGHTNING_MAX_TOKENS)

    from experiments import run_code_repair as runner
    from experiments.llm_spend_guard import enforce_authorized_llm
    from experiments.code_repair_tasks import load_tasks

    if runner.NIM_MODEL != LIGHTNING_MODEL:
        raise RuntimeError("runner was imported before the lightning environment")
    if runner.NIM_MAX_TOKENS != LIGHTNING_MAX_TOKENS:
        raise RuntimeError("runner did not resolve the 32768-token budget")
    enforce_authorized_llm(intended=runner.NIM_MODEL, endpoint=runner.NIM_ENDPOINT)

    runner.MATRIX = cells
    # Record the explicit backend regardless of whether the product registry is
    # healthy. This changes telemetry only; the coder/parser path is unchanged.
    runner._configured_backend_ok = lambda: False
    created_backends = []

    def build_recording_backend():
        backend = RecordingNimBackend(
            model=runner.NIM_MODEL,
            base_url=runner.NIM_ENDPOINT,
            api_key=os.environ["NVIDIA_API_KEY"],
            temperature=0.2,
            seed=42,
            timeout_s=300.0,
            max_tokens=runner.NIM_MAX_TOKENS,
        )
        created_backends.append(backend)
        return backend

    runner.build_nim_backend = build_recording_backend
    configuration = runner.configure_llm_arm()
    rows = []
    cell_summaries = []
    for task in load_tasks(list(PREFLIGHT_TASKS)):
        manifest = runner.run_cell(task, max_iterations=1, sandbox=False)
        backend = created_backends[-1]
        cell_dir = cells / runner.ARM / task.task_id / f"{task.task_id}_det"
        audit = json.loads((cell_dir / "repair_audit.json").read_text())
        iterations = audit.get("iterations") or []
        parser = (
            classify_coder_notes(
                iterations[-1].get("coder_notes"),
                int(iterations[-1].get("coder_changes") or 0),
            )
            if iterations
            else "no repair iteration"
        )
        for index, call in enumerate(backend.preflight_calls, start=1):
            row = {
                "task_id": task.task_id,
                "call": index,
                **call,
                "parser": "probe/not parsed",
            }
            if index == len(backend.preflight_calls):
                row["parser"] = parser
            rows.append(row)
        cell_summaries.append(
            {
                "task_id": task.task_id,
                "keep": manifest.get("keep"),
                "detector_patched": manifest.get("detector_patched"),
                "parser": parser,
                "calls": len(backend.preflight_calls),
                "prompt_hash": manifest.get("prompt_hash"),
                "max_tokens": manifest.get("max_tokens"),
            }
        )

    report = {
        "model": runner.NIM_MODEL,
        "max_tokens": runner.NIM_MAX_TOKENS,
        "endpoint": runner.NIM_ENDPOINT,
        "configuration": configuration,
        "call_ceiling": 4,
        "tasks": list(PREFLIGHT_TASKS),
        "iterations_per_cell": 1,
        "rows": rows,
        "cells": cell_summaries,
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2))
    print(_markdown_table(rows))
    print(f"preflight report: {output}")
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--cells-dir", type=Path, default=DEFAULT_CELLS)
    args = parser.parse_args()
    run_preflight(args.output, args.cells_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
