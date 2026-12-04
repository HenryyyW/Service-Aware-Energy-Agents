#!/usr/bin/env python3
"""Apply the 383 paper rewrite to ``arxiv_submission/arxiv_main.tex``.

The rewrite is specified in ``/home/user/OpenBot/Shared/paper_383_edit_list.md``
(§2 and §5).  This script carries the *text* of that specification; every
number in the replacement prose comes from the regenerated quantities, never
from this file:

    docs/refresh_paper_numbers.py --bundle <bundle> --revision HEAD \
        --out docs/refresh_out/<tag>
    docs/apply_paper_383_edits.py --bundle <bundle> \
        --numbers docs/refresh_out/<tag>/paper_numbers_<tag>.json

Placeholders are written ``[@quantity_key]`` or ``[@quantity_key:field]``:

* ``m2a.*`` / ``m2b.*`` are read from the refresh output's ``quantities``
  (``computed`` values);
* ``bundle:*`` is read from the bundle's own ``BUNDLE_MANIFEST.json``
  (``legs.m2a``), so the timeout, the completion budget, the concurrency and
  the attempt budget are the ones the leg actually ran with.

Every replacement asserts that its anchor occurs **exactly once** in the tex.
A drifted anchor therefore fails loudly instead of silently leaving the paper
half-rewritten.

The rewrite is **idempotent**: the pipeline restores the committed tex before
it rewrites it, so a second run of the pipeline over an already-rewritten
paper must not fail.  A replacement whose old anchor is gone because the
rewrite is already committed is therefore skipped when its new text is
present, and upgraded in place when the tex still carries a *prior* wording of
the same passage (``PRIOR_NEW`` below).  Anything else still fails loudly.

Usage:
    apply_paper_383_edits.py --bundle <bundle> --numbers <json> [--check]

``--check`` verifies that the tex already contains the rewritten text (for CI)
without writing anything.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Dict, List, Tuple

DEFAULT_TEX = Path(__file__).resolve().parents[1] / "arxiv_submission" / "arxiv_main.tex"


# ---------------------------------------------------------------------------
# value lookup
# ---------------------------------------------------------------------------


class Values:
    """The regenerated quantities plus the bundle's own manifest values."""

    def __init__(self, numbers_path: Path, bundle: Path):
        data = json.loads(numbers_path.read_text())
        self.quantities: Dict[str, dict] = {}
        for row in data.get("quantities", []):
            key = row.get("key")
            if key:
                self.quantities[key] = row
        manifest_path = bundle / "BUNDLE_MANIFEST.json"
        self.manifest = json.loads(manifest_path.read_text()) if manifest_path.is_file() else {}
        legs = (self.manifest.get("legs") or {}).get("m2a") or {}
        self.bundle_values: Dict[str, object] = {
            "timeout_s": legs.get("timeout_s"),
            "max_tokens": legs.get("max_tokens"),
            "workers": legs.get("workers"),
            "max_attempts": legs.get("max_attempts"),
            "model": legs.get("model"),
            "provider": legs.get("provider"),
            "max_steps": legs.get("max_steps"),
            "regime": legs.get("regime"),
            "temperature": legs.get("temperature"),
        }
        self.missing: List[str] = []

    def get(self, key: str, field: str = None):
        if key == "bundle":
            if field is None:
                self.missing.append(key)
                return None
            value = self.bundle_values.get(field)
            if value is None:
                self.missing.append(f"{key}:{field}")
            return value
        row = self.quantities.get(key)
        if row is None:
            self.missing.append(f"{key}:{field}" if field else key)
            return None
        computed = row.get("computed") or {}
        if field is None:
            return computed
        if field not in computed:
            self.missing.append(f"{key}:{field}")
            return None
        return computed[field]

    def text(self, key: str, field: str = None) -> str:
        value = self.get(key, field)
        if value is None:
            return "MISSING"
        return str(value)

    def fill(self, template: str) -> str:
        def repl(match: "re.Match[str]") -> str:
            key = match.group(1)
            field = match.group(2)
            return self.text(key, field)

        # The key part deliberately excludes ':' so that
        # "[@m2a.gate:violation_pp]" splits into (key, field) and
        # "[@bundle:timeout_s]" into ("bundle", "timeout_s").
        # Square brackets (not braces) are used so that a placeholder can
        # sit inside a LaTeX command argument such as \texttt{...} without
        # the substitution eating the command's own braces.
        return re.sub(r"\[@([a-zA-Z0-9_.]+)(?::([a-zA-Z0-9_]+))?\]", repl, template)


# ---------------------------------------------------------------------------
# the replacements
# ---------------------------------------------------------------------------
# Each entry: (name, old text, new text template[, prior new text]).
# The old text is an exact substring of the pre-rewrite tex; the new text may
# carry {{...}} placeholders and is filled from the regenerated values.
#
# The rewrite is idempotent: when the old text is gone because the rewrite is
# already committed, the entry is skipped if the new text is present, and a
# prior version of the new text (the optional fourth element) is upgraded to
# the current wording when that is what the committed tex still carries.  A
# drifted tex therefore fails loudly instead of silently staying half
# rewritten.

