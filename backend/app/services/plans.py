"""Deck-level planning: strict validation, immutable confirmation snapshots.

The plan is the hand-off between the provider (role C), the wizard (role E) and
batch page creation (role D). This module only stores and validates it; it never
creates pages or renders images.
"""

import json
import re
from uuid import uuid4

from pydantic import ValidationError

from app.errors import ApiError
from app.models.plans import PlanDocument, PlanFact, PlanPage, PlanTheme
from app.providers.plan import RealPlanProvider
from app.services.studio import now, require
from app.services.templates import TemplateNotFoundError, field_capacity_errors

MAX_PAGES = 12
DECK_STYLE = "modern"
DECK_TEMPLATE_ID = "article-image-modern-v2"
FACT_LABELS = {
    "time": ("时间", "活动时间"),
    "location": ("地点", "活动地点"),
    "organizer": ("主办方", "组织方"),
}
FACT_QUESTIONS = {
    "time": "活动或作品的时间是什么？",
    "location": "活动或作品的地点在哪里？",
    "organizer": "主办方或作者是谁？",
}


def initialize(database):
    with database.transaction() as connection:
        connection.execute(
            """CREATE TABLE IF NOT EXISTS plans (
            id TEXT PRIMARY KEY,
            owner_session_id TEXT NOT NULL REFERENCES sessions(id),
            revision INTEGER NOT NULL DEFAULT 1 CHECK(revision >= 1),
            status TEXT NOT NULL DEFAULT 'draft'
                CHECK(status IN ('draft','needs_input','needs_confirmation','confirmed','failed')),
            raw_text TEXT NOT NULL,
            scenario TEXT NOT NULL CHECK(scenario IN ('poster','article_image')),
            style TEXT CHECK(style IN ('fresh','asymmetric','lively','elegant','modern','retro')),
            page_count INTEGER NOT NULL CHECK(page_count BETWEEN 1 AND 10),
            outline_json TEXT,
            plan_json TEXT,
            missing_json TEXT,
            questions_json TEXT,
            analysis_mode TEXT CHECK(analysis_mode IN ('mock','real')),
            confirmed_revision INTEGER CHECK(confirmed_revision = revision),
            confirmed_snapshot_json TEXT,
            last_error_json TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE(id, owner_session_id)
            )"""
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS plans_owner_updated"
            " ON plans(owner_session_id, updated_at)"
        )
        columns = {row["name"] for row in connection.execute("PRAGMA table_info(plans)")}
        for column in ("missing_json", "questions_json"):
            if column not in columns:
                connection.execute(f"ALTER TABLE plans ADD COLUMN {column} TEXT")


def _row(connection, identifier, owner):
    row = connection.execute(
        "SELECT * FROM plans WHERE id=? AND owner_session_id=?", (identifier, owner)
    ).fetchone()
    if row is None:
        raise ApiError(404, "NOT_FOUND", "未找到当前会话的规划")
    return row


def _revision_matches(row, expected):
    require(
        row["revision"] == expected,
        409,
        "PLAN_REVISION_CONFLICT",
        "规划已被修改，请重新载入后再操作",
        {"currentRevision": row["revision"]},
    )


def payload(row):
    return {
        "id": row["id"],
        "revision": row["revision"],
        "status": row["status"],
        "rawText": row["raw_text"],
        "scenario": row["scenario"],
        "style": row["style"],
        "pageCount": row["page_count"],
        "outline": json.loads(row["outline_json"]) if row["outline_json"] else [],
        "plan": json.loads(row["plan_json"]) if row["plan_json"] else None,
        "missing": json.loads(row["missing_json"]) if row["missing_json"] else [],
        "questions": json.loads(row["questions_json"]) if row["questions_json"] else [],
        "analysisMode": row["analysis_mode"],
        "confirmedRevision": row["confirmed_revision"],
        "createdAt": row["created_at"],
        "updatedAt": row["updated_at"],
        "lastError": json.loads(row["last_error_json"]) if row["last_error_json"] else None,
    }


def create(service, owner, payload_model):
    identifier, stamp = str(uuid4()), now()
    style = payload_model.style or (
        DECK_STYLE if payload_model.scenario == "article_image" else None
    )
    with service.db.transaction() as connection:
        connection.execute(
            "INSERT INTO plans(id,owner_session_id,revision,status,raw_text,scenario,style,"
            "page_count,created_at,updated_at) VALUES (?,?,1,'draft',?,?,?,?,?,?)",
            (identifier, owner, payload_model.raw_text, payload_model.scenario,
             style, payload_model.page_count, stamp, stamp),
        )
        return payload(_row(connection, identifier, owner))


