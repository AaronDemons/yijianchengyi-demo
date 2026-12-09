"""Deck orchestration (role D): confirmed plan -> project pages -> image PPTX/PDF.

Consumes role F's immutable confirmation snapshot. Every page becomes an ordinary
task, so editing, per-page rendering, retries and stale-preview protection keep
using the single-page pipeline and ``app.services.projects``.

Content rules (no invented text):
- cover / closing: title and body from the plan; confirmed time/location/organizer
  facts fill the template's own fact fields. If the plan body is empty, the
  confirmed facts are written into the body instead (and not repeated).
- content: title and body from the plan only; an empty body is rejected.
- Anything over a template's ``maxChars`` is rejected with the page index; the
  plan must be shortened upstream rather than truncated here.
"""

import io
import json
import sqlite3
from uuid import NAMESPACE_URL, uuid4, uuid5

from PIL import Image

from app.errors import ApiError
from app.models.analysis import Analysis
from app.repositories.db import owned_row, save_task, task_payload
from app.services import projects
from app.services.studio import now, require
from app.services.templates import FIELD_KEYS, field_capacity_errors, missing_required_fields

FACT_FIELDS = ("time", "location", "organizer")
FACT_LABELS = {"time": "时间", "location": "地点", "organizer": "主办方"}
KIND_FALLBACK = {"time": "time", "location": "location"}
EMU_PER_PIXEL = 9525  # 96 dpi, so a slide keeps the preview's exact aspect ratio
PPTX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.presentationml.presentation"


def initialize(database):
    with database.transaction() as connection:
        connection.execute(
            """CREATE TABLE IF NOT EXISTS project_plan_sources (
            project_id TEXT PRIMARY KEY REFERENCES projects(id) ON DELETE CASCADE,
            plan_id TEXT NOT NULL,
            plan_revision INTEGER NOT NULL CHECK(plan_revision >= 1),
            analysis_mode TEXT CHECK(analysis_mode IN ('mock','real')),
            created_at TEXT NOT NULL,
            UNIQUE(plan_id, plan_revision)
            )"""
        )


def source_of(connection, project_id):
    row = connection.execute(
        "SELECT plan_id, plan_revision, analysis_mode FROM project_plan_sources WHERE project_id=?",
        (project_id,),
    ).fetchone()
    if row is None:
        return None
    return {"planId": row["plan_id"], "planRevision": row["plan_revision"],
            "analysisMode": row["analysis_mode"]}


# ---------------------------------------------------------------- field mapping


def _fact_values(facts):
    """Map confirmed plan facts onto template fact fields by id, then by kind."""
    values = {}
    for fact in facts:
        key = fact["id"] if fact["id"] in FACT_FIELDS else KIND_FALLBACK.get(fact["kind"])
        if key and key not in values:
            values[key] = fact["value"].strip()
    return values


def page_fields(page, facts, template):
    """Return (fields, intentType, usedFactIds, problems) for one plan page."""
    fields = dict.fromkeys(FIELD_KEYS, "")
    fields["title"] = page["title"].strip()
    fields["body"] = page["body"].strip()
    fact_values = _fact_values(facts)
    if page["kind"] in {"cover", "closing"} and fact_values:
        if fields["body"]:
            for key in FACT_FIELDS:
                fields[key] = fact_values.get(key, "")
        else:
            fields["body"] = "　".join(
                f"{FACT_LABELS[key]}：{fact_values[key]}" for key in FACT_FIELDS if key in fact_values
            )
    used = [
        fact["id"] for fact in facts
        if any(fact["value"].strip() and fact["value"].strip() in value for value in fields.values())
    ]
    intent = "event" if fields["time"] and fields["location"] else "announcement"
    if missing_required_fields(template, intent, fields):
        intent = "announcement"
    missing = missing_required_fields(template, intent, fields)
    problems = {}
    if missing:
        problems["missingFields"] = list(missing)
    overflow = field_capacity_errors(template, fields)
    if overflow:
        problems["overflow"] = list(overflow)
    return fields, intent, used, problems


