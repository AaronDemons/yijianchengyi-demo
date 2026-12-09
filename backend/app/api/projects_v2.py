"""Multi-page project endpoints (local v2 extension; the v1 contract is unchanged)."""

import asyncio
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Query, Response
from fastapi import Path as PathParam
from pydantic import Field, StrictInt, field_validator

from app.api.studio import IdempotencyKey, Owner, Service, TaskId
from app.models._base import ContractModel, ensure_unique
from app.models.templates import Scenario, Style
from app.services import deck, projects

router = APIRouter(prefix="/api/v2/projects", tags=["多页项目"])
ProjectId = Annotated[UUID, PathParam(alias="projectId")]
Revision = Annotated[StrictInt, Field(ge=1)]


class ProjectCreate(ContractModel):
    scenario: Scenario
    title: Annotated[str, Field(min_length=1, max_length=80)]


class ProjectRename(ContractModel):
    expected_revision: Revision
    title: Annotated[str, Field(min_length=1, max_length=80)]


class PageCreate(ContractModel):
    """Blank page: give rawText (and optional style). Duplicate: give sourceTaskId + sourceRevision."""

    expected_revision: Revision
    raw_text: Annotated[str, Field(min_length=1, max_length=10000)] | None = None
    style: Style | None = None
    source_task_id: UUID | None = None
    source_revision: Revision | None = None


class ProjectFromPlan(ContractModel):
    plan_id: UUID
    expected_revision: Revision


class PageOrder(ContractModel):
    expected_revision: Revision
    task_ids: Annotated[list[UUID], Field(min_length=1, max_length=projects.MAX_PAGES)]

    @field_validator("task_ids")
    @classmethod
    def _unique(cls, value):
        return ensure_unique(value)


@router.post("", status_code=201)
async def create_project(payload: ProjectCreate, service: Service, account: Owner):
    return projects.create_project(service, account, payload)


@router.post("/from-plan", status_code=201)
async def create_from_plan(payload: ProjectFromPlan, service: Service, account: Owner, response: Response):
    """Confirmed plan -> project pages -> queued renders. Repeats return the same project (200)."""
    created, result = deck.create_from_plan(service, account, str(payload.plan_id), payload.expected_revision)
    response.status_code = 201 if created else 200
    return {"created": created, **result}


@router.get("")
async def list_projects(service: Service, account: Owner):
    return projects.list_projects(service, account)


@router.get("/{projectId}")
async def get_project(project_id: ProjectId, service: Service, account: Owner):
    return projects.get_project(service, account, str(project_id))


@router.patch("/{projectId}")
async def rename_project(project_id: ProjectId, payload: ProjectRename, service: Service, account: Owner):
    return projects.rename_project(service, account, str(project_id), payload)


@router.delete("/{projectId}", status_code=204)
async def delete_project(
    project_id: ProjectId, service: Service, account: Owner,
    expected_revision: Annotated[int, Query(alias="expectedRevision", ge=1)],
):
    projects.delete_project(service, account, str(project_id), expected_revision)
    return Response(status_code=204)


@router.post("/{projectId}/pages", status_code=201)
async def add_page(project_id: ProjectId, payload: PageCreate, service: Service, account: Owner):
    return projects.add_page(service, account, str(project_id), payload)


@router.delete("/{projectId}/pages/{taskId}")
async def delete_page(
    project_id: ProjectId, task_id: TaskId, service: Service, account: Owner,
    expected_revision: Annotated[int, Query(alias="expectedRevision", ge=1)],
    page_revision: Annotated[int, Query(alias="pageRevision", ge=1)],
):
    return projects.delete_page(
        service, account, str(project_id), str(task_id), expected_revision, page_revision
    )


@router.put("/{projectId}/order")
async def reorder(project_id: ProjectId, payload: PageOrder, service: Service, account: Owner):
    return projects.reorder(service, account, str(project_id), payload)


@router.post("/{projectId}/render", status_code=202)
async def render(project_id: ProjectId, key: IdempotencyKey, service: Service, account: Owner):
    return projects.render_pages(service, account, str(project_id), key)


@router.get("/{projectId}/status")
async def status(project_id: ProjectId, service: Service, account: Owner):
    return projects.status(service, account, str(project_id))


@router.get(
    "/{projectId}/export",
    response_class=Response,
    responses={
        200: {
            "description": "多页栅格 PDF 或图片式 PPTX（format=pptx），每页一张当前版本预览，文字不可编辑",
            "content": {
                "application/pdf": {"schema": {"type": "string", "format": "binary"}},
                deck.PPTX_MEDIA_TYPE: {"schema": {"type": "string", "format": "binary"}},
            },
        },
    },
)
async def export(
    project_id: ProjectId, service: Service, account: Owner,
    expected_revision: Annotated[int, Query(alias="expectedRevision", ge=1)],
    export_format: Annotated[Literal["pdf", "pptx"], Query(alias="format")] = "pdf",
):
    row, sources, titles = projects.export_sources(service, account, str(project_id), expected_revision)
    if export_format == "pptx":
        content = await asyncio.to_thread(deck.build_pptx, sources, titles)
        media_type, pages = deck.PPTX_MEDIA_TYPE, len(sources)
    else:
        exported = await asyncio.to_thread(projects.build_pdf, sources)
        content, media_type, pages = exported.content, "application/pdf", exported.pages
    return Response(
        content,
        media_type=media_type,
        headers={
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
            "Content-Disposition": f'attachment; filename="ycy-project-{row["id"]}.{export_format}"',
            "X-Export-Pages": str(pages),
            "X-Export-Content": "raster-preview",
        },
    )