def list_plans(service, owner):
    with service.db.transaction() as connection:
        rows = connection.execute(
            "SELECT * FROM plans WHERE owner_session_id=? ORDER BY updated_at DESC LIMIT 50",
            (owner,),
        ).fetchall()
    return {"items": [payload(row) for row in rows]}


def get_plan(service, owner, identifier):
    with service.db.transaction() as connection:
        return payload(_row(connection, identifier, owner))


def update(service, owner, identifier, payload_model):
    with service.db.transaction() as connection:
        row = _row(connection, identifier, owner)
        _revision_matches(row, payload_model.expected_revision)
        outline = (
            [item.model_dump(by_alias=True) for item in payload_model.outline]
            if payload_model.outline is not None
            else None
        )
        if outline is not None:
            require(
                len(outline) == (payload_model.page_count or row["page_count"]),
                422,
                "PLAN_INVALID",
                "大纲页数必须与计划页数一致",
                {"outlinePages": len(outline)},
            )
            outline_json = json.dumps(outline, ensure_ascii=False)
        elif payload_model.page_count is not None or payload_model.raw_text is not None:
            # A different page count or source text invalidates the old outline.
            outline_json = None
        else:
            outline_json = row["outline_json"]
        connection.execute(
            "UPDATE plans SET revision=revision+1, status='draft', outline_json=?,"
            " style=COALESCE(?, style), page_count=COALESCE(?, page_count),"
            " raw_text=COALESCE(?, raw_text),"
            " plan_json=NULL, missing_json=NULL, questions_json=NULL,"
            " analysis_mode=NULL, confirmed_revision=NULL,"
            " confirmed_snapshot_json=NULL, last_error_json=NULL, updated_at=?"
            " WHERE id=?",
            (
                outline_json,
                payload_model.style,
                payload_model.page_count,
                payload_model.raw_text,
                now(),
                identifier,
            ),
        )
        return payload(_row(connection, identifier, owner))


# ---------------------------------------------------------------- generation


def _label_value(raw, labels):
    for label in labels:
        match = re.search(rf"{label}\s*[：:]\s*([^。\n]+)", raw)
        if match and match.group(1).strip():
            return match.group(1).strip()
    return ""


def _sentences(text):
    parts = re.split(r"(?<=[。！？!?])", text)
    return [part.strip() for part in parts if part.strip()]


def _body_source(raw):
    """Everything after the 正文 label, so later sentences are not dropped."""
    match = re.search(r"正文\s*[：:]\s*(.+)", raw, re.S)
    if match and match.group(1).strip():
        return match.group(1).strip()
    return raw


