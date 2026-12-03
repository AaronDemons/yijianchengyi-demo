"""Community publication filters, copy permissions and copy idempotency."""

import json
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.api.template_workbench_v2 import router
from app.config import Settings
from app.main import create_app
from app.repositories.db import Database
from app.services import accounts
from app.services import template_workbench as workbench


@pytest.fixture
def client(tmp_path):
    app = create_app(Settings(_env_file=None, app_env="test", llm_mode="mock",
                              data_dir=tmp_path / "data", database_path=tmp_path / "app.db"))
    if not any(getattr(route, "path", "") == "/api/v2/template-drafts" for route in app.routes):
        app.include_router(router)
    with TestClient(app) as client:
        accounts.initialize(app.state.studio.db)
        workbench.initialize(app.state.studio.db)
        assert client.post("/api/session").status_code == 200
        yield client


def register(client, address, nickname):
    client.cookies.clear()
    assert client.post("/api/session").status_code == 200
    challenge = client.post(
        "/api/v2/auth/verification", json={"address": address, "purpose": "register"}
    ).json()
    response = client.post("/api/v2/auth/register", json={
        "address": address, "password": "test-password-123", "nickname": nickname,
        "challengeId": challenge["challengeId"], "code": challenge["developmentCode"],
    })
    assert response.status_code == 201, response.text
    return response.json()["account"], client.cookies.get("ycy_session")


def use(client, token):
    client.cookies.clear()
    client.cookies.set("ycy_session", token)


def workspace(client, account_id):
    with client.app.state.studio.db.transaction() as connection:
        return connection.execute(
            "SELECT workspace_id FROM accounts WHERE id=?", (account_id,)
        ).fetchone()["workspace_id"]


def publish(client, author, reviewer, *, name, scenario, style, copy_policy="members",
            published_at="2026-11-20T08:30:00+00:00"):
    studio = client.app.state.studio
    source = "poster-fresh-v1" if scenario == "poster" else "article-image-retro-v1"
    document = json.loads(json.dumps(studio.template(source)))
    document.update(name=name, scenario=scenario, style=style)
    identifier = f"draft-{uuid4()}-v1"
    draft_id = str(uuid4())
    stamp = datetime.now(UTC).isoformat()
    owner_id = workspace(client, author["id"])
    with studio.db.transaction() as connection:
        connection.execute(
            "INSERT INTO template_drafts(id,owner_id,author_account_id,status,source_template_id,"
            "document_json,created_at,updated_at) VALUES (?,?,?,'approved',?,?,?,?)",
            (draft_id, owner_id, author["id"], source, json.dumps(document), stamp, stamp),
        )
        connection.execute(
            "INSERT INTO template_publications VALUES (?,?,?,?,?,?,?,?,?,?)",
            (identifier, draft_id, 1, json.dumps(document), b"thumbnail", author["id"],
             reviewer["id"], published_at, copy_policy, author["nickname"]),
        )
    return identifier


def copy(client, source_id, name="我的副本", key=None):
    headers = {"Idempotency-Key": key} if key else {}
    return client.post(
        "/api/v2/template-drafts",
        json={"sourceTemplateId": source_id, "name": name},
        headers=headers,
    )


def create_builtin_draft(client, name="我的模板草稿"):
    response = client.post(
        "/api/v2/template-drafts",
        json={"sourceTemplateId": "poster-fresh-v1", "name": name},
    )
    assert response.status_code == 201, response.text
    return response.json()


