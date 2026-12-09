"""Deck plan validation, confirmation snapshots and revision semantics."""

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.errors import ApiError
from app.main import create_app
from app.services import plans

COMPLETE = (
    "标题：秋日读书会。时间：2026年11月7日14:00。地点：图书馆一楼交流区。"
    "主办方：校园阅读社。正文：带上一本喜欢的书。分享你的阅读故事。"
    "活动包括自由阅读。好书交换。作者分享。"
)
MISSING = "标题：秋日读书会。正文：带上一本喜欢的书。分享你的阅读故事。"


@pytest.fixture
def client(tmp_path):
    app = create_app(Settings(_env_file=None, app_env="test", llm_mode="mock",
                              data_dir=tmp_path / "data", database_path=tmp_path / "app.db"))
    with TestClient(app) as client:
        assert client.post("/api/session").status_code == 200
        yield client


def create(client, raw_text=COMPLETE, page_count=6):
    response = client.post("/api/v2/plans", json={
        "rawText": raw_text, "scenario": "poster", "style": "fresh", "pageCount": page_count,
    })
    assert response.status_code == 201, response.text
    return response.json()


def generate(client, plan, revision=None):
    return client.post(
        f"/api/v2/plans/{plan['id']}/generate",
        json={"expectedRevision": revision or plan["revision"]},
    )


def test_create_plan_starts_as_draft(client):
    plan = create(client)
    assert plan["revision"] == 1 and plan["status"] == "draft"
    assert plan["pageCount"] == 6 and plan["plan"] is None
    assert plan["confirmedRevision"] is None


def test_generate_complete_document_needs_confirmation(client):
    plan = create(client)
    response = generate(client, plan)
    assert response.status_code == 200, response.text
    generated = response.json()
    assert generated["status"] == "needs_confirmation"
    assert generated["revision"] == 2
    assert generated["analysisMode"] == "mock"
    pages = generated["plan"]["pages"]
    assert [page["index"] for page in pages] == list(range(6))
    assert pages[0]["kind"] == "cover" and pages[-1]["kind"] == "closing"
    assert {fact["id"] for fact in generated["plan"]["facts"]} == {
        "time", "location", "organizer",
    }


def test_generate_missing_facts_needs_input(client):
    plan = create(client, raw_text=MISSING)
    response = generate(client, plan)
    assert response.status_code == 200, response.text
    generated = response.json()
    assert generated["status"] == "needs_input"
    assert generated["plan"]["warnings"]
    confirm = client.post(f"/api/v2/plans/{plan['id']}/confirm", json={
        "expectedRevision": generated["revision"], "confirmedFactIds": [],
    })
    assert confirm.status_code == 409
    assert confirm.json()["error"]["code"] == "PLAN_NOT_READY"


def test_confirm_all_facts_and_read_snapshot(client):
    plan = create(client)
    generated = generate(client, plan).json()
    fact_ids = [fact["id"] for fact in generated["plan"]["facts"]]
    confirmed = client.post(f"/api/v2/plans/{plan['id']}/confirm", json={
        "expectedRevision": generated["revision"], "confirmedFactIds": fact_ids,
    })
    assert confirmed.status_code == 200, confirmed.text
    body = confirmed.json()
    assert body["status"] == "confirmed"
    assert body["confirmedRevision"] == body["revision"]

    snapshot = client.get(f"/api/v2/plans/{plan['id']}/snapshot")
    assert snapshot.status_code == 200, snapshot.text
    assert snapshot.json()["revision"] == body["confirmedRevision"]
    assert snapshot.json()["snapshot"]["pages"][0]["index"] == 0


def test_confirm_requires_every_fact(client):
    plan = create(client)
    generated = generate(client, plan).json()
    response = client.post(f"/api/v2/plans/{plan['id']}/confirm", json={
        "expectedRevision": generated["revision"], "confirmedFactIds": ["time"],
    })
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "FACT_MISSING"


