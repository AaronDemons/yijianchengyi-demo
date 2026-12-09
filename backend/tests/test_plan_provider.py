"""Provider tests use synthetic data and never call a model."""

import asyncio
import copy
import json

import httpx
import pytest

from app.config import Settings
from app.errors import ApiError
from app.providers.plan import RealPlanProvider


@pytest.fixture
def settings():
    return Settings(
        _env_file=None,
        llm_mode="real",
        llm_local_structured=True,
        llm_base_url="http://127.0.0.1:11434/v1",
        llm_api_key="test",
        llm_model="test-model",
        llm_plan_timeout_seconds=120,
    )


@pytest.fixture
def plan_input():
    return {
        "rawText": "标题：科学讲座。时间：周六14:00。地点：图书馆。主办方：阅读社。正文：欢迎参加。",
        "scenario": "poster",
        "style": "fresh",
        "pageCount": 6,
        "candidateTemplates": [
            {
                "id": "poster-fresh-v1",
                "scenario": "poster",
                "style": "fresh",
                "titleMaxChars": 24,
                "bodyMaxChars": 160,
            }
        ],
        "outline": [],
    }


@pytest.fixture
def result():
    return {
        "plan": {
            "title": "科学讲座",
            "theme": {"scenario": "poster", "style": "fresh"},
            "pages": [
                {
                    "index": i,
                    "kind": "cover" if i == 0 else "closing" if i == 5 else "content",
                    "title": "科学讲座",
                    "body": "欢迎参加。",
                    "templateId": "poster-fresh-v1",
                }
                for i in range(6)
            ],
            "facts": [
                {"id": "time", "kind": "time", "value": "周六14:00"},
                {"id": "location", "kind": "location", "value": "图书馆"},
                {"id": "organizer", "kind": "person", "value": "阅读社"},
            ],
            "warnings": [],
        },
        "missing": [],
        "questions": [],
    }


def invoke(plan_input, settings, handler):
    return asyncio.run(
        RealPlanProvider(httpx.MockTransport(handler)).generate(plan_input, settings)
    )


def envelope(value, finish="stop"):
    return {
        "choices": [
            {"finish_reason": finish, "message": {"content": json.dumps(value, ensure_ascii=False)}}
        ]
    }


def test_six_page_request_uses_schema_and_independent_budget(plan_input, result, settings):
    calls = []

    def handler(req):
        calls.append(json.loads(req.content))
        return httpx.Response(200, json=envelope(result))

    assert invoke(plan_input, settings, handler) == result
    assert len(calls) == 1
    assert calls[0]["max_tokens"] == 4096
    assert calls[0]["reasoning_effort"] == "none"
    assert calls[0]["response_format"]["type"] == "json_schema"


@pytest.mark.parametrize(
    "mutation",
    [
        "count",
        "index",
        "template",
        "overflow",
        "invented_fact",
        "extra",
        "empty_body",
        "invented_activity",
        "markup",
    ],
)
def test_invalid_output_fails_closed(plan_input, result, settings, mutation):
    value = copy.deepcopy(result)
    if mutation == "count":
        value["plan"]["pages"].pop()
    if mutation == "index":
        value["plan"]["pages"][1]["index"] = 5
    if mutation == "template":
        value["plan"]["pages"][0]["templateId"] = "other"
    if mutation == "overflow":
        value["plan"]["pages"][1]["body"] = "字" * 161
    if mutation == "invented_fact":
        value["plan"]["facts"].append({"id": "cost", "kind": "amount", "value": "99元"})
    if mutation == "extra":
        value["plan"]["html"] = "<div>"
    if mutation == "empty_body":
        value["plan"]["pages"][1]["body"] = ""
    if mutation == "invented_activity":
        value["plan"]["pages"][1]["body"] = "包括科学实验和科技制作比赛。"
    if mutation == "markup":
        value["plan"]["pages"][1]["title"] = "<script>标题</script>"
    with pytest.raises(ApiError) as exc:
        invoke(plan_input, settings, lambda _: httpx.Response(200, json=envelope(value)))
    assert exc.value.code == "PLAN_GENERATION_FAILED"