def submit_draft(client, draft):
    response = client.post(
        f"/api/v2/template-drafts/{draft['id']}/submit",
        json={"expectedVersion": draft["version"]},
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_review_publishes_and_full_chain_works(client, monkeypatch):
    async def fake_render(document, fields, image_path=None):
        return b"\x89PNG\r\n\x1a\n" + b"0" * 32

    monkeypatch.setattr(workbench, "render_template", fake_render)
    author, _ = register(client, "author@example.com", "纸上花园")
    draft = submit_draft(client, create_builtin_draft(client))
    reviewer, _ = register(client, "reviewer@example.com", "审核员")
    with client.app.state.studio.db.transaction() as connection:
        connection.execute("UPDATE accounts SET role='reviewer' WHERE id=?", (reviewer["id"],))
    response = client.post(
        f"/api/v2/template-drafts/{draft['id']}/review",
        json={"expectedVersion": draft["version"], "decision": "approve", "comment": "布局可用"},
    )
    assert response.status_code == 200, response.text
    published = response.json()
    assert published["status"] == "approved"
    publication_id = published["publicationId"]

    listing = client.get("/api/v2/published-templates", params={"q": "纸上"}).json()
    assert listing["total"] == 1
    item = listing["items"][0]
    assert item["id"] == publication_id
    assert item["publisherDisplayName"] == "纸上花园"
    assert item["copyPolicy"] == "members"

    detail = client.get(f"/api/v2/published-templates/{publication_id}").json()
    assert detail["document"]["id"] == "poster-fresh-v1"

    key = str(uuid4())
    first = copy(client, publication_id, name="我的副本", key=key)
    assert first.status_code == 201, first.text
    again = copy(client, publication_id, name="我的副本", key=key)
    assert again.status_code == 200 and again.json()["id"] == first.json()["id"]


def test_list_filters_visible_publications_and_counts_the_filtered_set(client):
    author, _ = register(client, "author@example.com", "纸上花园")
    reviewer, _ = register(client, "reviewer@example.com", "审核员")
    fresh = publish(client, author, reviewer, name="春日植物观察", scenario="poster",
                    style="fresh", published_at="2026-11-20T08:30:00+00:00")
    retro = publish(client, author, reviewer, name="秋日书展", scenario="poster",
                    style="retro", published_at="2026-11-19T08:30:00+00:00")
    article = publish(client, author, reviewer, name="校园独立书展", scenario="article_image",
                      style="retro", published_at="2026-11-18T08:30:00+00:00")

    listing = client.get("/api/v2/published-templates").json()
    assert [item["id"] for item in listing["items"]] == [fresh, retro, article]
    assert listing["total"] == 3

    filtered = client.get("/api/v2/published-templates", params={"q": "书展"}).json()
    assert filtered["total"] == 2
    assert {item["id"] for item in filtered["items"]} == {retro, article}

    combined = client.get("/api/v2/published-templates",
                          params={"q": "书展", "scenario": "poster", "style": "retro"}).json()
    assert combined["total"] == 1 and combined["items"][0]["id"] == retro

    empty = client.get("/api/v2/published-templates", params={"q": "不存在"}).json()
    assert empty == {"items": [], "total": 0}

    page = client.get("/api/v2/published-templates", params={"limit": 2, "offset": 2}).json()
    assert page["total"] == 3 and [item["id"] for item in page["items"]] == [article]


def test_detail_exposes_publisher_and_copy_policy(client):
    author, _ = register(client, "author@example.com", "纸上花园")
    reviewer, _ = register(client, "reviewer@example.com", "审核员")
    identifier = publish(client, author, reviewer, name="春日植物观察", scenario="poster",
                         style="fresh")
    detail = client.get(f"/api/v2/published-templates/{identifier}").json()
    assert detail["publisherDisplayName"] == "纸上花园"
    assert detail["copyPolicy"] == "members"
    assert detail["document"]["name"] == "春日植物观察"
    missing = client.get(f"/api/v2/published-templates/draft-{uuid4()}-v1")
    assert missing.status_code == 404


def test_anonymous_copy_requires_login(client):
    author, _ = register(client, "author@example.com", "纸上花园")
    reviewer, _ = register(client, "reviewer@example.com", "审核员")
    identifier = publish(client, author, reviewer, name="春日植物观察", scenario="poster",
                         style="fresh")
    client.cookies.clear()
    assert client.post("/api/session").status_code == 200
    response = copy(client, identifier, key=str(uuid4()))
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "LOGIN_REQUIRED"


def test_view_only_source_cannot_be_copied(client):
    author, _ = register(client, "author@example.com", "纸上花园")
    reviewer, _ = register(client, "reviewer@example.com", "审核员")
    identifier = publish(client, author, reviewer, name="校园独立书展", scenario="article_image",
                         style="retro", copy_policy="view_only")
    response = copy(client, identifier, key=str(uuid4()))
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "COPY_FORBIDDEN"
    assert response.json()["error"]["details"]["publicationId"] == identifier


def test_community_copy_requires_idempotency_key(client):
    author, _ = register(client, "author@example.com", "纸上花园")
    reviewer, _ = register(client, "reviewer@example.com", "审核员")
    identifier = publish(client, author, reviewer, name="春日植物观察", scenario="poster",
                         style="fresh")
    response = copy(client, identifier)
    assert response.status_code == 422
    assert response.json()["error"]["details"]["header"] == "Idempotency-Key"


def test_community_copy_is_idempotent_per_key(client):
    author, _ = register(client, "author@example.com", "纸上花园")
    reviewer, _ = register(client, "reviewer@example.com", "审核员")
    identifier = publish(client, author, reviewer, name="春日植物观察", scenario="poster",
                         style="fresh")
    key = str(uuid4())
    first = copy(client, identifier, name="我的副本", key=key)
    assert first.status_code == 201, first.text
    again = copy(client, identifier, name="我的副本", key=key)
    assert again.status_code == 200
    assert again.json()["id"] == first.json()["id"]
    with client.app.state.studio.db.transaction() as connection:
        count = connection.execute(
            "SELECT count(*) FROM template_drafts WHERE source_template_id=?", (identifier,)
        ).fetchone()[0]
    assert count == 1


def test_same_key_with_different_body_conflicts(client):
    author, _ = register(client, "author@example.com", "纸上花园")
    reviewer, _ = register(client, "reviewer@example.com", "审核员")
    identifier = publish(client, author, reviewer, name="春日植物观察", scenario="poster",
                         style="fresh")
    key = str(uuid4())
    assert copy(client, identifier, name="副本甲", key=key).status_code == 201
    response = copy(client, identifier, name="副本乙", key=key)
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "IDEMPOTENCY_CONFLICT"


def test_copy_records_source_and_renames_document(client):
    author, _ = register(client, "author@example.com", "纸上花园")
    reviewer, _ = register(client, "reviewer@example.com", "审核员")
    identifier = publish(client, author, reviewer, name="春日植物观察", scenario="poster",
                         style="fresh")
    response = copy(client, identifier, name="我的副本", key=str(uuid4()))
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["status"] == "draft"
    assert body["sourceTemplateId"] == identifier
    assert body["document"]["name"] == "我的副本"
    assert body["document"]["canvas"] == {"width": 1080, "height": 1440, "background": "#F3F7EF"}


def test_builtin_template_copy_keeps_old_behaviour(client):
    with_header = client.post(
        "/api/v2/template-drafts",
        json={"sourceTemplateId": "poster-fresh-v1", "name": "内置副本"},
        headers={"Idempotency-Key": str(uuid4())},
    )
    assert with_header.status_code == 201, with_header.text
    without_header = client.post(
        "/api/v2/template-drafts",
        json={"sourceTemplateId": "poster-fresh-v1", "name": "内置副本"},
    )
    assert without_header.status_code == 201, without_header.text
    assert with_header.json()["sourceTemplateId"] == "poster-fresh-v1"


def test_v1_catalog_is_unchanged(client):
    response = client.get("/api/templates")
    assert response.status_code == 200
    assert "items" in response.json()


def test_initialize_migrates_existing_publications(tmp_path):
    database = Database(tmp_path / "legacy.db")
    database.initialize()
    document = json.dumps({"name": "旧模板", "version": 1, "scenario": "poster", "style": "fresh"})
    with database.transaction() as connection:
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS accounts (
                id TEXT PRIMARY KEY, address TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL, nickname TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT 'user', banned INTEGER NOT NULL DEFAULT 0,
                workspace_id TEXT NOT NULL REFERENCES sessions(id), created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS template_drafts (
                id TEXT PRIMARY KEY, owner_id TEXT NOT NULL REFERENCES sessions(id),
                author_account_id TEXT REFERENCES accounts(id), version INTEGER NOT NULL DEFAULT 1,
                status TEXT NOT NULL, source_template_id TEXT NOT NULL, document_json TEXT NOT NULL,
                grid_json TEXT, review_comment TEXT NOT NULL DEFAULT '',
                reviewer_account_id TEXT REFERENCES accounts(id), publication_id TEXT,
                created_at TEXT NOT NULL, updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS template_publications (
                id TEXT PRIMARY KEY, draft_id TEXT NOT NULL REFERENCES template_drafts(id),
                draft_version INTEGER NOT NULL, document_json TEXT NOT NULL,
                thumbnail_png BLOB NOT NULL, author_account_id TEXT NOT NULL REFERENCES accounts(id),
                reviewer_account_id TEXT NOT NULL REFERENCES accounts(id), published_at TEXT NOT NULL,
                UNIQUE(draft_id,draft_version)
            );
            """
        )
        connection.execute("INSERT INTO sessions VALUES ('s1', ?, 'now', 'later')", ("a" * 64,))
        connection.execute(
            "INSERT INTO accounts VALUES "
            "('a1','old@example.com','hash','旧作者','user',0,'s1','now')"
        )
        connection.execute(
            "INSERT INTO template_drafts(id,owner_id,author_account_id,status,source_template_id,"
            "document_json,created_at,updated_at) VALUES ('d1','s1','a1','approved',"
            "'poster-fresh-v1',?,'now','now')",
            (document,),
        )
        connection.execute(
            "INSERT INTO template_publications(id,draft_id,draft_version,document_json,"
            "thumbnail_png,author_account_id,reviewer_account_id,published_at)"
            " VALUES ('draft-old-v1','d1',1,?,?,'a1','a1','2026-11-01T00:00:00+00:00')",
            (document, b"thumbnail"),
        )
    workbench.initialize(database)
    with database.transaction() as connection:
        columns = {
            row["name"] for row in connection.execute("PRAGMA table_info(template_publications)")
        }
        assert {"copy_policy", "publisher_display_name"} <= columns
        draft_columns = {
            row["name"] for row in connection.execute("PRAGMA table_info(template_drafts)")
        }
        assert "copy_policy" in draft_columns
        row = workbench.published_row(database, "draft-old-v1")
        assert row["copy_policy"] == "members"
        assert row["publisher_display_name"] == "旧作者"
        tables = {
            row["name"]
            for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        assert "copy_idempotency" in tables
