"""Default six-template prompts stay compact; full server validation remains authoritative."""

import asyncio
import copy
import json
from pathlib import Path

import httpx
import pytest

from app.config import Settings
from app.errors import ApiError
from app.models.analysis import Analysis
from app.providers.chat_completions import ChatCompletionsProvider
from app.providers.mock import MockProvider
from app.providers.validation import candidates
from app.services.templates import FIELD_KEYS, load_templates

ROOT = Path(__file__).resolve().parents[2]
CONTEXT_ERROR = "the prompt is longer than the context length currently available to the model"


@pytest.fixture
def inputs():
    templates = load_templates(ROOT / "templates")
    task = {
        **json.loads((ROOT / "examples/campus-event-complete.json").read_text(encoding="utf-8")),
        "style": None,
        "fields": dict.fromkeys(FIELD_KEYS, ""),
        "userEditedFields": [],
    }
    settings = Settings(
        _env_file=None, app_env="test", llm_mode="real", llm_local_structured=True,
        llm_base_url="http://127.0.0.1:11434/v1", llm_api_key="secret-test-only", llm_model="local",
        llm_max_retries=0,
    )
    mock = Settings(_env_file=None, app_env="test", llm_mode="mock")
    result = asyncio.run(MockProvider().analyze(task, templates, None, mock))
    return task, templates, settings, result


def analyze(inputs, handler, selected=None):
    task, templates, settings, _ = inputs
    return asyncio.run(ChatCompletionsProvider(httpx.MockTransport(handler)).analyze(
        task, templates, selected, settings,
    ))


def envelope(result):
    return {"choices": [{"finish_reason": "stop", "message": {"content": json.dumps(result, ensure_ascii=False)}}]}


def test_default_unselected_prompt_keeps_all_six_candidates_without_visual_payload(inputs):
    task, templates, _, result = inputs
    before = copy.deepcopy(templates)
    allowed = {item["id"] for item in candidates(task, templates)}
    assert len(allowed) == 6

    def bounded_upstream(request):
        body = json.loads(request.content)
        prompt = json.loads(body["messages"][1]["content"])
        # Byte-based regression fixture, not a claim about a particular model's token limit.
        if len(body["messages"][1]["content"].encode("utf-8")) > 7000:
            return httpx.Response(400, json={"error": {"message": CONTEXT_ERROR}})
        assert prompt["rawText"] == task["rawText"]
        assert prompt["selectedTemplate"] is None
        assert {item["id"] for item in prompt["candidateTemplates"]} == allowed
        assert body["response_format"]["json_schema"]["schema"] == Analysis.model_json_schema(by_alias=True)
        for item in prompt["candidateTemplates"]:
            assert set(item) == {"id", "scenario", "style", "fields"}
            for spec in item["fields"].values():
                assert set(spec) == {"label", "question", "required", "requiredFor", "maxChars"}
        return httpx.Response(200, json=envelope(result))

    assert analyze(inputs, bounded_upstream)["fields"] == result["fields"]
    assert templates == before


def test_selected_old_template_keeps_its_own_constraints(inputs):
    _, templates, _, result = inputs
    selected = next(item for item in templates if item["id"] == "poster-fresh-v1")
    before = copy.deepcopy(selected)

    def handler(request):
        prompt = json.loads(json.loads(request.content)["messages"][1]["content"])
        assert prompt["selectedTemplate"]["id"] == selected["id"]
        assert "poster-fresh-v2" in {item["id"] for item in prompt["candidateTemplates"]}
        assert "canvas" not in prompt["selectedTemplate"]
        for key, spec in prompt["selectedTemplate"]["fields"].items():
            assert spec["maxChars"] == selected["fields"][key]["maxChars"]
            assert spec["requiredFor"] == selected["fields"][key]["requiredFor"]
        return httpx.Response(200, json=envelope(result))

    assert analyze(inputs, handler, selected)["fields"] == result["fields"]
    assert selected == before


def test_compact_prompt_still_enforces_full_selected_template_capacity(inputs):
    selected = copy.deepcopy(next(item for item in inputs[1] if item["id"] == "poster-fresh-v1"))
    selected["fields"]["body"]["maxChars"] = len(inputs[3]["fields"]["body"]) - 1
    with pytest.raises(ApiError) as caught:
        analyze(inputs, lambda request: httpx.Response(200, json=envelope(inputs[3])), selected)
    assert caught.value.code == "TEXT_OVERFLOW"


@pytest.mark.parametrize("body", [{"error": {"message": CONTEXT_ERROR}}, {"error": CONTEXT_ERROR}])
def test_context_rejection_has_safe_specific_message_and_no_retry(inputs, body):
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(400, json=body)

    with pytest.raises(ApiError) as caught:
        analyze(inputs, handler)
    assert caught.value.code == "MODEL_UNAVAILABLE"
    assert "上下文容量不足" in caught.value.message
    assert "草稿已保留" in caught.value.message
    assert "secret-test-only" not in caught.value.message
    assert "currently available" not in caught.value.message
    assert len(calls) == 1


@pytest.mark.parametrize("status, body", [
    (401, {"error": CONTEXT_ERROR}), (403, {"error": CONTEXT_ERROR}),
    (400, {"error": "secret-test-only: different bad request"}),
    (400, {"error": None}), (400, [CONTEXT_ERROR]),
])
def test_other_rejections_keep_generic_nonleaking_message(inputs, status, body):
    with pytest.raises(ApiError) as caught:
        analyze(inputs, lambda request: httpx.Response(status, json=body))
    assert "真实模型服务拒绝请求" in caught.value.message
    assert "secret-test-only" not in caught.value.message
