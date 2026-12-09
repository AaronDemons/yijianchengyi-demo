"""Role D: confirmed plan -> project pages (idempotent) -> renders -> image PPTX / PDF.

Rendering is replaced by a fixed-size PNG whose colour depends on the page title,
so PPTX slide order can be checked without Chromium.
"""

import hashlib
import io
import time
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageChops, ImageStat
from pptx import Presentation

import app.rendering.renderer as renderer
from app.config import Settings
from app.main import create_app

RAW = "标题：秋日读书会。时间：2026年11月7日14:00。地点：校园图书馆二楼。主办方：读书社。正文：带上一本喜欢的书。"
OUTLINE = [
    {"title": "秋日读书会", "body": "一场关于经典散文与秋天意象的分享会"},
    {"title": "本期书目", "body": "读书会将围绕三本经典散文展开，每位参与者分享最喜欢的一段文字。"},
    {"title": "作者与背景", "body": "社长介绍本期书目的作者生平与写作背景，帮助理解作品诞生的时代。"},
    {"title": "自由分享", "body": "参与者按小组轮流朗读选段，其余成员可以提问或补充自己的理解。"},
    {"title": "主题讨论", "body": "围绕散文中的季节意象展开，探讨秋天在不同作家笔下的情绪色彩。"},
    {"title": "欢迎报名", "body": ""},
]


@pytest.fixture
def client(tmp_path, monkeypatch):
    async def fake_render(template, fields, image_path=None):
        canvas = template["canvas"]
        shade = int(hashlib.sha256(fields["title"].encode()).hexdigest()[:6], 16)
        image = Image.new("RGBA", (canvas["width"], canvas["height"]), (240, 240, 230, 255))
        image.paste((shade >> 16, (shade >> 8) & 255, shade & 255, 255), (60, 60, 600, 400))
        output = io.BytesIO()
        image.save(output, "PNG")
        return output.getvalue()

    monkeypatch.setattr(renderer, "render_template", fake_render)
    settings = Settings(_env_file=None, app_env="test", llm_mode="mock",
                        data_dir=tmp_path / "data", database_path=tmp_path / "app.db")
    with TestClient(create_app(settings)) as client:
        assert client.post("/api/session").status_code == 200
        yield client


def ok(response, status=200):
    assert response.status_code == status, response.text
    return response.json()


def confirmed_plan(client, outline=OUTLINE, page_count=6):
    plan = ok(client.post("/api/v2/plans", json={
        "rawText": RAW, "scenario": "article_image", "style": "fresh", "pageCount": page_count,
    }), 201)
    if outline is not None:
        plan = ok(client.patch(f"/api/v2/plans/{plan['id']}",
                               json={"expectedRevision": plan["revision"], "outline": outline}))
    plan = ok(client.post(f"/api/v2/plans/{plan['id']}/generate", json={"expectedRevision": plan["revision"]}))
    assert plan["status"] == "needs_confirmation", plan
    return ok(client.post(f"/api/v2/plans/{plan['id']}/confirm", json={
        "expectedRevision": plan["revision"],
        "confirmedFactIds": [fact["id"] for fact in plan["plan"]["facts"]],
    }))


def from_plan(client, plan, revision=None):
    return client.post("/api/v2/projects/from-plan",
                       json={"planId": plan["id"], "expectedRevision": revision or plan["revision"]})


def wait(client, job_id):
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        job = ok(client.get(f"/api/jobs/{job_id}"))
        if job["status"] not in {"queued", "running"}:
            return job
        time.sleep(0.02)
    raise AssertionError("job timeout")


def rendered_project(client):
    result = ok(from_plan(client, confirmed_plan(client)), 201)
    for entry in result["render"]["queued"]:
        assert wait(client, entry["job"]["id"])["status"] == "succeeded"
    return ok(client.get(f"/api/v2/projects/{result['project']['id']}"))


def test_from_plan_maps_kinds_and_is_idempotent(client):
    plan = confirmed_plan(client)
    first = ok(from_plan(client, plan), 201)
    project = first["project"]
    assert first["created"] and project["source"] == {
        "planId": plan["id"], "planRevision": plan["revision"], "analysisMode": "mock"}
    assert len(project["pages"]) == 6 and len(first["render"]["queued"]) == 6
    cover, *content, closing = project["pages"]
    assert cover["fields"]["time"] == "2026年11月7日14:00" and cover["fields"]["organizer"] == "读书社"
    assert all(page["fields"]["time"] == "" and page["analysis"]["facts"] == [] for page in content)
    assert "校园图书馆二楼" in closing["fields"]["body"]  # empty closing body filled from confirmed facts
    assert all(page["confirmedRevision"] == page["revision"] for page in project["pages"])
    assert {page["scenario"] for page in project["pages"]} == {"article_image"}

    again = ok(from_plan(client, plan))
    assert not again["created"] and again["project"]["id"] == project["id"]
    first_jobs = {e["job"]["id"] for e in first["render"]["queued"]}
    assert {e["job"]["id"] for e in again["render"]["queued"]} <= first_jobs  # 未完成的返回原任务，不新建
    fresh = sum(s["reason"] == "PREVIEW_FRESH" for s in again["render"]["skipped"])
    assert len(again["render"]["queued"]) + fresh == 6
    assert len(ok(client.get("/api/v2/projects"))["items"]) == 1