def _page_task(plan_page, fields, intent, used, facts, template, scenario, style, mode, plan_id, revision):
    stamp = now()
    page_facts = [fact for fact in facts if fact["id"] in used]
    analysis = Analysis.model_validate({
        "intentType": intent,
        "summary": f"来自已确认的整套规划（第 {plan_page['index'] + 1} 页，{plan_page['kind']}）。",
        "recommendedTemplateIds": [template["id"]],
        "fields": fields,
        "missingFields": [],
        "questions": [],
        "facts": page_facts,
        "warnings": [f"关键事实已在整套规划 {plan_id} 第 {revision} 版统一确认；修改本页后需重新确认。"],
    }, strict=True).model_dump(mode="json", by_alias=True)
    return {
        "id": str(uuid4()),
        "revision": 1,
        "scenario": scenario,
        "style": style or template.get("style"),
        "rawText": "\n".join(part for part in (fields["title"], fields["body"]) if part),
        "fields": fields,
        "userEditedFields": [],
        "assetIds": [],
        "templateId": template["id"],
        "templateVersion": template["version"],
        "analysis": analysis,
        "analysisMode": mode,
        "confirmedRevision": 1,
        "previewAssetId": None,
        "previewRevision": None,
        "phase": "ready_to_render",
        "lastError": None,
        "createdAt": stamp,
        "updatedAt": stamp,
    }


# ---------------------------------------------------------------- from-plan


def _confirmed_plan(connection, owner, plan_id, expected_revision):
    row = connection.execute(
        "SELECT * FROM plans WHERE id=? AND owner_session_id=?", (plan_id, owner)
    ).fetchone()
    if row is None:
        raise ApiError(404, "NOT_FOUND", "未找到当前会话的整套规划")
    require(row["revision"] == expected_revision, 409, "PLAN_REVISION_CONFLICT",
            "规划已被修改，请重新载入后再生成", {"currentRevision": row["revision"]})
    require(row["status"] == "confirmed" and row["confirmed_revision"] == row["revision"]
            and row["confirmed_snapshot_json"], 409, "CONFIRMATION_STALE",
            "规划尚未确认或确认已失效，请重新确认后再生成")
    return row, json.loads(row["confirmed_snapshot_json"])


def _existing(connection, owner, plan_id, revision):
    row = connection.execute(
        "SELECT s.project_id FROM project_plan_sources s JOIN projects p ON p.id=s.project_id"
        " WHERE s.plan_id=? AND s.plan_revision=? AND p.owner_session_id=?",
        (plan_id, revision, owner),
    ).fetchone()
    return row["project_id"] if row else None