def test_patch_invalidates_confirmation(client):
    plan = create(client)
    generated = generate(client, plan).json()
    fact_ids = [fact["id"] for fact in generated["plan"]["facts"]]
    assert client.post(f"/api/v2/plans/{plan['id']}/confirm", json={
        "expectedRevision": generated["revision"], "confirmedFactIds": fact_ids,
    }).status_code == 200

    outline = [{"title": f"第 {index + 1} 页", "body": ""} for index in range(6)]
    patched = client.patch(f"/api/v2/plans/{plan['id']}", json={
        "expectedRevision": generated["revision"], "outline": outline,
    })
    assert patched.status_code == 200, patched.text
    body = patched.json()
    assert body["status"] == "draft" and body["plan"] is None
    assert body["confirmedRevision"] is None

    snapshot = client.get(f"/api/v2/plans/{plan['id']}/snapshot")
    assert snapshot.status_code == 409
    assert snapshot.json()["error"]["code"] == "CONFIRMATION_STALE"


def test_stale_revision_is_rejected(client):
    plan = create(client)
    assert generate(client, plan).status_code == 200
    response = generate(client, plan, revision=1)
    assert response.status_code == 409
    error = response.json()["error"]
    assert error["code"] == "PLAN_REVISION_CONFLICT"
    assert error["details"]["currentRevision"] == 2


def test_plan_is_isolated_between_sessions(client):
    plan = create(client)
    client.cookies.clear()
    assert client.post("/api/session").status_code == 200
    assert client.get(f"/api/v2/plans/{plan['id']}").status_code == 404


def test_outline_overflow_is_rejected(client):
    plan = create(client)
    outline = [{"title": f"第 {index + 1} 页", "body": ""} for index in range(6)]
    outline[1]["body"] = "长" * 300
    patched = client.patch(f"/api/v2/plans/{plan['id']}", json={
        "expectedRevision": plan["revision"], "outline": outline,
    })
    assert patched.status_code == 200, patched.text
    response = generate(client, patched.json())
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "PLAN_INVALID"


def test_wizard_entry_is_registered(client):
    assert any(getattr(route, "path", "") == "/wizard" for route in client.app.routes)


def test_page_count_change_clears_outline_and_regenerates(client):
    plan = create(client)
    generated = generate(client, plan).json()
    patched = client.patch(f"/api/v2/plans/{plan['id']}", json={
        "expectedRevision": generated["revision"], "pageCount": 4,
    })
    assert patched.status_code == 200, patched.text
    assert patched.json()["outline"] == []
    regenerated = generate(client, patched.json())
    assert regenerated.status_code == 200, regenerated.text
    assert len(regenerated.json()["plan"]["pages"]) == 4


def test_real_mode_fails_explicitly(client, monkeypatch):
    plan = create(client)
    monkeypatch.setattr(plans, "_mode", lambda service: "real")
    response = generate(client, plan)
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "PLAN_GENERATION_FAILED"
    assert client.get(f"/api/v2/plans/{plan['id']}").json()["plan"] is None


def test_wizard_deep_link_is_registered(client):
    paths = {getattr(route, "path", "") for route in client.app.routes}
    assert "/wizard" in paths and "/wizard/{frontend_path}" in paths


def test_page_limit_is_ten(client):
    response = client.post("/api/v2/plans", json={
        "rawText": COMPLETE, "scenario": "poster", "style": "fresh", "pageCount": 11,
    })
    assert response.status_code == 422


def test_patch_raw_text_clears_plan_and_outline(client):
    plan = create(client)
    generated = generate(client, plan).json()
    patched = client.patch(f"/api/v2/plans/{plan['id']}", json={
        "expectedRevision": generated["revision"],
        "rawText": "标题：新主题。时间：周日。地点：礼堂。主办方：社团。正文：新内容。",
    })
    assert patched.status_code == 200, patched.text
    body = patched.json()
    assert body["rawText"].startswith("标题：新主题")
    assert body["status"] == "draft"
    assert body["plan"] is None and body["outline"] == []