def _page_chunks(text, page_count, capacity):
    """Distribute sentences across pages, keeping every page within capacity."""
    pieces = []
    for sentence in _sentences(text):
        if len(sentence) > capacity:
            pieces.extend(
                sentence[start:start + capacity] for start in range(0, len(sentence), capacity)
            )
        else:
            pieces.append(sentence)
    if not pieces:
        return [""] * page_count
    if len(pieces) <= page_count:
        return pieces + [""] * (page_count - len(pieces))
    total = sum(len(piece) for piece in pieces)
    target = max(1, -(-total // page_count))
    chunks, current = [], ""
    for piece in pieces:
        if current and (len(current) + len(piece) > capacity or len(current) >= target):
            chunks.append(current)
            current = piece
        else:
            current += piece
    if current:
        chunks.append(current)
    if len(chunks) > page_count:
        raise ApiError(422, "PLAN_INVALID", "资料超过所选页数容量，请增加页数或精简原文",
                       {"pages": page_count, "chunks": len(chunks)})
    chunks += [""] * (page_count - len(chunks))
    return chunks


def _template_for(service, scenario, style, title_capacity_need):
    if scenario == "article_image" and style == DECK_STYLE:
        try:
            return service.template(DECK_TEMPLATE_ID)
        except TemplateNotFoundError:
            pass
    for candidate_style in (style, None):
        items = service.catalog.list_templates(scenario=scenario, style=candidate_style).items
        for item in items:
            document = service.template(item.id)
            if document["fields"]["title"]["maxChars"] >= title_capacity_need:
                return document
        if items:
            return service.template(items[0].id)
    raise ApiError(422, "PLAN_INVALID", "没有可用于该类型和风格的模板")


def _candidate_templates(service, scenario, style):
    """Candidates for the provider; the 16:9 deck is pinned to modern v2."""
    if scenario == "article_image" and style == DECK_STYLE:
        documents = [service.template(DECK_TEMPLATE_ID)]
    else:
        documents = [
            service.template(item.id)
            for item in service.catalog.list_templates(scenario=scenario, style=style).items
        ]
    return [
        {
            "id": document["id"],
            "scenario": document["scenario"],
            "style": document["style"],
            "titleMaxChars": document["fields"]["title"]["maxChars"],
            "bodyMaxChars": document["fields"]["body"]["maxChars"],
        }
        for document in documents
    ]


def _build_mock_plan(service, row):
    raw = row["raw_text"]
    scenario, style = row["scenario"], row["style"]
    title = _label_value(raw, ("标题",)) or _sentences(raw)[0][:40] or "未命名主题"
    body_source = _body_source(raw)
    template = _template_for(service, scenario, style, len(title))
    body_capacity = template["fields"]["body"]["maxChars"]
    title_capacity = template["fields"]["title"]["maxChars"]
    if len(title) > title_capacity:
        title = title[:title_capacity]
    outline = json.loads(row["outline_json"]) if row["outline_json"] else []
    page_count = row["page_count"]
    if outline:
        require(
            len(outline) == page_count,
            422,
            "PLAN_INVALID",
            "大纲页数与计划页数不一致，请重新生成大纲",
            {"outlinePages": len(outline)},
        )

    if outline:
        bodies = [item.get("body", "") for item in outline]
        titles = [item.get("title", "") or title for item in outline]
    else:
        chunks = _page_chunks(body_source, page_count, body_capacity)
        titles = [title[:title_capacity]] + [
            f"第 {index + 1} 页" for index in range(page_count - 1)
        ]
        bodies = chunks

    pages = []
    for index in range(page_count):
        if page_count == 1:
            kind = "cover"
        elif index == 0:
            kind = "cover"
        elif index == page_count - 1:
            kind = "closing"
        else:
            kind = "content"
        pages.append(
            PlanPage(
                index=index,
                kind=kind,
                title=titles[index],
                body=bodies[index],
                template_id=template["id"],
            ).model_dump(by_alias=True)
        )

    facts = []
    for fact_id, labels in FACT_LABELS.items():
        value = _label_value(raw, labels)
        if value:
            kind = "time" if fact_id == "time" else "location" if fact_id == "location" else "person"
            facts.append(PlanFact(id=fact_id, kind=kind, value=value).model_dump(by_alias=True))

    missing = [
        fact_id for fact_id, labels in FACT_LABELS.items()
        if not _label_value(raw, labels)
    ]
    warnings = []
    if missing:
        warnings.append("原文缺少时间、地点或主办方，请补充后再确认。")
    empty_content = [
        page["index"] for page in pages
        if page["kind"] == "content" and not page["body"].strip()
    ]
    if empty_content:
        missing.append("body")
        warnings.append("部分正文页没有内容，请补充资料、修改大纲或减少页数。")
    plan = {
        "title": title,
        "theme": PlanTheme(scenario=scenario, style=style).model_dump(by_alias=True),
        "pages": pages,
        "facts": facts,
        "warnings": warnings,
    }
    questions = [
        {"field": fact_id, "question": FACT_QUESTIONS[fact_id]}
        for fact_id in missing if fact_id in FACT_QUESTIONS
    ]
    if "body" in missing:
        questions.append(
            {"field": "body", "question": "部分正文页为空，请补充资料或减少页数。"}
        )
    return plan, missing, questions


def _validate_plan(service, plan, scenario, page_count, raw_text):
    try:
        document = PlanDocument.model_validate(plan)
    except ValidationError as exc:
        raise ApiError(422, "PLAN_INVALID", "规划结构不符合契约", {
            "issues": [
                {"path": ".".join(str(part) for part in error["loc"]), "type": error["type"]}
                for error in exc.errors()
            ]
        }) from None
    require(len(document.pages) == page_count, 422, "PLAN_INVALID", "规划页数与请求不一致")
    require([page.index for page in document.pages] == list(range(page_count)),
            422, "PLAN_INVALID", "页面序号必须从 0 连续")
    require(document.theme.scenario == scenario, 422, "PLAN_INVALID", "规划主题与请求不一致")
    for page in document.pages:
        try:
            template = service.template(page.template_id)
        except TemplateNotFoundError:
            raise ApiError(422, "PLAN_INVALID", "规划引用了不存在的模板",
                           {"templateId": page.template_id}) from None
        require(template["scenario"] == scenario, 422, "PLAN_INVALID",
                "模板与计划的作品类型不一致", {"templateId": page.template_id})
        errors = field_capacity_errors(template, {"title": page.title, "body": page.body})
        require(not errors, 422, "PLAN_INVALID", "页面文字超过模板容量",
                {"index": page.index, "fields": errors})
    for fact in document.facts:
        require(fact.value in raw_text, 422, "FACT_MISSING",
                "关键事实无法在原文中定位", {"factId": fact.id})
    return document


def _mode(service):
    return service.settings.llm_mode


async def generate(service, owner, identifier, expected_revision):
    # Read the immutable inputs in a short transaction, then build the plan
    # outside it: a real provider may take up to its configured timeout and must
    # not hold the SQLite writer lock.
    with service.db.transaction() as connection:
        row = _row(connection, identifier, owner)
        _revision_matches(row, expected_revision)
        require(row["status"] in {"draft", "needs_input", "needs_confirmation", "failed"},
                409, "PLAN_NOT_READY", "当前状态不能重新生成规划")
        snapshot = dict(row)
    outline_input = json.loads(snapshot["outline_json"]) if snapshot["outline_json"] else []
    if _mode(service) == "real":
        provider = RealPlanProvider()
        result = await provider.generate(
            {
                "rawText": snapshot["raw_text"],
                "scenario": snapshot["scenario"],
                "style": snapshot["style"],
                "pageCount": snapshot["page_count"],
                "candidateTemplates": _candidate_templates(
                    service, snapshot["scenario"], snapshot["style"]
                ),
                "outline": outline_input,
            },
            service.settings,
        )
        plan, missing, questions = result["plan"], result["missing"], result["questions"]
        mode = "real"
    else:
        plan, missing, questions = _build_mock_plan(service, snapshot)
        mode = "mock"
    document = _validate_plan(service, plan, snapshot["scenario"], snapshot["page_count"],
                              snapshot["raw_text"])
    status = "needs_input" if missing else "needs_confirmation"
    outline = [
        {"title": page.title, "body": page.body} for page in document.pages
    ]
    # Apply only when the revision is still the one that was planned.
    with service.db.transaction() as connection:
        current = _row(connection, identifier, owner)
        require(current["revision"] == expected_revision, 409, "PLAN_REVISION_CONFLICT",
                "规划在生成期间被修改，请重新载入", {"currentRevision": current["revision"]})
        connection.execute(
            "UPDATE plans SET revision=revision+1, status=?, plan_json=?, outline_json=?,"
            " missing_json=?, questions_json=?, analysis_mode=?,"
            " confirmed_revision=NULL, confirmed_snapshot_json=NULL,"
            " last_error_json=NULL, updated_at=? WHERE id=? AND revision=?",
            (status, json.dumps(plan, ensure_ascii=False),
             json.dumps(outline, ensure_ascii=False),
             json.dumps(missing, ensure_ascii=False),
             json.dumps(questions, ensure_ascii=False),
             mode, now(), identifier, expected_revision),
        )
        return payload(_row(connection, identifier, owner))


def confirm(service, owner, identifier, payload_model):
    with service.db.transaction() as connection:
        row = _row(connection, identifier, owner)
        _revision_matches(row, payload_model.expected_revision)
        require(row["status"] == "needs_confirmation", 409, "PLAN_NOT_READY",
                "规划尚未生成或已确认，不能执行确认")
        plan = json.loads(row["plan_json"])
        document = _validate_plan(service, plan, row["scenario"], row["page_count"],
                                  row["raw_text"])
        known = {fact.id for fact in document.facts}
        provided = set(payload_model.confirmed_fact_ids)
        require(provided == known, 422, "FACT_MISSING", "请确认全部关键事实",
                {"missing": sorted(known - provided), "unknown": sorted(provided - known)})
        connection.execute(
            "UPDATE plans SET status='confirmed', confirmed_revision=revision,"
            " confirmed_snapshot_json=?, updated_at=? WHERE id=?",
            (json.dumps(plan, ensure_ascii=False, sort_keys=True), now(), identifier),
        )
        return payload(_row(connection, identifier, owner))


def snapshot(service, owner, identifier):
    with service.db.transaction() as connection:
        row = _row(connection, identifier, owner)
        require(row["status"] == "confirmed" and row["confirmed_revision"] == row["revision"],
                409, "CONFIRMATION_STALE", "确认已失效，请重新生成并确认")
        return {
            "planId": row["id"],
            "revision": row["revision"],
            "confirmedRevision": row["confirmed_revision"],
            "snapshot": json.loads(row["confirmed_snapshot_json"]),
        }
