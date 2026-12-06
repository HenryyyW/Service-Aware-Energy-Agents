"""No-network regressions for the selectable two-model code-repair arm."""

import hashlib
import io
import json
import os
import urllib.request
from types import SimpleNamespace

import pytest

from experiments import run_code_repair as repair
from experiments.preflight_code_repair_lightning import (
    RecordingNimBackend,
    classify_coder_notes,
)
from src.agents.backend.api import ApiPromptCallable
from src.agents.backend.config import LLMConfig
from src.agents.llm_coder import LLMCoderAgent, create_coder_agent
from src.agents.roles import AgentState, PlannerOutput

LAGUNA = "poolside/laguna-xs-2.1"
LIGHTNING = "nvidia/nemotron-3.5-lightning-30b-a3b"
ARM_ENV_KEYS = (
    "CODE_REPAIR_MODEL",
    "CODE_REPAIR_MAX_TOKENS",
    "AGENT_BACKEND",
    "LLM_MODEL",
    "LLM_PROVIDER",
    "LLM_ENDPOINT",
    "LLM_MAX_TOKENS",
    "NVIDIA_API_KEY",
    "DASHSCOPE_API_KEY",
)


@pytest.fixture(autouse=True)
def restore_arm_environment():
    before = {key: os.environ.get(key) for key in ARM_ENV_KEYS}
    yield
    for key, value in before.items():
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value


def test_default_model_and_budget_stay_laguna_4096(monkeypatch):
    monkeypatch.delenv("CODE_REPAIR_MODEL", raising=False)
    monkeypatch.delenv("CODE_REPAIR_MAX_TOKENS", raising=False)
    assert repair._resolve_code_repair_settings() == (LAGUNA, 4096)


def test_lightning_model_and_budget_are_selectable(monkeypatch):
    monkeypatch.setenv("CODE_REPAIR_MODEL", LIGHTNING)
    monkeypatch.setenv("CODE_REPAIR_MAX_TOKENS", "32768")
    assert repair._resolve_code_repair_settings() == (LIGHTNING, 32768)


def test_unlisted_model_is_rejected(monkeypatch):
    monkeypatch.setenv("CODE_REPAIR_MODEL", "nvidia/unlisted-model")
    with pytest.raises(ValueError, match="CODE_REPAIR_MODEL"):
        repair._resolve_code_repair_settings()


@pytest.mark.parametrize("budget", ["0", "-1", "32769", "not-an-int"])
def test_invalid_completion_budget_is_rejected(monkeypatch, budget):
    monkeypatch.setenv("CODE_REPAIR_MAX_TOKENS", budget)
    with pytest.raises(ValueError, match="CODE_REPAIR_MAX_TOKENS"):
        repair._resolve_code_repair_settings()


def test_configure_arm_sets_model_budget_and_fixed_endpoint(monkeypatch, tmp_path):
    key_file = tmp_path / "nim-key"
    key_file.write_text("dummy-test-key")
    monkeypatch.setattr(repair, "NIM_MODEL", LIGHTNING)
    monkeypatch.setattr(repair, "NIM_MAX_TOKENS", 32768)
    monkeypatch.setattr(repair, "KEY_STORE", str(key_file))
    monkeypatch.setenv("DASHSCOPE_API_KEY", "must-be-removed")

    result = repair.configure_llm_arm()

    assert result["model"] == LIGHTNING
    assert result["max_tokens"] == 32768
    assert result["endpoint"] == repair.NIM_ENDPOINT
    assert repair.os.environ["AGENT_BACKEND"] == f"api:{LIGHTNING}"
    assert repair.os.environ["LLM_MAX_TOKENS"] == "32768"
    assert repair.os.environ["LLM_ENDPOINT"] == repair.NIM_ENDPOINT
    assert "DASHSCOPE_API_KEY" not in repair.os.environ


def test_explicit_nim_backend_receives_selected_budget(monkeypatch):
    monkeypatch.setattr(repair, "NIM_MODEL", LIGHTNING)
    monkeypatch.setattr(repair, "NIM_MAX_TOKENS", 32768)
    monkeypatch.setenv("NVIDIA_API_KEY", "dummy-test-key")

    backend = repair.build_nim_backend()

    assert backend.model == LIGHTNING
    assert backend.max_tokens == 32768
    assert backend.base_url == repair.NIM_ENDPOINT


def test_manifest_provenance_uses_actual_coder_and_prompt_hash(monkeypatch):
    monkeypatch.setattr(repair, "ARM", "llm")
    coder = SimpleNamespace(
        max_tokens=32768,
        prompt_hashes=["first-sha", "retry-sha"],
        _backend=SimpleNamespace(model=LIGHTNING, base_url=repair.NIM_ENDPOINT),
    )
    provenance = repair._llm_provenance(coder)
    assert provenance == {
        "model": LIGHTNING,
        "max_tokens": 32768,
        "endpoint": repair.NIM_ENDPOINT,
        "prompt_hash": "first-sha",
        "prompt_hashes": ["first-sha", "retry-sha"],
    }


