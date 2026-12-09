"""Deck-level plan endpoints (local v2 extension; the v1 contract is unchanged)."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter
from fastapi import Path as PathParam

from app.api.studio import Owner, Service
from app.models.plans import PlanConfirm, PlanCreate, PlanGenerate, PlanPatch
from app.services import plans

router = APIRouter(prefix="/api/v2/plans", tags=["整套规划"])
PlanId = Annotated[UUID, PathParam(alias="planId")]


@router.post("", status_code=201)
async def create(payload: PlanCreate, service: Service, owner: Owner):
    return plans.create(service, owner, payload)


@router.get("")
async def listing(service: Service, owner: Owner):
    return plans.list_plans(service, owner)


@router.get("/{planId}")
async def detail(plan_id: PlanId, service: Service, owner: Owner):
    return plans.get_plan(service, owner, str(plan_id))


@router.patch("/{planId}")
async def update(plan_id: PlanId, payload: PlanPatch, service: Service, owner: Owner):
    return plans.update(service, owner, str(plan_id), payload)


@router.post("/{planId}/generate")
async def generate(plan_id: PlanId, payload: PlanGenerate, service: Service, owner: Owner):
    return await plans.generate(service, owner, str(plan_id), payload.expected_revision)


@router.post("/{planId}/confirm")
async def confirm(plan_id: PlanId, payload: PlanConfirm, service: Service, owner: Owner):
    return plans.confirm(service, owner, str(plan_id), payload)


@router.get("/{planId}/snapshot")
async def snapshot(plan_id: PlanId, service: Service, owner: Owner):
    return plans.snapshot(service, owner, str(plan_id))