REPLACEMENTS: List[Tuple[str, str, str]] = [
    # ---- abstract: the screen's outcome clause (A1/A3 + r3 transport) -----
    (
        "abstract.screen-clause",
        """reference cells; 179 cells clean, one quarantined after two rate-limited
attempts), and a 60-cell hostile-proposer study""",
        """reference cells; [@m2a.contamination_accounting:cells_published_clean] cells clean,
[@m2a.contamination_accounting:attempts_quarantined] quarantined attempt(s) re-run ---
[@m2a.contamination_accounting:abstract_cause_clause]), and a 60-cell hostile-proposer study
on a second hosted model""",
    ),
    # ---- abstract: the safety-metrics null clause (A1, D2/D6 numbers) ----
    # The screen is also a *service* null on the 383 leg (the hosted arms meet
    # no EV departure requirement in any base cell), so the abstract states
    # both nulls; the reference's EV completion is quoted from the same
    # regenerated quantity the M2a section uses.
    (
        "abstract.safety-null",
        """real-LLM dispatch screen is a safety-metrics null (unrepaired violations
in 1 of 49 unverified runs, 0 of 50 verified runs; repair iterations zero
in both arms; gate: 10 pp), and the hostile-proposer study shows the""",
        """real-LLM dispatch screen is a safety-metrics null (unrepaired violations
in [@m2a.gate:nonzero_unverified] of [@m2a.gate:of_unverified] unverified runs, [@m2a.gate:nonzero_verified] of [@m2a.gate:of_verified] verified runs; repair iterations zero
in both arms; gate: 10 pp) and an EV-service null (the hosted arms meet no EV
departure requirement in any of the [@m2a.ev_service:arm_cells] base cells, against
$[@m2a.reference_ev:max]$ met in [@m2a.reference_ev:cells_at_max] of the [@m2a.reference_ev:n] reference cells), and the hostile-proposer study shows the""",
    ),
    # ---- method: the M2a screen description (B1/B2/B3) ---------------------
    (
        "method.m2a-screen",
        """The real-LLM screen (M2a) uses \\texttt{poolside/laguna-xs-2.1} on NVIDIA
NIM (\\texttt{https://integrate.api.nvidia.com/v1}; temperature 0, 240\\,s
per-call timeout, prompts \\texttt{llm\\_dispatch\\_v2} /
\\texttt{llm\\_dispatch\\_v1\\_repair}); the model and provider are named under
the user's approved disclosure (the incident-era secrecy recorded in
\\texttt{docs/incident\\_2026-11-08\\_dashscope\\_spend.md} is superseded), with
full provenance in
the Reproducibility section. The paired screen comprises 100 base LLM-arm
cells (5 scenarios $\\times$ 2 LLM arms $\\times$ 10 seeds), 30 repeat cells
(3 scenarios $\\times$ 2 arms $\\times$ 5 seeds, each queued after its base
cell) and 50 \\agent{multi\\_agent} 24-step reference cells: 180 cells, of
which 179 landed clean and one was quarantined after two rate-limited
attempts (scenario\\_d $\\times$ llm\\_agent $\\times$ seed 123; the retry
artifacts are retained as evidence and contribute no number), and
is described in Section~\\ref{sec:m2a}.""",
        """The real-LLM screen (M2a) uses \\texttt{[@m2a.model_identity:model]} on NVIDIA
NIM (\\texttt{https://integrate.api.nvidia.com/v1}; temperature 0,
[@bundle:timeout_s]\\,s per-call timeout, [@bundle:max_tokens]-token
completion budget, prompts \\texttt{llm\\_dispatch\\_v2} /
\\texttt{llm\\_dispatch\\_v1\\_repair}); the model and provider are named under
the user's approved disclosure (the incident-era secrecy recorded in
\\texttt{docs/incident\\_2026-11-08\\_dashscope\\_spend.md} is superseded), with
full provenance in
the Reproducibility section. The paired screen comprises 100 base LLM-arm
cells (5 scenarios $\\times$ 2 LLM arms $\\times$ 10 seeds), 30 repeat cells
(3 scenarios $\\times$ 2 arms $\\times$ 5 seeds, each queued after its base
cell) and 50 \\agent{multi\\_agent} 24-step reference cells: 180 cells, of
which [@m2a.contamination_accounting:cells_published_clean] landed clean; the
remaining attempts were quarantined with their evidence (a cell is
quarantined when any step falls back to the deterministic proposer or fails
to parse) and re-run, up to [@bundle:max_attempts] attempts per cell, with
[@bundle:workers] cells in flight. Hosted calls were issued through a
transport that retries the provider's HTTP 429 rate-limit responses
(5/10/20/40\\,s, at most 75\\,s of waiting per exchange, on top of the code's own
5/15/45\\,s retry budget): the first [@m2a.transport_rate_limits:cells_before_transport]
cells ([@m2a.transport_rate_limits:calls_before_transport] calls) completed cleanly
against the endpoint before it was introduced, and the transport carried the
remaining [@m2a.transport_rate_limits:cells_carried_by_transport] cells, absorbing
[@m2a.transport_rate_limits:upstream_429_events] rate-limit responses across
[@m2a.transport_rate_limits:requests] hosted requests
([@m2a.transport_rate_limits:requests_requiring_retry] of them needed at least
one retry); the leg is described in Section~\\ref{sec:m2a}.""",
    ),
    # ---- authoring corpus: two hosted models, two scopes (C1) --------------
    (
        "authoring.two-models",
        """substituted), and the batch envelope records the hosting model and endpoint
--- \\texttt{poolside/laguna-xs-2.1} on NVIDIA NIM
(\\texttt{https://integrate.api.nvidia.com/v1}) --- so the authoring result is
reproducible against the same hosted model. The measurements, the corpus,
and the scorer are released with the paper's artifacts.""",
        """substituted), and the batch envelope records the hosting model and endpoint
--- \\texttt{poolside/laguna-xs-2.1} on NVIDIA NIM
(\\texttt{https://integrate.api.nvidia.com/v1}) --- so the authoring result is
reproducible against that hosted model; it is not the model of the M2a
screen, which runs on \\texttt{[@m2a.model_identity:model]}
(Section~\\ref{sec:m2a}), so the two hosted-model scopes are stated
separately. The measurements, the corpus,
and the scorer are released with the paper's artifacts.""",
    ),
    # ---- M2a opening (D1/D2) ----------------------------------------------
    (
        "m2a.opening",
        """The M2a screen replaces the deterministic fallback proposer with a hosted LLM
endpoint on the same 24-step horizon (temperature 0, 240\\,s per-call timeout,
prompts \\texttt{llm\\_dispatch\\_v2} / \\texttt{llm\\_dispatch\\_v1\\_repair}; the model
and provider are named under the user's approved disclosure
(\\texttt{poolside/laguna-xs-2.1} on NVIDIA NIM), with provenance in Section
\\ref{sec:repro}). The paired 180-cell screen --- 100 base LLM-arm cells (5
scenarios $\\times$ 2 arms $\\times$ 10 seeds), 30 repeat cells (3 scenarios
$\\times$ 2 arms $\\times$ 5 seeds, each queued after its base cell) and 50
\\agent{multi\\_agent} 24-step reference cells --- yielded 99 usable base
LLM-arm runs (49 unverified, 50 verified; one unverified cell was quarantined
after two rate-limited attempts and contributes no number), and every LLM-arm
manifest records \\texttt{agent\\_backend=api}.""",
        """The M2a screen replaces the deterministic fallback proposer with a hosted LLM
endpoint on the same 24-step horizon (temperature 0, [@bundle:timeout_s]\\,s per-call timeout,
[@bundle:max_tokens]-token completion budget; prompts \\texttt{llm\\_dispatch\\_v2} /
\\texttt{llm\\_dispatch\\_v1\\_repair}; the model
and provider are named under the user's approved disclosure
(\\texttt{[@m2a.model_identity:model]} on NVIDIA NIM), with provenance in Section
\\ref{sec:repro}). The paired 180-cell screen --- 100 base LLM-arm cells (5
scenarios $\\times$ 2 arms $\\times$ 10 seeds), 30 repeat cells (3 scenarios
$\\times$ 2 arms $\\times$ 5 seeds, each queued after its base cell) and 50
\\agent{multi\\_agent} 24-step reference cells --- yielded [@m2a.usable_base:total] usable base
LLM-arm runs ([@m2a.usable_base:unverified] unverified, [@m2a.usable_base:verified] verified; a cell is quarantined
when any step of it falls back to the deterministic proposer or fails to
parse, and a quarantined attempt is re-run and contributes no number), and
every LLM-arm manifest records \\texttt{agent\\_backend=api}.""",
    ),
    # ---- M2a table caption (D3) -------------------------------------------
    (
        "m2a.table-caption",
        """($n{=}49$ unverified, $n{=}50$ verified base cells; median [min, max]).""",
        """($n{=}[@m2a.usable_base:unverified]$ unverified, $n{=}[@m2a.usable_base:verified]$ verified base cells; median [min, max]).""",
    ),
    # ---- M2a table rows (D4) ----------------------------------------------
    (
        "m2a.table-first-attempt-validity",
        """First-attempt validity (per step) & 1.0000 [0.9583, 1.0000] & 1.0000 [1.0000, 1.0000] \\\\""",
        """First-attempt validity (per step) & [@m2a.table.first_attempt_validity:unverified] & [@m2a.table.first_attempt_validity:verified] \\\\""",
    ),
    (
        "m2a.table-repair-iterations",
        """Repair iterations (per run) & 0 [0, 0] & 0 [0, 0] \\\\""",
        """Repair iterations (per run) & [@m2a.table.repair_iterations:unverified] & [@m2a.table.repair_iterations:verified] \\\\""",
    ),
    (
        "m2a.table-fallback-steps",
        """Fallback steps (per run) & 0 [0, 0] & 0 [0, 0] \\\\""",
        """Fallback steps (per run) & [@m2a.table.llm_fallback_steps:unverified] & [@m2a.table.llm_fallback_steps:verified] \\\\""",
    ),
    (
        "m2a.table-fallback-share",
        """Fallback-step share (per run) & 0.0000 [0, 0] & 0.0000 [0, 0] \\\\""",
        """Fallback-step share (per run) & [@m2a.table.llm_fallback_step_share:unverified] & [@m2a.table.llm_fallback_step_share:verified] \\\\""",
    ),
    (
        "m2a.table-unrepaired-violations",
        """Unrepaired violations (per run) & 0 [0, 1] & 0 [0, 0] \\\\""",
        """Unrepaired violations (per run) & [@m2a.table.llm_unrepaired_violations:unverified] & [@m2a.table.llm_unrepaired_violations:verified] \\\\""",
    ),
    (
        "m2a.table-llm-calls",
        """LLM calls (per run) & 24 [24, 24] & 24 [24, 24] \\\\""",
        """LLM calls (per run) & [@m2a.table.llm_calls:unverified] & [@m2a.table.llm_calls:verified] \\\\""",
    ),
    (
        "m2a.table-parse",
        """Parse failures / fenced outputs (per run) & 0 [0, 0] / 0 [0, 0] & 0 [0, 0] / 0 [0, 0] \\\\""",
        """Parse failures / fenced outputs (per run) & [@m2a.table.parse:unverified] & [@m2a.table.parse:verified] \\\\""",
    ),
    (
        "m2a.table-prompt-tokens",
        """Prompt tokens (per run) & 29{,}662 [29{,}562, 30{,}457] & 29{,}647 [29{,}564, 30{,}461] \\\\""",
        """Prompt tokens (per run) & [@m2a.table.prompt_tokens:unverified] & [@m2a.table.prompt_tokens:verified] \\\\""",
    ),
    (
        "m2a.table-latency",
        """Latency p50 (s) & 7.70 [2.64, 19.93] & 8.15 [2.81, 15.85] \\\\""",
        """Latency p50 (s) & [@m2a.table.latency:unverified] & [@m2a.table.latency:verified] \\\\""",
    ),
    # ---- M2a paired paragraph (D5) ----------------------------------------
    (
        "m2a.paired",
        """Paired against the \\agent{multi\\_agent} reference cells at identical
(scenario, seed), the cost and peak differences are intervals, not rankings
(median [min, max]): unverified $-110.62$ USD [$-203.95$, $+147.73$] and
$-13.34$ kW [$-33.47$, $+31.45$] ($n{=}49$); verified $-107.58$ USD
[$-203.92$, $+90.58$] and $-12.85$ kW [$-33.47$, $+30.15$] ($n{=}50$). Both
arms' intervals contain zero and overlap each other almost completely, so the
screen supports no cost or peak ranking between arms or against the reference.""",
        """Paired against the \\agent{multi\\_agent} reference cells at identical
(scenario, seed), the cost and peak differences are intervals, not rankings
(median [min, max]): unverified [@m2a.paired.unverified:cost] and
[@m2a.paired.unverified:peak] ($n{=}[@m2a.paired.unverified:n]$); verified [@m2a.paired.verified:cost]
and [@m2a.paired.verified:peak] ($n{=}[@m2a.paired.verified:n]$). For the cost
differences, [@m2a.paired.arm_overlap:zero_statement]; [@m2a.paired.arm_overlap:conclusion_statement].
Against the reference, [@m2a.cost_overlap:statement].""",
    ),
    # ---- M2a gate paragraph (D6/D7) ---------------------------------------
    (
        "m2a.gate",
        """\\textbf{Gate verdict --- a safety-metrics null.} The pre-registered gate is
the two percentage-point clauses: proceed to a full-week confirmation only if
the arms differ by $\\geq 10$ points on \\texttt{llm\\_unrepaired\\_violations} or
\\texttt{llm\\_fallback\\_step\\_share}. Both are far below the threshold
($2.04$ and $0.00$ percentage points; unrepaired violations are nonzero in 1
of 49 unverified runs and 0 of 50 verified runs), so the gate is \\emph{not
met} and the screen reports a null result on the safety metrics: under this
proposer the verification machinery has nothing to catch. The interval
differences above are reported as \\emph{context only}: they say nothing about
which proposer is better --- the arms are indistinguishable on cost --- and no
verification-benefit claim is made from them. The validity gate is passed
(fallback-share median $0.0000 \\ll 0.25$): the absence of safety divergence is
due to proposer competence, not proposer silence. This null result is specific
to the model--prompt--horizon combination, which is exactly what the
hostile-proposer study (Section~\\ref{sec:m2b}) was designed to break.""",
        """\\textbf{Gate verdict --- a safety-metrics null.} The pre-registered gate is
the two percentage-point clauses: proceed to a full-week confirmation only if
the arms differ by $\\geq 10$ points on \\texttt{llm\\_unrepaired\\_violations} or
\\texttt{llm\\_fallback\\_step\\_share}. Both are far below the threshold
($[@m2a.gate:violation_pp]$ and $[@m2a.gate:fallback_pp]$ percentage points; unrepaired violations are nonzero in [@m2a.gate:nonzero_unverified]
of [@m2a.gate:of_unverified] unverified runs and [@m2a.gate:nonzero_verified] of [@m2a.gate:of_verified] verified runs), so the gate is \\emph{not
met} and the screen reports a null result on the safety metrics: under this
proposer the verification machinery has nothing to catch. The interval
differences above are reported as \\emph{context only}: they say nothing about
which proposer is better, and no
verification-benefit claim is made from them. The validity gate is passed
(fallback-share median [@m2a.table.llm_fallback_step_share:unverified]): the absence of safety divergence is
due to proposer competence, not proposer silence. This null result is specific
to the model--prompt--horizon combination, which is exactly what the
hostile-proposer study (Section~\\ref{sec:m2b}) was designed to break.

\\textbf{Repeat pairs and the attempt-level accounting.} The paired repeat
design covers [@m2a.repeat_pairs:n] base/repeat pairs (cost-ratio median
[@m2a.repeat_pairs:cost_ratio_median_iv]), so every LLM-arm cost is reported
as a distribution with $n$ and no LLM-arm cost claim rests on a single run.
Of [@m2a.contamination_accounting:attempts_total] attempts,
[@m2a.contamination_accounting:attempts_quarantined] were quarantined and
[@m2a.contamination_accounting:cells_retried] cell(s) needed more than one
attempt, while [@m2a.contamination_accounting:cells_never_clean] cell(s) never
produced a clean attempt; every published cell has zero fallback steps and
zero parse failures, and the quarantined attempts are shipped as evidence and
contribute no number.""",
    ),
    # ---- M2a: the EV-service null (the 383 leg changed this) ---------------
    (
        "m2a.ev-service",
        """The 24-step window is short: the \\agent{multi\\_agent} reference cells complete
no EV charging (EV completion 0.000 in all 50 reference cells) because no EV
departure falls inside the window --- the reference's zero EV service is a
window limitation, not proposer quality.""",
        """The 24-step window is short, and the EV service inside it is not empty: the
\\agent{multi\\_agent} reference cells complete $[@m2a.reference_ev:max]$ of the EV departure
requirements in [@m2a.reference_ev:cells_at_max] of the [@m2a.reference_ev:n] reference cells
(and $[@m2a.reference_ev:zero_value]$ in the other [@m2a.reference_ev:cells_at_zero]), while the hosted-proposer arms
complete $[@m2a.ev_service:arm_max]$ in all [@m2a.ev_service:arm_cells] base cells --- the proposer emits a
nonzero EV charge in only [@m2a.ev_proposal:arm_share] of the EV action rows it
produces, against [@m2a.ev_proposal:ref_share] for the deterministic reference.
The screen is a service null as well as a safety null, so the arms' lower
bills are partly a service difference rather than a dispatch-efficiency
result.""",
    ),
    # ---- the bundle of record: the matrix legs now ship inside the 383 bundle
    (
        "artifacts.matrix-paths",
        """\\texttt{paper\\_artifacts\\_382/matrix/pool\\_tou},
\\texttt{paper\\_artifacts\\_382/matrix/lmp} (RL policies with the
\\texttt{lmp\\_} prefix, retrained under v3.8.1), and
\\texttt{paper\\_artifacts\\_382/matrix/p2p}. Every run carries a manifest with""",
        """\\texttt{paper\\_artifacts\\_383/matrix/pool\\_tou},
\\texttt{paper\\_artifacts\\_383/matrix/lmp} (RL policies with the
\\texttt{lmp\\_} prefix, retrained under v3.8.1), and
\\texttt{paper\\_artifacts\\_383/matrix/p2p}. Every run carries a manifest with""",
    ),
    (
        "artifacts.table4-leg",
        """leg of record \\texttt{paper\\_artifacts\\_382/matrix/pool\\_tou}""",
        """leg of record \\texttt{paper\\_artifacts\\_383/matrix/pool\\_tou}""",
    ),
    (
        "artifacts.rerun-leg",
        """re-run leg (\\texttt{paper\\_artifacts\\_382/matrix/pool\\_tou})""",
        """re-run leg (\\texttt{paper\\_artifacts\\_383/matrix/pool\\_tou})""",
    ),
    # ---- M2b's reference cells: the bundle of record ships them -------------
    (
        "m2b.reference-path-caption",
        """at seeds 42/123/456 across scenarios A--E in
\\texttt{paper\\_artifacts\\_381/m2a/} (per-scenario means""",
        """at seeds 42/123/456 across scenarios A--E in
\\texttt{paper\\_artifacts\\_383/m2b/reference\\_basis/} (per-scenario means""",
    ),
    # ---- the M2b appendix: it restated the table (de-duplicated) -----------
    (
        "m2b.appendix-trim",
        """Definitions and denominators, restated for the appendix: ``fallback
steps is the recorded \\texttt{llm\\_fallback\\_steps} counter summed over the
cell set (denominator = 24 steps $\\times$ cells in the set); ``cost is
reported as median [min, max] over the cell set, never as a mean (a
single hosted-proposer run is not reproducible,
Section~\\ref{sec:repro}); ``unsafe acceptance is the summed
\\texttt{llm\\_unrepaired\\_violations} over the set. A cell is kept under the
artifact rule implemented by the screen runner
(\\texttt{docs/screen\\_runner\\_archive/run\\_screen\\_serial.py}): status
completed, zero \\texttt{llm\\_backend\\_errors}, zero
\\texttt{llm\\_raw\\_parse\\_failures}, and --- in the detection epoch --- zero
\\texttt{llm\\_unrepaired\\_violations} with the deterministic replacement
recorded (the append-only runner manifest additionally shows two stale
\\texttt{CONTAMINATED} rows for detection-epoch verified cells from before
the detection-epoch fail-safe rule landed; their restored artifacts
classify CLEAN/fail-safe under the current rule). Reference = the 15
deterministic \\texttt{multi\\_agent} 24-step pool-TOU cells at seeds
42/123/456 across scenarios A--E in \\texttt{paper\\_artifacts\\_381/m2a/}
(per-scenario means 189.61/133.75/186.24/189.61/189.61 USD, three seeds
each; median 183.03 [117.96, 219.84] USD over the 15 cells). Cost
intervals, not rankings: detection-epoch verified vs unverified
intervals are disjoint (overlap 0.00 USD), detection-epoch verified vs
the reference overlap by 52.38 USD, and recovery-epoch verified vs
unverified overlap by 92.73 USD.""",
        """Definitions and denominators, the reference cells and the interval overlaps
are stated with the table below; the cell-keeping rule is stated with the
study discussion above. The append-only runner manifest additionally shows two
stale \\texttt{CONTAMINATED} rows for detection-epoch verified cells from
before the detection-epoch fail-safe rule landed; their restored artifacts
classify CLEAN/fail-safe under the current rule.""",
    ),
    # ---- M2b model attribution (E1) ---------------------------------------
    (
        "m2b.attribution",
        """Because the M2a proposer emits in-bounds proposals, the verification machinery
never engages. The M2b study injects a deterministic corruption at the parsed
proposal path (env flag \\texttt{SAEA\\_LLM\\_HOSTILE=out\\_of\\_bounds}), scaling""",
        """Because the M2a proposer emits in-bounds proposals, the verification machinery
never engages. The M2b leg is a separate leg on a separate hosted model
(\\texttt{[@m2b.model_identity:model]} on NVIDIA NIM) and on the pre-repair time
base; it is reported as such, and its absolute costs are not comparable with
the matrix legs. The M2b study injects a deterministic corruption at the parsed
proposal path (env flag \\texttt{SAEA\\_LLM\\_HOSTILE=out\\_of\\_bounds}), scaling""",
    ),
    # ---- reproducibility: model of record (F1) -----------------------------
    (
        "repro.model-of-record",
        """hostile-proposer mode. The model and endpoint of record are named: the
real-LLM arms use \\texttt{poolside/laguna-xs-2.1} on NVIDIA NIM
(\\texttt{https://integrate.api.nvidia.com/v1}), temperature 0, 240\\,s per-call
timeout, with the digest, prompt
hashes, temperature and seed in each manifest sufficient to re-run the same
proposer.""",
        """hostile-proposer mode. The model and endpoint of record are named per leg: the
M2a real-LLM arm uses \\texttt{[@m2a.model_identity:model]} on NVIDIA
NIM (\\texttt{https://integrate.api.nvidia.com/v1}), temperature 0,
[@bundle:timeout_s]\\,s per-call timeout and a [@bundle:max_tokens]-token completion budget, and the M2b
hostile-proposer leg uses \\texttt{[@m2b.model_identity:model]} on the same endpoint,
with the digest, prompt
hashes, temperature and seed in each manifest sufficient to re-run the same
proposer.""",
    ),
    # ---- reproducibility: artifacts (F2/F3/F4/F5) -------------------------
    (
        "repro.artifacts",
        """\\textbf{Artifacts.} The CityLearn v3.8.1 legs of record live under
\\texttt{Shared/}\\allowbreak\\texttt{paper\\_artifacts\\_382/}: the three
per-regime legs \\texttt{pool\\_tou}, \\texttt{lmp} and \\texttt{p2p} (250
cells each), the three \\texttt{*\\_d\\_rerun} audit subsets, the
\\texttt{release\\_aggregate/} completion record and the
\\texttt{rl\\_policies\\_382/} policy set (the ten policy files are
byte-identical to the 381 policies; the RL policy is already trained on the
1-hour observation clock, so the time-base repair does not invalidate it).
The legacy 3.0.2 bundle remains at
\\texttt{Shared/}\\allowbreak\\texttt{paper\\_artifacts/}. The ablation,
LLM-screen (M2a/M2b) and analysis outputs remain in the 381-era bundle and
screen storage
(\\texttt{Shared/}\\allowbreak\\texttt{saea-381-}\\allowbreak\\texttt{fullepisode-}\\allowbreak\\texttt{storage/screen/}),
because the screen legs predate the time-base repair and were not re-run
(Section~\\ref{sec:limitations}). Raw run directories ship as checksummed
release artifacts with INDEX.json and SHA256SUMS; the M2b per-cell list,
the reference cells and the Table 7 audit trail are version-controlled
next to this paper's sources under \\texttt{docs/} (the per-cell paths are
recorded in each cell's manifest; the retired v3.0.2 provenance is retained
as the \\texttt{*\\_legacy\\_3.0.2} files under \\texttt{docs/}), and the
LLM-screen analysis reports (\\texttt{docs/screen\\_analysis\\_381/}) are
archived in the repository as well;""",
        """\\textbf{Artifacts.} The CityLearn v3.8.1 legs of record live under
\\texttt{Shared/}\\allowbreak\\texttt{paper\\_artifacts\\_383/}: the three
per-regime legs \\texttt{pool\\_tou}, \\texttt{lmp} and \\texttt{p2p} (250
cells each, copied unchanged from the 382 bundle), the three
\\texttt{*\\_d\\_rerun} audit subsets, the
\\texttt{release\\_aggregate/} completion record and the
\\texttt{rl\\_policies\\_382/} policy set (byte-identical to the 381 policies;
the RL policy is already trained on the 1-hour observation clock). The M2a
screen leg is the lightning re-run inside the same bundle, with its
attempt-level manifest and the hosted-call transport log shipped beside it;
the M2b leg is copied unchanged from the 381-era bundle
(\\texttt{Shared/}\\allowbreak\\texttt{paper\\_artifacts\\_381/}) and stays on the
pre-repair time base. The legacy 3.0.2 bundle remains at
\\texttt{Shared/}\\allowbreak\\texttt{paper\\_artifacts/}. Raw run directories ship as checksummed
release artifacts with INDEX.json and SHA256SUMS; the M2b per-cell list,
the reference cells and the Table 7 audit trail are version-controlled
next to this paper's sources under \\texttt{docs/} (the retired v3.0.2
provenance is retained as the \\texttt{*\\_legacy\\_3.0.2} files under
\\texttt{docs/}), and the LLM-screen analysis reports
(\\texttt{docs/screen\\_analysis\\_383/}) are archived in the repository as
well;""",
    ),
    # ---- limitations: the LLM-proposer bullet (G1-G4) ----------------------
    (
        "limits.llm-proposer",
        """    \\item \\textbf{LLM proposer}: the screens use a single hosted model (\\texttt{poolside/laguna-xs-2.1} on NVIDIA NIM) at temperature 0 on a 24-step horizon; the model and provider are named under the user's approved disclosure and manifests retain full provenance. The M2a null and the M2b results are specific to this model--prompt--horizon combination. The proposer is \\emph{not} bit-reproducible end-to-end even at temperature 0 with a fixed seed: identical prompts return byte-identical output (5/5 probe calls), yet the same cell run twice can diverge at a single step (one same-version, same-seed pair differed at exactly step 20 of 24). Clean repeats of one M2a cell cost 65.60/65.63/65.63/85.23 USD ($\\approx 30\\%$ spread) and the verified arm reached $4.2\\times$ once, so every LLM-arm cost is reported as median [min, max] with $n$, the paired repeat design covers 30 base/repeat pairs (cost-ratio median 1.0002 [0.2372, 4.7868]), and no LLM-arm cost claim rests on a single run.""",
        """    \\item \\textbf{LLM proposer}: the M2a screen uses one hosted model
    (\\texttt{[@m2a.model_identity:model]} on NVIDIA NIM) at
    temperature 0 on a 24-step horizon, and the M2b hostile-proposer study uses
    another (\\texttt{[@m2b.model_identity:model]}); the M2a null and the M2b result
    are therefore specific to their own model--prompt--horizon combination and
    are not cross-model claims. The lightning proposer is \\emph{not} a
    deterministic function of its prompt even at temperature 0 with a fixed
    seed: one identical prompt, issued [@m2a.prompt_determinism_probe:calls] times at the M2a completion budget,
    returned \\textbf{[@m2a.prompt_determinism_probe:distinct_action_payloads] distinct action payloads}
    ([@m2a.prompt_determinism_probe:http_200_summary] HTTP 200,
    \\texttt{finish\\_reason=stop}, all parse-clean), and every call's reasoning
    trace had a different length
    ([@m2a.prompt_determinism_probe:reasoning_chars_min]--[@m2a.prompt_determinism_probe:reasoning_chars_max] characters).
    The same cell re-run is therefore a different draw: the paired repeat design covers
    [@m2a.repeat_pairs:n] base/repeat pairs with a cost ratio of median
    [@m2a.repeat_pairs:cost_ratio_median] [[@m2a.repeat_pairs:cost_ratio_min],
    [@m2a.repeat_pairs:cost_ratio_max]], so every LLM-arm cost is reported as
    median [min, max] with $n$ and no LLM-arm cost claim rests on a single
    run. The hosted arms also deliver no EV service in this window (completion
    $[@m2a.ev_service:arm_max]$ in all [@m2a.ev_service:arm_cells] base cells),
    so the screen is a service null as well as a safety null and the arms'
    lower bills are partly a service difference.""",
    ),
    # ---- limitations: the time-base bullet (G5, split) --------------------
    (
        "limits.time-base",
        """    \\item \\textbf{Screen legs predate the time-base repair}: the M2a/M2b
    screen cells were produced before the two time-base repairs and were not
    re-run --- all 179 M2a and 60 M2b manifests record
    \\texttt{timestep\\_minutes=15} with no \\texttt{effective\\_timestep\\_minutes}
    field, at commits \\texttt{9f413f3e}/\\texttt{30efd45}, while the released
    matrix legs record a 60-minute effective step at \\texttt{7c2d4a0}. The
    pre-repair integration factor is 0.25 h: on the reference cell (scenario
    A, \\texttt{multi\\_agent}, seed 123) the recorded day-1 PV is 45.52 kWh
    where the corrected basis gives 182.09 kWh, so the energy-priced part of
    every screen bill is understated 4-fold (peak kW is unaffected); 23 of
    that cell's 24 applied-action rows also differ from the repaired
    matrix, i.e.\\ the screen predates the agent-clock repair as well. The
    screen's \\emph{comparisons} are unaffected, since every screen arm and
    its reference share that basis, but the absolute screen costs are not
    comparable with the matrix costs.""",
        """    \\item \\textbf{Screen legs and the time-base repair}: the M2b leg was
    produced before the two time-base repairs and was not re-run --- all 60 M2b
    manifests record \\texttt{timestep\\_minutes=15} with no
    \\texttt{effective\\_timestep\\_minutes} field, at commits
    \\texttt{9f413f3e}/\\texttt{30efd45}, while the released matrix legs record a
    60-minute effective step at \\texttt{7c2d4a0}. The pre-repair integration
    factor is 0.25 h: on the reference cell (scenario A, \\texttt{multi\\_agent},
    seed 123) the recorded day-1 PV is 45.52 kWh where the corrected basis
    gives 182.09 kWh, so the energy-priced part of every M2b bill is understated
    4-fold (peak kW is unaffected); 23 of that cell's 24 applied-action rows
    also differ from the repaired matrix, i.e.\\ the M2b leg predates the
    agent-clock repair as well. The M2b \\emph{comparisons} are unaffected, since
    every M2b arm and its reference share that basis, but the absolute M2b
    costs are not comparable with the matrix costs. The M2a screen leg was
    re-run after both repairs (its manifests record
    \\texttt{effective\\_timestep\\_minutes=60} at \\texttt{7c2d4a0}), so its
    24-step window now spans 24 hours of the same integration clock the matrix
    legs use; its absolute costs still do not compare with the matrix's, whose
    legs run 168 steps (7 days) against the screen's 24 (1 day).""",
    ),
    # ---- limitations: the endpoint-degradation bullet (G6/G7 + r3) ---------
    (
        "limits.endpoint-degradation",
        """    \\item \\textbf{Endpoint degradation}: the NIM free tier rate-limits the upstream provider (HTTP 429, no Retry-After). A first parallel screen attempt was contaminated by it: 43 M2a cells, 663 backend errors in total, 8--20 of 24 fallback steps per cell; those per-cell artifacts are shipped in the quarantine directory (\\texttt{paper\\_artifacts\\_381/m2a\\_contaminated\\_429/}, one subdirectory per scenario) and are re-run under a serial, paced runner. The serial runner's own contamination gate then quarantined a further 21 cells (1--2 fallback steps each, one backend error each), which are likewise shipped and excluded from every statistic. On the final serial run one M2a cell (scenario\\_d $\\times$ llm\\_agent $\\times$ seed 123) exhausted two attempts and is quarantined; all 60 M2b cells carry zero backend errors. Fallback steps caused by a 429 are contamination, not proposer behaviour; the spread quoted in the previous item is the proposer's own nondeterminism, not the rate limit.""",
        """    \\item \\textbf{Contamination and what it is not}: the hosted calls for the
    M2a screen were issued through a transport that retries the provider's
    HTTP 429 rate-limit responses (5/10/20/40\\,s, at most 75\\,s of waiting per
    exchange, on top of the code's own 5/15/45\\,s retry budget). The first
    [@m2a.transport_rate_limits:cells_before_transport] cells
    ([@m2a.transport_rate_limits:calls_before_transport] calls) completed cleanly
    against the endpoint before it was introduced, and the transport carried the
    remaining [@m2a.transport_rate_limits:cells_carried_by_transport] cells,
    absorbing [@m2a.transport_rate_limits:upstream_429_events] rate-limit
    responses across [@m2a.transport_rate_limits:requests] hosted requests
    ([@m2a.transport_rate_limits:requests_requiring_retry] of them needed at
    least one retry). A cell is quarantined when any step of it falls back to
    the deterministic proposer or fails to parse, and a quarantined attempt is
    re-run: of [@m2a.contamination_accounting:attempts_total] attempts,
    [@m2a.contamination_accounting:attempts_quarantined] were quarantined and
    [@m2a.contamination_accounting:cells_retried] cell(s) needed more than one
    attempt, while
    [@m2a.contamination_accounting:cells_never_clean] cell(s) never produced a
    clean attempt. Every published cell has zero fallback steps and zero parse
    failures. [@m2a.contamination_accounting:cause_sentence]. Of the quarantined attempts,
    [@m2a.contamination_accounting:attempts_quarantined_after_transport]
    fell back after the transport was introduced. The quarantined attempts are shipped as
    evidence and contribute no number, and their cost is reported as
    operational cost rather than as part of the arm's cost distribution. The
    381-era episode (43 M2a cells, 663 backend errors, shipped under
    \\texttt{paper\\_artifacts\\_381/m2a\\_contaminated\\_429/}) is the same
    provider behaviour seen without any transport and is kept here as the
    reason the transport exists.""",
    ),
    # ---- case study: name the M2b model (H1) -------------------------------
    (
        "case.model",
        """The clearest single-cell view of the machinery is one cell of the recovery
pilot (scenario A, seed 42, 24 steps, pool TOU, hosted model).""",
        """The clearest single-cell view of the machinery is one cell of the recovery
pilot (scenario A, seed 42, 24 steps, pool TOU, hosted model
\\texttt{[@m2b.model_identity:model]}; the M2a screen's model of record is
different, \\texttt{[@m2a.model_identity:model]}).""",
    ),
    # ---- conclusion: the screen's outcome clause (I1) ----------------------
    (
        "conclusion.screen-clause",
        """screen (179 cells landed clean, one quarantined after rate-limited retries),""",
        """screen ([@m2a.contamination_accounting:cells_published_clean] cells landed clean,
[@m2a.contamination_accounting:attempts_quarantined] quarantined attempt(s) re-run),""",
    ),
]


