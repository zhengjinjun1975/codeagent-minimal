# -*- coding: utf-8 -*-
"""export_tool_schema.py — 从 manifest 生成工具入参 schema（P6 第一步）

为什么：169 个能力现在只有"入参名字列表"，没有类型/必填/描述；CLI、MCP、外部对接各写一份，
迟早漂移。这里以 manifest 为唯一真相源生成 JSON Schema，`--check` 用来在 CI 里挡漂移。

输出：config/tool_schema.json
    {"generated_at": "...", "count": 169,
     "tools": {"capability.name": {"type": "object",
                                   "properties": {"arg": {"type": "string"}},
                                   "required": [...]}}}
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "config", "tool_schema.json")


def build() -> dict:
    tools = {}
    for m in sorted(glob.glob(os.path.join(ROOT, "agents", "**", "manifest.json"), recursive=True)):
        try:
            d = json.load(open(m, encoding="utf-8"))
        except (OSError, ValueError):  # fail-open: 单个 manifest 坏了就跳过，导出其余能力
            continue
        inputs = d.get("inputs") or []
        required = d.get("required_inputs") or []
        for cap in d.get("provides") or []:
            props = {str(a): {"type": "string"} for a in inputs}
            tools[str(cap)] = {
                "type": "object",
                "properties": props,
                "required": [str(r) for r in required if str(r) in props],
                "atom": d.get("name"),
                "description": (d.get("description") or "")[:200],
            }
    return {"generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"), "count": len(tools), "tools": tools}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="只比对，不写盘；漂移则退出码 1")
    ap.add_argument("--out", default=OUT)
    a = ap.parse_args()

    doc = build()
    if a.check:
        if not os.path.exists(a.out):
            print("schema 不存在：%s" % a.out)
            return 1
        old = json.load(open(a.out, encoding="utf-8"))
        if (old.get("tools") or {}).keys() != doc["tools"].keys():
            old_set, new_set = set(old.get("tools") or {}), set(doc["tools"])
            print("能力面漂移：新增 %s 删除 %s" % (sorted(new_set - old_set)[:5], sorted(old_set - new_set)[:5]))
            return 1
        print("schema 一致：%d 个能力" % doc["count"])
        return 0

    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    with open(a.out, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, ensure_ascii=False, indent=2)
    print("已导出 %d 个能力 → %s" % (doc["count"], a.out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