def test_from_plan_requires_current_confirmation_and_owner(client):
    plan = confirmed_plan(client)
    stale = from_plan(client, plan, plan["revision"] + 1)
    assert stale.status_code == 409 and stale.json()["error"]["code"] == "PLAN_REVISION_CONFLICT"
    other = TestClient(client.app)
    assert other.post("/api/session").status_code == 200
    assert from_plan(other, plan).status_code == 404
    changed = ok(client.patch(f"/api/v2/plans/{plan['id']}", json={"expectedRevision": plan["revision"], "style": "modern"}))
    response = from_plan(client, changed)
    assert response.status_code == 409 and response.json()["error"]["code"] == "CONFIRMATION_STALE"


def test_empty_content_page_is_rejected_without_creating_anything(client):
    outline = [dict(page) for page in OUTLINE]
    outline[2]["body"] = ""
    response = from_plan(client, confirmed_plan(client, outline))
    assert response.status_code == 422 and response.json()["error"]["code"] == "PAGE_CONTENT_INVALID"
    assert response.json()["error"]["details"]["pages"] == [{"index": 2, "kind": "content", "missingFields": ["body"]}]
    assert ok(client.get("/api/v2/projects"))["items"] == []
    assert ok(client.get("/api/v2/tasks"))["items"] == []


def test_pptx_is_16_9_full_bleed_and_follows_page_order(client):
    project = rendered_project(client)
    ids = [page["id"] for page in project["pages"]]
    order = [ids[5], *ids[:5]]
    project = ok(client.put(f"/api/v2/projects/{project['id']}/order",
                            json={"expectedRevision": project["revision"], "taskIds": order}))
    response = client.get(f"/api/v2/projects/{project['id']}/export",
                          params={"expectedRevision": project["revision"], "format": "pptx"})
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("application/vnd.openxmlformats-officedocument.presentationml")
    assert response.headers["x-export-pages"] == "6"
    assert response.headers["content-disposition"].endswith('.pptx"')
    deck = Presentation(io.BytesIO(response.content))
    assert len(deck.slides) == 6
    assert abs(deck.slide_width / deck.slide_height - 16 / 9) < 1e-3
    previews = []
    for page in project["pages"]:
        image = client.get(f"/api/assets/{page['previewAssetId']}/file").content
        previews.append(Image.open(io.BytesIO(image)).convert("RGB"))
    for index, slide in enumerate(deck.slides):
        picture = slide.shapes[0]
        assert (picture.left, picture.top, picture.width, picture.height) == (0, 0, deck.slide_width, deck.slide_height)
        image = Image.open(io.BytesIO(picture.image.blob)).convert("RGB")
        distances = [sum(ImageStat.Stat(ImageChops.difference(image, preview)).mean) for preview in previews]
        assert distances.index(min(distances)) == index
    pdf = client.get(f"/api/v2/projects/{project['id']}/export", params={"expectedRevision": project["revision"]})
    assert pdf.status_code == 200 and pdf.headers["x-export-pages"] == "6"


def test_edited_page_blocks_both_exports_and_retry_only_reruns_it(client):
    project = rendered_project(client)
    edited = ok(client.get(f"/api/tasks/{project['pages'][3]['id']}"))
    ok(client.patch(f"/api/tasks/{edited['id']}", json={"expectedRevision": edited["revision"], "style": "modern"}))
    project = ok(client.get(f"/api/v2/projects/{project['id']}"))
    for export_format in ("pptx", "pdf"):
        response = client.get(f"/api/v2/projects/{project['id']}/export",
                              params={"expectedRevision": project["revision"], "format": export_format})
        assert response.status_code == 409 and response.json()["error"]["details"]["taskIds"] == [edited["id"]]
    retry = ok(client.post(f"/api/v2/projects/{project['id']}/render",
                           headers={"Idempotency-Key": str(uuid4())}), 202)
    assert retry["queued"] == [] and {"taskId": edited["id"], "reason": "CONFIRMATION_REQUIRED"} in retry["skipped"]
