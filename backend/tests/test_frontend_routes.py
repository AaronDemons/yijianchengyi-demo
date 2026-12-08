"""Built frontend entry points must work without swallowing API or file errors."""

from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

import app.main as main_module
from app.config import Settings

PROJECT_ID = "70e28428-0f0b-4d55-bcf5-15bd66ce36a6"
TASK_ID = "c6bc4c96-39a5-4d37-9f15-0fdc5925c185"
DEEP_LINKS = [
    "/notifications",
    f"/projects/{PROJECT_ID}",
    f"/projects/{PROJECT_ID}/pages/{TASK_ID}",
]
FRONTEND_ROUTES = [
    "/",
    "/create",
    f"/create/{TASK_ID}",
    "/history",
    "/account",
    "/materials",
    "/community",
    "/templates-workbench",
    *DEEP_LINKS,
]
INDEX_HTML = "<!doctype html><html lang='zh-CN'><body>前端入口测试</body></html>"


@pytest.fixture
def frontend_client(tmp_path, monkeypatch):
    # Keep build files and application data inside this test's temporary directory.
    directory = tmp_path / "frontend" / "dist"
    directory.mkdir(parents=True)
    (directory / "index.html").write_text(INDEX_HTML, encoding="utf-8")
    (directory / "assets").mkdir()
    (directory / "assets" / "app.js").write_text("console.log('entry');", encoding="utf-8")
    monkeypatch.setattr(main_module, "PROJECT_ROOT", tmp_path)
    settings = Settings(
        _env_file=None,
        app_env="test",
        llm_mode="mock",
        image_mode="mock",
        data_dir=tmp_path / "data",
        database_path=tmp_path / "app.db",
    )
    with TestClient(main_module.create_app(settings)) as client:
        yield client, directory


@pytest.mark.parametrize("path", FRONTEND_ROUTES)
def test_frontend_routes_return_the_built_shell(frontend_client, path):
    client, _ = frontend_client
    response = client.get(path)
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/html")
    assert response.text == INDEX_HTML
    assert response.headers["X-Content-Type-Options"] == "nosniff"


def test_valid_project_and_page_links_survive_direct_requests_and_refresh(frontend_client):
    client, _ = frontend_client
    assert client.post("/api/session").status_code == 200
    response = client.post(
        "/api/v2/projects", json={"scenario": "article_image", "title": "项目入口回归"}
    )
    assert response.status_code == 201, response.text
    project = response.json()
    response = client.post(
        f"/api/v2/projects/{project['id']}/pages",
        json={"expectedRevision": project["revision"], "rawText": "标题：入口回归"},
    )
    assert response.status_code == 201, response.text
    page = response.json()["pages"][0]
    project_api = f"/api/v2/projects/{project['id']}"
    page_api = f"/api/tasks/{page['id']}"
    assert client.get(project_api).status_code == 200
    assert client.get(page_api).status_code == 200
    paths = [
        f"/projects/{project['id']}",
        f"/projects/{project['id']}/pages/{page['id']}",
    ]
    for path in paths:
        for _ in range(2):
            response = client.get(path, params={"source": "shared-link"})
            assert response.status_code == 200, response.text
            assert response.text == INDEX_HTML

    # Loading the generic shell does not grant access to another session's data.
    client.cookies.clear()
    assert client.post("/api/session").status_code == 200
    for path in [project_api, page_api]:
        response = client.get(path)
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "NOT_FOUND"
    assert client.get(f"/api/v2/projects/{uuid4()}").status_code == 404
    for path in paths:
        response = client.get(path)
        assert response.status_code == 200
        assert response.text == INDEX_HTML
        assert "项目入口回归" not in response.text


@pytest.mark.parametrize(
    "path",
    [
        "/api/missing",
        "/api/v2/missing",
        "/unknown-page",
        "/assets/missing.js",
        "/assets/missing.css",
        f"/projects/{PROJECT_ID}/unknown",
    ],
)
def test_missing_api_files_and_unknown_routes_remain_json_404(frontend_client, path):
    client, _ = frontend_client
    response = client.get(path)
    assert response.status_code == 404
    assert response.headers["content-type"].startswith("application/json")
    assert response.json()["error"]["code"] == "NOT_FOUND"
    assert response.json()["requestId"] == response.headers["X-Request-ID"]


def test_existing_static_file_is_served_without_html_fallback(frontend_client):
    client, _ = frontend_client
    response = client.get("/assets/app.js")
    assert response.status_code == 200
    assert "javascript" in response.headers["content-type"]
    assert response.text == "console.log('entry');"


def test_encoded_parent_paths_cannot_read_files_outside_dist(frontend_client):
    client, directory = frontend_client
    (directory.parent / "outside-secret.txt").write_text("outside-build-marker", encoding="utf-8")
    response = client.get("/assets/%2e%2e/%2e%2e/outside-secret.txt")
    assert response.status_code == 404
    assert "outside-build-marker" not in response.text


@pytest.mark.parametrize("path", DEEP_LINKS)
def test_missing_build_keeps_an_explicit_json_error(frontend_client, path):
    client, directory = frontend_client
    (directory / "index.html").unlink()
    response = client.get(path)
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "NOT_FOUND"
    assert "前端尚未构建" in response.json()["error"]["message"]


def test_frontend_routes_are_read_only_and_not_api_schema_entries(frontend_client):
    client, _ = frontend_client
    assert client.post(f"/projects/{uuid4()}").status_code == 405
    assert all(client.head(path).status_code == 405 for path in DEEP_LINKS)
    paths = client.get("/api/openapi.json").json()["paths"]
    assert "/api/v2/projects" in paths
    assert not any(path in paths for path in FRONTEND_ROUTES)
    assert not any(path.startswith("/projects/") for path in paths)
