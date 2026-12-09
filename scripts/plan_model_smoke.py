"""Explicit opt-in live planning smoke test; never used by automated tests."""

import argparse
import asyncio
import json
import time

from app.config import load_settings
from app.providers.plan import RealPlanProvider


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--missing-time", action="store_true")
    args = parser.parse_args()
    time_field = "" if args.missing_time else "时间：2027年3月12日14:00。"
    data = {
        "rawText": f"标题：校园科学讲座。{time_field}地点：图书馆报告厅。主办方：校园科学社。"
        "正文：介绍本次讲座的背景与目标，分享科学阅读方法，展示三项校园实践，"
        "讨论学习中的常见问题，邀请同学交流，最后说明参与方式并感谢大家。",
        "scenario": "poster",
        "style": "fresh",
        "pageCount": 6,
        "outline": [],
        "candidateTemplates": [
            {
                "id": "poster-fresh-v1",
                "scenario": "poster",
                "style": "fresh",
                "titleMaxChars": 24,
                "bodyMaxChars": 160,
            }
        ],
    }
    started = time.monotonic()
    result = asyncio.run(RealPlanProvider().generate(data, load_settings()))
    expected = args.missing_time
    if ("time" in result["missing"]) != expected:
        raise SystemExit("缺失时间判断与输入不一致")
    if expected and not any(question["field"] == "time" for question in result["questions"]):
        raise SystemExit("缺少时间追问")
    if not expected and (
        result["missing"] or any(not page["body"].strip() for page in result["plan"]["pages"])
    ):
        raise SystemExit("完整资料未生成可确认的六页")
    print(
        json.dumps(
            {"seconds": round(time.monotonic() - started, 2), "result": result},
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