def test_empty_content_pages_need_input(client):
    plan = create(
        client,
        raw_text="标题：秋日读书会。时间：周六。地点：图书馆。主办方：阅读社。正文：欢迎参加。",
    )
    response = generate(client, plan)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "needs_input"
    assert "body" in body["missing"]
    assert any(question["field"] == "body" for question in body["questions"])


def test_generate_rechecks_revision_after_building(client, monkeypatch):
    plan = create(client)
    original = plans._build_mock_plan
    studio = client.app.state.studio

    def racing(service, row):
        with studio.db.transaction() as connection:
            connection.execute(
                "UPDATE plans SET revision=revision+1 WHERE id=?", (row["id"],)
            )
        return original(service, row)

    monkeypatch.setattr(plans, "_build_mock_plan", racing)
    response = generate(client, plan)
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "PLAN_REVISION_CONFLICT"


ARTICLE = (
    "标题：秋日读书会。时间：周六。地点：图书馆。主办方：阅读社。"
    "正文：欢迎参加。分享阅读。好书交换。作者分享。自由讨论。结束。"
)


def real_result(page_count=6):
    bodies = ["欢迎参加。", "分享阅读。", "好书交换。", "作者分享。", "自由讨论。", "结束。"]
    pages = []
    for index in range(page_count):
        kind = "cover" if index == 0 else "closing" if index == page_count - 1 else "content"
        pages.append({
            "index": index, "kind": kind, "title": f"第 {index + 1} 页",
            "body": bodies[index], "templateId": "article-image-modern-v2",
        })
    return {
        "plan": {
            "title": "秋日读书会",
            "theme": {"scenario": "article_image", "style": "modern"},
            "pages": pages,
            "facts": [
                {"id": "time", "kind": "time", "value": "周六"},
                {"id": "location", "kind": "location", "value": "图书馆"},
                {"id": "organizer", "kind": "person", "value": "阅读社"},
            ],
            "warnings": [],
        },
        "missing": [],
        "questions": [],
    }


class FakePlanProvider:
    def __init__(self, result=None, error=None):
        self.result = result
        self.error = error
        self.calls = []

    async def generate(self, data, settings):
        self.calls.append(data)
        if self.error is not None:
            raise self.error
        return self.result


def test_article_image_deck_defaults_to_modern_v2(client):
    plan = client.post("/api/v2/plans", json={
        "rawText": ARTICLE, "scenario": "article_image", "pageCount": 6,
    }).json()
    assert plan["style"] == "modern"
    response = generate(client, plan)
    assert response.status_code == 200, response.text
    generated = response.json()
    assert generated["status"] == "needs_confirmation"
    assert {page["templateId"] for page in generated["plan"]["pages"]} == {
        "article-image-modern-v2",
    }


def test_real_mode_calls_plan_provider(client, monkeypatch):
    plan = client.post("/api/v2/plans", json={
        "rawText": ARTICLE, "scenario": "article_image", "pageCount": 6,
    }).json()
    fake = FakePlanProvider(result=real_result())
    monkeypatch.setattr(plans, "RealPlanProvider", lambda: fake)
    monkeypatch.setattr(plans, "_mode", lambda service: "real")
    response = generate(client, plan)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["analysisMode"] == "real"
    assert body["status"] == "needs_confirmation"
    call = fake.calls[0]
    assert call["style"] == "modern" and call["pageCount"] == 6
    assert [item["id"] for item in call["candidateTemplates"]] == [
        "article-image-modern-v2",
    ]


def test_real_mode_provider_error_is_explicit(client, monkeypatch):
    plan = client.post("/api/v2/plans", json={
        "rawText": ARTICLE, "scenario": "article_image", "pageCount": 6,
    }).json()
    fake = FakePlanProvider(error=ApiError(503, "PLAN_GENERATION_FAILED", "模型不可用"))
    monkeypatch.setattr(plans, "RealPlanProvider", lambda: fake)
    monkeypatch.setattr(plans, "_mode", lambda service: "real")
    response = generate(client, plan)
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "PLAN_GENERATION_FAILED"
    assert client.get(f"/api/v2/plans/{plan['id']}").json()["plan"] is None
