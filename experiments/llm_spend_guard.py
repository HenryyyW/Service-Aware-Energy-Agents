"""Paid-LLM spend guard: no hosted-vendor call without an explicit opt-in.

Why this exists
---------------
On 2026-11-08 the project's M2a experiment arms spent 754 calls
(qwen3-coder-flash 693, kimi-k2.7-code 56) on the Alibaba/DashScope account.
The authorization of record is an exact two-model allowlist on NVIDIA NIM;
the DashScope spend was outside it, and part of it ran on an exhausted free
quota. The root cause was silent defaults: LLM_PROVIDER defaults to
"dashscope", LLM_MODEL to "kimi-k2.7-code" and the API base URL to the
DashScope endpoint, so any runner started without explicit environment
variables spent on a paid vendor by default.

The guard
---------
Runners call enforce_authorized_llm() before any LLM setup. A run may
proceed when either
  * the configured/intended model is one of the two authorized free-tier
    models on NVIDIA NIM, or
  * the endpoint is a paid hosted vendor AND the operator opted in with
    SAEA_ALLOW_DASHSCOPE=1 (the deliberate path the sanctioned comparison
    arms use).
Anything else aborts loudly instead of silently spending.

This file is intentionally dependency-free so any runner can import it.
"""

from __future__ import annotations

import os
import sys

# Hosts whose calls spend money on a hosted vendor account.
PAID_VENDOR_HOSTS = (
    "maas.aliyuncs.com",
    "dashscope.aliyuncs.com",
    "dashscope-intl.aliyuncs.com",
)

# Providers that are NOT a paid hosted-vendor account.
_NON_VENDOR_PROVIDERS = ("nvidia", "openai", "anthropic", "ollama", "fallback")

# Exact free-tier NIM models authorized for the code-repair arms. Keep this an
# allowlist, not a vendor-prefix check: an arbitrary ``nvidia/...`` model must
# not silently become authorized merely because it shares the endpoint.
AUTHORIZED_NIM_MODELS = (
    "poolside/laguna-xs-2.1",
    "nvidia/nemotron-3.5-lightning-30b-a3b",
)
AUTHORIZED_NIM_ENDPOINT = "https://integrate.api.nvidia.com/v1"

OPT_IN_ENV = "SAEA_ALLOW_DASHSCOPE"

_POLICY_MESSAGE = (
    "LLM spend guard: this run would call a paid hosted vendor "
    "(DashScope/Alibaba), which is outside the authorization of record "
    "(the two-model NVIDIA NIM allowlist). Point LLM_BASE_URL / "
    "LLM_PROVIDER at the authorized endpoint, or set "
    "SAEA_ALLOW_DASHSCOPE=1 to opt in deliberately (the sanctioned "
    "comparison arms use that). Refusing to spend without an explicit "
    "opt-in - see docs/incident_2026-11-08_dashscope_spend.md."
)


def _host_from_url(base: str) -> str:
    if "://" in base:
        base = base.split("://", 1)[1]
    return base.split("/", 1)[0].lower()


def _endpoint_host() -> str:
    return _host_from_url(os.getenv("LLM_BASE_URL", ""))


def is_paid_vendor_endpoint() -> bool:
    backend = os.getenv("AGENT_BACKEND", "")
    if backend and not backend.startswith("api:"):
        # An explicit non-api backend (ollama:, fallback:, ...) is not a
        # hosted-vendor call at all, whatever the provider default says.
        return False
    base = os.getenv("LLM_BASE_URL", "")
    if base:
        host = _endpoint_host()
        return any(host == h or host.endswith("." + h) for h in PAID_VENDOR_HOSTS)
    # No explicit base URL: the config default resolves to the paid vendor,
    # so only an explicitly non-vendor provider avoids the paid path.
    provider = os.getenv("LLM_PROVIDER", "dashscope").lower()
    return provider not in _NON_VENDOR_PROVIDERS


def opted_in() -> bool:
    return os.getenv(OPT_IN_ENV, "").strip().lower() in ("1", "true", "yes")


def _configured_model() -> str:
    return os.getenv("AGENT_BACKEND", "") or os.getenv("LLM_MODEL", "")


def _is_authorized_model(model: str) -> bool:
    name = (model or "").strip().lower()
    if name.startswith("api:"):
        name = name.split(":", 1)[1]
    return name in AUTHORIZED_NIM_MODELS


def _is_authorized_nim_endpoint(endpoint: str) -> bool:
    expected = _host_from_url(AUTHORIZED_NIM_ENDPOINT)
    return _host_from_url(endpoint) == expected


def enforce_authorized_llm(
    intended: str | None = None,
    hosted_call_expected: bool = True,
    endpoint: str | None = None,
) -> str:
    """Abort the process when a paid-vendor call would happen without opt-in.

    `intended` is the model a runner is hard-wired to use (e.g. the NIM model
    constant), so a runner that already enforces the authorization itself
    never trips the guard. `endpoint` optionally names that runner's fixed
    endpoint and must then be the authorized NIM host.
    `hosted_call_expected=False` marks a run that will not call a hosted LLM at
    all (e.g. --controller rule_based) - the guard then reports and steps aside.
    Returns a one-line status when the run may go."""
    if not hosted_call_expected:
        return "[spend-guard] no hosted LLM call in this run (skipped)"
    model = intended if intended is not None else _configured_model()
    if _is_authorized_model(model):
        if endpoint is not None and not _is_authorized_nim_endpoint(endpoint):
            raise SystemExit(
                "LLM spend guard: the two-model allowlist is valid only on "
                f"{AUTHORIZED_NIM_ENDPOINT}; refusing endpoint {endpoint!r}."
            )
        return "[spend-guard] authorized model configured (NIM two-model allowlist)"
    if is_paid_vendor_endpoint() and not opted_in():
        raise SystemExit(_POLICY_MESSAGE)
    if is_paid_vendor_endpoint():
        return f"[spend-guard] paid vendor endpoint, opted in via {OPT_IN_ENV}=1"
    return "[spend-guard] endpoint not a paid hosted vendor"


if __name__ == "__main__":  # manual check: python3 experiments/llm_spend_guard.py
    try:
        print(enforce_authorized_llm())
    except SystemExit as exc:
        print(exc, file=sys.stderr)
        raise