def create_from_plan(service, owner, plan_id, expected_revision):
    """Create (or return) the project for one confirmed plan revision, then queue renders.

    The plan id + confirmed revision is the natural idempotency key: repeating the
    request never creates a second project, and render jobs use a key derived from
    it, so repeats return the same jobs. Pages are created in one transaction, so a
    failure leaves no half-built project.
    """
    with service.db.transaction() as connection:
        row, plan = _confirmed_plan(connection, owner, plan_id, expected_revision)
        existing = _existing(connection, owner, plan_id, row["revision"])
        if existing is None:
            pages = sorted(plan["pages"], key=lambda page: page["index"])
            require(len(pages) <= projects.MAX_PAGES, 409, "PAGE_LIMIT",
                    f"每个项目最多 {projects.MAX_PAGES} 页，请减少规划页数",
                    {"maxPages": projects.MAX_PAGES, "planPages": len(pages)})
            scenario, style = plan["theme"]["scenario"], plan["theme"].get("style")
            tasks, problems = [], []
            for page in pages:
                template = service.template(page["templateId"])
                require(template["scenario"] == scenario, 422, "PLAN_INVALID",
                        "规划中的模板与作品类型不一致", {"index": page["index"]})
                fields, intent, used, issue = page_fields(page, plan["facts"], template)
                if issue:
                    problems.append({"index": page["index"], "kind": page["kind"], **issue})
                    continue
                tasks.append((page, _page_task(page, fields, intent, used, plan["facts"], template,
                                                scenario, style, row["analysis_mode"], plan_id,
                                                row["revision"])))
            require(not problems, 422, "PAGE_CONTENT_INVALID",
                    "部分页面缺少必填内容或超过模板容量，请回到大纲修改后重新确认",
                    {"pages": problems})
            stamp = now()
            existing = str(uuid4())
            connection.execute("INSERT INTO projects VALUES (?,?,?,?,1,?,?)",
                               (existing, owner, scenario, plan["title"][:80], stamp, stamp))
            try:
                connection.execute(
                    "INSERT INTO project_plan_sources VALUES (?,?,?,?,?)",
                    (existing, plan_id, row["revision"], row["analysis_mode"], stamp),
                )
            except sqlite3.IntegrityError:
                raise ApiError(409, "IDEMPOTENCY_CONFLICT", "该规划版本已生成过项目，请刷新") from None
            for position, (page, task) in enumerate(tasks):
                save_task(connection, task, owner, insert=True)
                connection.execute("INSERT INTO project_pages VALUES (?,?,?)",
                                   (existing, task["id"], position))
                label = f"{plan['title'][:60]} · 第{position + 1}页"
                connection.execute("INSERT INTO task_labels VALUES (?,?,1)", (task["id"], label))
            created = True
        else:
            created = False
    key = uuid5(NAMESPACE_URL, f"ycy:plan:{plan_id}:{row['revision']}")
    render = projects.render_pages(service, owner, existing, key)
    return created, {"project": projects.get_project(service, owner, existing), "render": render}


# ---------------------------------------------------------------- PPTX export


def _flattened_png(path, background):
    with Image.open(path) as source:
        source.load()
        if source.format != "PNG":
            raise OSError("Preview must be a server-rendered PNG")
        rgba = source.convert("RGBA")
    flattened = Image.new("RGB", rgba.size, background)
    flattened.paste(rgba, mask=rgba.getchannel("A"))
    output = io.BytesIO()
    flattened.save(output, "PNG", optimize=True)
    return flattened.size, output.getvalue()


def build_pptx(pages, titles):
    """One slide per current preview PNG, in project order, never stretched.

    Slide size equals the page pixel size at 96 dpi, so 1200x675 pages give a 16:9
    deck and portrait posters keep their own ratio. All pages must share one size.
    """
    try:
        from pptx import Presentation
        from pptx.util import Emu
    except ImportError:
        raise ApiError(503, "EXPORT_UNAVAILABLE", "服务器缺少 PPTX 导出组件，请联系部署负责人") from None
    try:
        images = [_flattened_png(path, background) for path, background in pages]
    except (OSError, ValueError, Image.DecompressionBombError):
        raise ApiError(503, "RENDER_FAILED", "PPTX 导出暂时失败，请重试；各页预览和草稿不受影响") from None
    sizes = {size for size, _ in images}
    require(len(sizes) == 1, 409, "MIXED_PAGE_SIZE",
            "页面尺寸不一致，无法放进同一份 PPTX；请统一作品类型后再导出，或改用 PDF",
            {"sizes": sorted(f"{w}x{h}" for w, h in sizes)})
    (width, height), = sizes
    deck = Presentation()
    deck.slide_width, deck.slide_height = Emu(width * EMU_PER_PIXEL), Emu(height * EMU_PER_PIXEL)
    blank = deck.slide_layouts[6]
    for index, ((_, data), title) in enumerate(zip(images, titles), 1):
        slide = deck.slides.add_slide(blank)
        picture = slide.shapes.add_picture(io.BytesIO(data), 0, 0, deck.slide_width, deck.slide_height)
        picture.name = f"第{index}页"
        picture._element.nvPicPr.cNvPr.set("descr", title or f"第{index}页")
        slide.notes_slide.notes_text_frame.text = (
            f"第{index}页：{title}\n本页为图片，内容修改请回到一键成艺网站，重新生成后再导出。"
        )
    deck.core_properties.title = titles[0] if titles else "一键成艺"
    output = io.BytesIO()
    deck.save(output)
    return output.getvalue()