def test_unambiguous_labeled_fact_is_restored_from_original(plan_input, result, settings):
    result["plan"]["facts"][-1] = {"id": "f003", "kind": "contact", "value": "阅读社"}
    result["missing"] = ["time", "location", "organizer"]
    output = invoke(plan_input, settings, lambda _: httpx.Response(200, json=envelope(result)))
    assert output["missing"] == []
    assert {"id": "organizer", "kind": "person", "value": "阅读社"} in output["plan"]["facts"]
    assert not any(fact["kind"] == "contact" for fact in output["plan"]["facts"])


def test_conflicting_labeled_facts_do_not_choose_one(plan_input, result, settings):
    plan_input["rawText"] += "时间：周日15:00。"
    with pytest.raises(ApiError) as exc:
        invoke(plan_input, settings, lambda _: httpx.Response(200, json=envelope(result)))
    assert exc.value.code == "PLAN_GENERATION_FAILED"


def test_explicit_outline_is_not_silently_dropped(plan_input, result, settings):
    plan_input["outline"] = [{"title": "科学讲座", "body": "欢迎参加。"} for _ in range(6)]
    output = invoke(plan_input, settings, lambda _: httpx.Response(200, json=envelope(result)))
    assert len(output["plan"]["pages"]) == 6
    result["plan"]["pages"][2]["title"] = "其他主题"
    with pytest.raises(ApiError):
        invoke(plan_input, settings, lambda _: httpx.Response(200, json=envelope(result)))


def test_missing_time_is_returned_for_service(plan_input, result, settings):
    plan_input["rawText"] = plan_input["rawText"].replace("时间：周六14:00。", "")
    result["plan"]["facts"] = [fact for fact in result["plan"]["facts"] if fact["id"] != "time"]
    result["missing"] = ["time"]
    result["questions"] = [{"field": "time", "question": "活动时间是什么？"}]
    assert invoke(plan_input, settings, lambda _: httpx.Response(200, json=envelope(result)))[
        "missing"
    ] == ["time"]


def test_duplicate_missing_fields_are_deduplicated(plan_input, result, settings):
    plan_input["rawText"] = plan_input["rawText"].replace("时间：周六14:00。", "")
    result["plan"]["facts"] = []
    result["missing"] = ["time", "location", "organizer", "organizer"]
    result["questions"] = [{"field": "time", "question": "活动时间是什么？"}]
    out = invoke(plan_input, settings, lambda _: httpx.Response(200, json=envelope(result)))
    assert out["missing"] == ["time"]
    assert {fact["id"] for fact in out["plan"]["facts"]} == {"location", "organizer"}


@pytest.mark.parametrize(
    "response",
    [
        {"choices": [{"finish_reason": "length", "message": {"content": "{}"}}]},
        {"choices": [{"finish_reason": "stop", "message": {"content": "{"}}]},
        {"choices": [{"message": {"content": "{}"}}]},
    ],
)
def test_truncated_invalid_or_missing_finish_reason(plan_input, settings, response):
    with pytest.raises(ApiError) as exc:
        invoke(plan_input, settings, lambda _: httpx.Response(200, json=response))
    assert exc.value.code == "PLAN_GENERATION_FAILED"


def test_timeout_is_bounded_and_does_not_fallback(plan_input, settings):
    calls = []

    def handler(req):
        calls.append(1)
        raise httpx.ReadTimeout("timeout", request=req)

    with pytest.raises(ApiError) as exc:
        invoke(plan_input, settings, handler)
    assert exc.value.code == "PLAN_GENERATION_FAILED"
    assert len(calls) == 1


def test_disconnect_is_reported_without_fallback(plan_input, settings):
    def handler(req):
        raise httpx.ConnectError("offline", request=req)

    with pytest.raises(ApiError) as exc:
        invoke(plan_input, settings, handler)
    assert exc.value.code == "PLAN_GENERATION_FAILED"


def test_retry_budget_is_separate_and_bounded(plan_input, settings):
    retry_settings = settings.model_copy(update={"llm_plan_max_retries": 1})
    calls = []

    def handler(req):
        calls.append(1)
        return httpx.Response(503)

    with pytest.raises(ApiError) as exc:
        invoke(plan_input, retry_settings, handler)
    assert exc.value.code == "PLAN_GENERATION_FAILED"
    assert len(calls) == 2