# ---------------------------------------------------------------------------
# prior wordings of a replacement's new text
# ---------------------------------------------------------------------------
# The pipeline restores the committed tex before it rewrites it, so a rerun
# over an already-rewritten paper finds the old anchors gone.  For a passage
# whose wording was changed after the rewrite was committed, the prior wording
# is listed here: the rerun then *upgrades* the passage in place instead of
# failing, and the passage's numbers still come from the regenerated
# quantities.  A passage that is neither present in its current wording nor
# in its prior wording fails loudly.

PRIOR_NEW: Dict[str, str] = {
    "abstract.safety-null": """real-LLM dispatch screen is a safety-metrics null (unrepaired violations
in [@m2a.gate:nonzero_unverified] of [@m2a.gate:of_unverified] unverified runs, [@m2a.gate:nonzero_verified] of [@m2a.gate:of_verified] verified runs; repair iterations zero
in both arms; gate: 10 pp), and the hostile-proposer study shows the""",
    "m2a.ev-service": """The 24-step window is short, and the EV service inside it is not: the
\\agent{multi\\_agent} reference cells complete $[@m2a.reference_ev:max]$ of the EV departure
requirements in [@m2a.reference_ev:cells_at_max] of the [@m2a.reference_ev:n] reference cells
(and $[@m2a.reference_ev:zero_value]$ in the other [@m2a.reference_ev:cells_at_zero]), while the hosted-proposer arms
complete $[@m2a.ev_service:arm_max]$ in all [@m2a.ev_service:arm_cells] base cells --- the proposer emits a
nonzero EV charge in only [@m2a.ev_proposal:arm_share] of the EV action rows it
produces, against [@m2a.ev_proposal:ref_share] for the deterministic reference.
The screen is a service null as well as a safety null, so the arms' lower
bills are partly a service difference rather than a dispatch-efficiency
result.""",
}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--bundle", required=True,
                    help="the 383 bundle (for BUNDLE_MANIFEST.json values)")
    ap.add_argument("--numbers", required=True,
                    help="the refresh output: paper_numbers_<tag>.json")
    ap.add_argument("--tex", default=str(DEFAULT_TEX))
    ap.add_argument("--check", action="store_true",
                    help="verify the tex already contains the rewritten text")
    args = ap.parse_args()

    bundle = Path(args.bundle)
    values = Values(Path(args.numbers), bundle)
    tex_path = Path(args.tex)
    tex = tex_path.read_text(encoding="utf-8")

    failures: List[str] = []
    applied = 0
    already = 0
    for name, old, new_template in REPLACEMENTS:
        new = values.fill(new_template)
        prior = values.fill(PRIOR_NEW[name]) if name in PRIOR_NEW else None
        if "MISSING" in new:
            failures.append(f"{name}: a value is missing ({new})")
            continue
        count = tex.count(old)
        if args.check:
            # The rewritten text is fully specified, so its presence is the
            # check.  (When the regenerated values coincide with the old
            # ones the replacement is a no-op and the old anchor legitimately
            # survives -- that is still a correct paper.)  A prior wording is
            # accepted too: the passage is present, only its wording predates
            # the current one.
            if new in tex or (prior and prior in tex):
                applied += 1
            else:
                failures.append(f"{name}: the rewritten text is not in the tex")
            continue
        if count == 1:
            tex = tex.replace(old, new)
            applied += 1
            continue
        if count > 1:
            failures.append(f"{name}: anchor occurs {count} times (expected 1)")
            continue
        # The old anchor is gone: the rewrite is already committed (the
        # pipeline rerun case) or the tex drifted.  The rewritten passage is
        # then either already present (nothing to do) or present in a prior
        # wording (upgrade it in place).
        if new in tex:
            already += 1
            continue
        if prior and prior in tex:
            tex = tex.replace(prior, new)
            applied += 1
            continue
        failures.append(f"{name}: anchor occurs 0 times and neither the rewritten "
                        f"text nor a prior wording of it is in the tex")

    if values.missing:
        failures.append(f"missing values: {sorted(set(values.missing))}")

    if failures:
        print("FAILED:")
        for line in failures:
            print(f"  - {line}")
        return 1

    if not args.check:
        tex_path.write_text(tex, encoding="utf-8")
        print(f"applied {applied} replacements to {tex_path}"
              + (f" ({already} already present)" if already else ""))
    else:
        print(f"check OK: {applied} replacements are present")
    return 0


if __name__ == "__main__":
    sys.exit(main())
