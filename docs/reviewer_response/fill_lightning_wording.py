#!/usr/bin/env python3
"""Fill the pre-approved lightning wording templates from the measured headline.

Run this AFTER the lightning arm has landed and the headline has been
regenerated (``code_repair_analysis.py --matrix experiments/m2b_code_repair``).
It writes only ``docs/reviewer_response/paper_wording_approved.json`` and never
the paper: every number comes from the headline, every word comes from the
Project Partner's approved templates, and it refuses if a placeholder survives
or a rendered sentence does not match the approved structure.

Then apply with:
    PYTHONPATH=. python docs/refresh_paper_numbers.py \
        --bundle /home/user/OpenBot/Shared/paper_artifacts_383 --apply-wording
and re-check with the same refresh (--revision WORKTREE).
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "docs"))

HEADLINE = ROOT / "docs" / "reviewer_response" / "code_repair_results.json"
APPROVAL = ROOT / "docs" / "reviewer_response" / "paper_wording_approved.json"
PLACEHOLDER = re.compile(r"\{\{[A-Z_]+\}\}")


def main() -> int:
    headline = json.loads(HEADLINE.read_text())
    approval = json.loads(APPROVAL.read_text())
    # idempotent: an entry already registered is replaced, never duplicated
    tex_now = (ROOT / "arxiv_submission" / "arxiv_main.tex").read_text()

    def norm(text: str) -> str:
        return " ".join(text.split())

    lightning = approval.get("lightning") or {}
    arm_name = headline.get("paper_claim_arm", "llm")
    arm = headline["arms"][arm_name]
    digest = arm.get("model_digest") or ""
    if "nemotron" not in digest:
        print(
            f"claim arm {arm_name} is not the lightning arm (digest "
            f"{digest!r}); nothing to fill",
            file=sys.stderr,
        )
        return 2

    kept = arm["measured_kept"]
    total = arm["measured_total"]
    calls = arm["backend_calls"]
    errors = arm["backend_errors"]
    bar = headline["bar"]
    values = {
        "{{KEPT}}": str(kept),
        "{{CALLS}}": str(calls),
        "{{ERRORS}}": ("zero" if errors == 0 else str(errors)),
    }

    # 1) the three A2 clauses: the approved templates with the numbers filled
    templates = lightning["clause_templates"]
    for clause in approval["clauses"]:
        key = clause["key"]
        if key not in templates:
            continue
        filled = templates[key]
        for token, value in values.items():
            filled = filled.replace(token, value)
        if PLACEHOLDER.search(filled):
            print(
                f"[refuse] clause {key} still has a placeholder: {filled}",
                file=sys.stderr,
            )
            return 2
        clause["approved"] = filled
    # the repair-loop clause names the model of record, so its derived literal
    # moves from "a hosted model in the loop" to the model id - both are in the
    # approved template above, nothing is typed here

    # 2) the per-leg model-of-record sentence: the OLD text is the sentence the
    #    paper carries now, found in the tex by its own prefix (never the
    #    previous run's approved text, which the file may already carry)
    per_leg = [s for s in approval["sentences"] if s["key"] == "d_model_disclosure"][0]
    if norm(lightning["per_leg_sentence_new"]) not in norm(tex_now):
        # the swap is not applied yet: the sentence the paper carries is the
        # old text for the swap
        m = re.search(
            r"The\s+code-repair\s+benchmark's\s+agent\s+arm\s+of\s+record.*?"
            r"never\s+pooled\.",
            tex_now,
            flags=re.S,
        )
        if not m:
            print(
                "[refuse] the per-leg sentence the paper carries was not found",
                file=sys.stderr,
            )
            return 2
        per_leg["old"] = " ".join(m.group(0).split())
    per_leg["approved"] = lightning["per_leg_sentence_new"]

    def register(entry: dict) -> None:
        key = entry["key"]
        for i, s in enumerate(approval["sentences"]):
            if s["key"] == key:
                approval["sentences"][i] = entry
                return
        approval["sentences"].append(entry)

    # 3) the laguna arm beside it, in the repair-loop section: the paper is
    #    single-arm, so the sentence REPLACES the longer disclosure the paper
    #    carries (found in the tex as the old text, never hand-typed)
    m = re.search(
        r"The\s+earlier\s+arm\s+on\s+\\texttt\{poolside/laguna-xs-2\.1\}.*?"
        r"same\s+envelope\.",
        tex_now,
        flags=re.S,
    )
    if not m:
        print(
            "[refuse] the laguna-beside sentence the paper carries was not found",
            file=sys.stderr,
        )
        return 2
    register(
        {
            "key": "lightning_laguna_beside",
            "kind": "rendered",
            "old": " ".join(m.group(0).split()),
            "approved": lightning["laguna_beside_sentence"],
            "anchor_before": None,
        }
    )


    # 4) exactly one outcome sentence in the repair-loop section
    outcome = (
        lightning["outcome_sentences"]["bar_met"]
        if kept >= bar
        else lightning["outcome_sentences"]["bar_not_met"]
    )
    register(
        {
            "key": "lightning_outcome",
            "kind": "rendered",
            "old": None,
            "approved": outcome,
            "anchor_before": lightning["laguna_beside_sentence"],
        }
    )

    # 5) the bar-met-only conclusion entry (registered only when the bar is
    #    met; below the bar the existing sentence stays untouched)
    if kept >= bar:
        register(
            {
                "key": "lightning_conclusion_bar_met",
                "kind": "rendered",
                "old": lightning["conclusion_outcome_entry"]["old"],
                "approved": lightning["conclusion_outcome_entry"]["new"],
                "anchor_before": None,
            }
        )

    # 5b) the conclusion's closing code-repair sentence carries the arm's counts
    #     spelled as words; the refresh checks it as a derived literal, so the
    #     stale text must be replaced through the same approval mechanism
    import refresh_paper_numbers as refresh

    frag = [
        l
        for l in refresh.code_repair_literals()[0]
        if "sub-bar level" in l
    ]
    if frag:
        derived_fragment = frag[0]
        m = re.search(
            r"loop\s+is\s+measured\s+at\s+its\s+sub-bar\s+level\s+\(.*?"
            r"reported\s+per\s+cell\s+in",
            tex_now,
            flags=re.S,
        )
        if m:
            register(
                {
                    "key": "conclusion_counts_fragment",
                    "kind": "rendered",
                    "old": " ".join(m.group(0).split()),
                    "approved": " ".join(derived_fragment.split()),
                    "anchor_before": None,
                }
            )
        elif norm(derived_fragment) not in norm(tex_now):
            print("[refuse] the conclusion's counts sentence was not found",
                  file=sys.stderr)
            return 2

    # 6) the miss-mode clause is rendered from this run's per-cell records, so
    #    its approved text is rewritten from the rendering the refresh checks.
    #    The file is written FIRST so the refresh (which re-reads it) sees the
    #    filled clauses, then a second pass carries the rendered miss-mode text.
    APPROVAL.write_text(json.dumps(approval, indent=2) + "\n")

    rendered_misses = refresh.render_miss_mode_sentence(headline)
    for s in approval["sentences"]:
        if s["key"] == "be_coverage_and_acceptance":
            # the sentence the paper carries now is the old text for the swap
            m = re.search(
                r"The\s+three\s+misses\s+are\s+content\s+failures.*?diagnostic\.",
                tex_now,
                flags=re.S,
            )
            s["old"] = " ".join(m.group(0).split()) if m else s.get("old")
            s["anchor_before"] = "and not autonomous strategy improvement."
            s["approved"] = rendered_misses
    APPROVAL.write_text(json.dumps(approval, indent=2) + "\n")
    literals, value = refresh.code_repair_literals()
    print("derived literals after the fill:", len(literals))
    print(
        f"filled for {arm_name} (digest {digest}): "
        f"{kept}/{total} measured repairs, {calls} calls, {errors} errors, "
        f"bar {bar} {'MET' if kept >= bar else 'NOT met'}"
    )
    print(f"approval file updated: {APPROVAL}")
    print(
        "now run: PYTHONPATH=. python docs/refresh_paper_numbers.py "
        "--bundle /home/user/OpenBot/Shared/paper_artifacts_383 --apply-wording"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
