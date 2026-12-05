# Lightning arm: run preparation (nothing started, waiting for the Project Partner's GO)

Branch `chore/code-repair-lightning-run` @ `94bc419` (not pushed), which is the
re-measurement branch `fbc9f0d` (headline, results document, approved paper
wording) plus the cherry-pick of Backend A's plumbing
`8594a207481b108030c51e968225b4bdf5885cc7` as `5d4a881`. Working tree clean.

## What the cherry-pick changed (and what it did not)

`git diff 8c00c34 HEAD -- experiments/run_code_repair.py` is exactly A's commit:
the model/budget selection (`CODE_REPAIR_MODEL` restricted to the two-model NIM
allowlist, `CODE_REPAIR_MAX_TOKENS` bounded 1..32768, defaults laguna/4096), the
spend guard's endpoint check, and additive per-cell provenance (model,
max_tokens, endpoint, prompt hashes). The task list, the detectors, the
contract, the keep rule, the iteration budget and the loop wiring are
byte-identical to the commit that produced the laguna run (`8c00c34`), verified
by:

* `experiments/code_repair_selfcheck.py` -> "tasks: 10, needing review: 0"
* `experiments/run_code_repair.py --list` -> the same 10 tasks
* `git diff 8c00c34 HEAD -- experiments/code_repair_tasks.py
  experiments/code_repair_detectors.py docs/reviewer_response/code_repair_contract.md`
  -> empty
* `pytest -q tests/test_code_repair_lightning_arm.py tests/test_llm_spend_guard.py
  tests/test_agent_repair.py tests/test_agent_repair_verification.py` -> 48 passed

Settings resolution with no calls made:
`CODE_REPAIR_ARM=llm CODE_REPAIR_MODEL=nvidia/nemotron-3.5-lightning-30b-a3b
CODE_REPAIR_MAX_TOKENS=32768` -> `nvidia/nemotron-3.5-lightning-30b-a3b`,
`max_tokens 32768`, endpoint `https://integrate.api.nvidia.com/v1`, and the
product-path backend builds with a key set (the path the laguna run took; its
manifests record `wiring_workaround: None`).

## Launch command (for the GO, not executed)

```
cd /home/user/OpenBot/Shared/clver-codefix
git checkout chore/code-repair-lightning-run        # @ 94bc419
CODE_REPAIR_ARM=llm \
CODE_REPAIR_MODEL=nvidia/nemotron-3.5-lightning-30b-a3b \
CODE_REPAIR_MAX_TOKENS=32768 \
LLM_TIMEOUT_S=300 \
SAEA_NIM_KEY_FILE=/home/user/.config/OpenBot/agent-api-keys/.vault/agent-e3376cea-e4d7-4432-a6bf-42674b3a17f3/LLM_API_KEY \
PYTHONPATH=. python -m experiments.run_code_repair --all --iterations 5
```

Envelope: 10 tasks x <= 5 iterations, the same nine measured defects and the
same negative control, driver criteria (a)-(f) unchanged, arms unpooled.

Guard's expected output: `[spend-guard] authorized model configured (NIM
two-model allowlist)` (verified by importing the runner with the lightning env
and calling `enforce_authorized_llm(intended=NIM_MODEL, endpoint=NIM_ENDPOINT)`).
Anything else aborts before a call.

## The one envelope difference to decide (Project Partner)

The product path's per-call HTTP timeout defaults to **240 s**
(`src/agents/backend/api.py` `DEFAULT_TIMEOUT_S`, overridable by `LLM_TIMEOUT_S`);
the lightning pre-registration says 300 s. The preflight's slowest conversion
took 129.1 s, so both fit, but the launch command above sets
`LLM_TIMEOUT_S=300` to match the pre-registered envelope. The alternative is to
leave the 240 s default (byte-identical behaviour to the laguna run) and accept
that a slower call is recorded as one backend error in that cell. No code change
is needed either way.

## After the run (already prepared)

1. Copy the durable per-cell record to
   `/home/user/OpenBot/Shared/p2_code_repair_2026-12-05/lightning/`.
2. Regenerate the headline with both arms unpooled
   (`code_repair_analysis.py --matrix experiments/m2b_code_repair`), which then
   carries the lightning arm beside the laguna arm.
3. Apply the pre-approved post-lightning wording only through
   `refresh_paper_numbers.py --apply-wording`
   (`docs/reviewer_response/code_repair_lightning_wording_draft.md`), then
   re-run the refresh check and require 0 mismatches.