def test_deterministic_manifest_provenance_does_not_claim_nim(monkeypatch):
    monkeypatch.setattr(repair, "ARM", "deterministic")
    provenance = repair._llm_provenance(SimpleNamespace())
    assert provenance["model"] is None
    assert provenance["max_tokens"] is None
    assert provenance["endpoint"] is None
    assert provenance["prompt_hash"] is None


def test_coder_default_budget_is_4096(monkeypatch):
    monkeypatch.delenv("LLM_MAX_TOKENS", raising=False)
    coder = LLMCoderAgent(preflight_probe=False)
    assert coder.max_tokens == 4096


def test_coder_budget_reaches_product_config():
    config = LLMConfig(max_tokens=4000)
    coder = LLMCoderAgent(llm_config=config, max_tokens=32768, preflight_probe=False)
    assert coder.max_tokens == 32768
    assert config.max_tokens == 32768


def test_explicit_llm_config_budget_is_preserved():
    config = LLMConfig(max_tokens=8192)
    coder = LLMCoderAgent(llm_config=config, preflight_probe=False)
    assert coder.max_tokens == 8192


def test_factory_propagates_budget():
    coder = create_coder_agent(
        {
            "use_llm_coder": True,
            "backend": lambda prompt: "unused",
            "preflight_probe": False,
            "max_tokens": 32768,
        }
    )
    assert coder.max_tokens == 32768


def test_coder_notes_and_prompt_hash_record_actual_prompt(monkeypatch):
    class FakeBackend:
        def __init__(self):
            self.prompt = None

        def __call__(self, prompt):
            self.prompt = prompt
            return "fake response"

    backend = FakeBackend()
    coder = LLMCoderAgent(backend=backend, max_tokens=32768, preflight_probe=False)
    monkeypatch.setattr(
        coder,
        "_parse_llm_response_function_replacement",
        lambda *args: (
            "def fixed():\n    return 2\n",
            "real diff",
            [{"function": "fixed", "change": "return 2"}],
            "function replacement (1 functions)",
        ),
    )
    plan = PlannerOutput(
        primary_issue="grid_import",
        root_cause_analysis="test",
        repair_strategy="enforce the limit",
        target_functions=["fixed"],
        success_criteria={"test": "pass"},
        risk_assessment="low",
    )
    state = AgentState(
        controller_code="def fixed():\n    return 1\n",
        controller_file="src/controllers/__init__.py",
    )

    output = coder.code(state, plan)

    assert "max_tokens=32768" in output.implementation_notes
    expected = hashlib.sha256(backend.prompt.encode("utf-8")).hexdigest()
    assert coder.prompt_hashes == [expected]


def test_preflight_response_metrics_and_reasoning_fallback():
    backend = RecordingNimBackend(model=LIGHTNING, api_key="dummy", max_tokens=32768)
    body = {
        "choices": [
            {
                "finish_reason": "length",
                "message": {"content": "", "reasoning_content": "reasoning text"},
            }
        ],
        "usage": {"completion_tokens": 32768},
    }

    assert backend._extract_and_record(body) == "reasoning text"
    assert backend._finish_reason == "length"
    assert backend._content_len == 0
    assert backend._reasoning_len == len("reasoning text")
    assert backend._reasoning_fallback is True
    assert backend._call_completion_tokens == 32768


def test_preflight_parser_classification():
    assert classify_coder_notes("LLM REAL-CODE PATH: function replacement", 1) == (
        "function replacement"
    )
    assert classify_coder_notes("LLM REAL-CODE PATH: unified diff applied", 1) == (
        "unified diff"
    )
    assert classify_coder_notes("LLM REAL-CODE PATH FAILED", 0) == (
        "unparsed/no change"
    )


def test_preflight_per_cell_call_ceiling(monkeypatch):
    monkeypatch.setattr(ApiPromptCallable, "__call__", lambda self, prompt: "ok")
    backend = RecordingNimBackend(model=LIGHTNING, api_key="dummy")
    backend("probe")
    backend("repair prompt")
    assert len(backend.preflight_calls) == 2
    with pytest.raises(RuntimeError, match="call ceiling"):
        backend("must not run")


def test_http_status_is_recorded_without_changing_response(monkeypatch):
    body = {
        "choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}],
        "usage": {},
    }

    class Response:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return io.BytesIO(json.dumps(body).encode()).read()

    monkeypatch.setattr(urllib.request, "urlopen", lambda *args, **kwargs: Response())
    backend = ApiPromptCallable(model=LIGHTNING, api_key="dummy", max_tokens=32768)
    assert backend("probe") == "ok"
    assert backend.last_http_status == 200
