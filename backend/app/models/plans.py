"""Deck-level plan request and structure models with a strict JSON whitelist."""

from typing import Annotated, Literal

from pydantic import Field, StrictInt, field_validator, model_validator

from app.models._base import ContractModel, ensure_unique
from app.models.templates import Scenario, Style

MAX_PAGES = 10
MAX_FACTS = 50


class PlanCreate(ContractModel):
    raw_text: Annotated[str, Field(min_length=1, max_length=20000)]
    scenario: Scenario
    style: Style | None = None
    page_count: Annotated[StrictInt, Field(ge=1, le=MAX_PAGES)] = 6


class PlanGenerate(ContractModel):
    expected_revision: Annotated[StrictInt, Field(ge=1)]


class OutlinePage(ContractModel):
    title: Annotated[str, Field(max_length=80)] = ""
    body: Annotated[str, Field(max_length=2000)] = ""


class PlanPatch(ContractModel):
    expected_revision: Annotated[StrictInt, Field(ge=1)]
    raw_text: Annotated[str, Field(min_length=1, max_length=20000)] | None = None
    outline: Annotated[list[OutlinePage], Field(max_length=MAX_PAGES)] | None = None
    style: Style | None = None
    page_count: Annotated[StrictInt, Field(ge=1, le=MAX_PAGES)] | None = None

    @model_validator(mode="after")
    def at_least_one_change(self):
        if (
            self.raw_text is None
            and self.outline is None
            and self.style is None
            and self.page_count is None
        ):
            raise ValueError("至少需要修改 rawText、outline、style 或 pageCount 之一")
        return self


class PlanConfirm(ContractModel):
    expected_revision: Annotated[StrictInt, Field(ge=1)]
    confirmed_fact_ids: Annotated[list[str], Field(max_length=MAX_FACTS)]

    @field_validator("confirmed_fact_ids")
    @classmethod
    def unique_ids(cls, value):
        return ensure_unique(value)


class PlanFact(ContractModel):
    id: Annotated[str, Field(min_length=1, max_length=80)]
    kind: Literal["time", "location", "person", "amount", "contact"]
    value: Annotated[str, Field(min_length=1, max_length=500)]


class PlanPage(ContractModel):
    index: Annotated[StrictInt, Field(ge=0, le=MAX_PAGES - 1)]
    kind: Literal["cover", "content", "closing"]
    title: Annotated[str, Field(max_length=200)]
    body: Annotated[str, Field(max_length=5000)]
    template_id: Annotated[str, Field(min_length=1, max_length=100)]


class PlanTheme(ContractModel):
    scenario: Scenario
    style: Style | None = None


class PlanDocument(ContractModel):
    title: Annotated[str, Field(min_length=1, max_length=200)]
    theme: PlanTheme
    pages: Annotated[list[PlanPage], Field(min_length=1, max_length=MAX_PAGES)]
    facts: Annotated[list[PlanFact], Field(max_length=MAX_FACTS)]
    warnings: Annotated[list[str], Field(max_length=20)]

    @field_validator("facts")
    @classmethod
    def unique_fact_ids(cls, value):
        ensure_unique([fact.id for fact in value])
        return value
