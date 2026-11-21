# -*- coding: utf-8 -*-
"""review_check.py — 清单驱动审查（bug / 边界 / 安全）

用法：
    python tools/review_check.py --path x.py --kind security
    python tools/review_check.py --path x.py --kind bug --naive   # 对照组
参数：--temp（默认 0.1）、--json
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "agents", "code", "code-runloop"))
sys.path.insert(0, ROOT)

from capabilities.review.checklists import build_prompt  # noqa: E402


def _json_out(text: str) -> dict:
    m = re.search(r"\{.*\}", text or "", re.S)
    if not m:
        return {"findings": [], "parse_error": "输出不是 JSON"}
    try:
        d = json.loads(m.group(0))
        return d if isinstance(d, dict) else {"findings": []}
    except ValueError:
        return {"findings": [], "parse_error": "JSON 解析失败"}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--path", required=True)
    ap.add_argument("--kind", choices=["bug", "boundary", "security", "all"], default="bug")
    ap.add_argument("--naive", action="store_true")
    ap.add_argument("--temp", type=float, default=0.1)
    ap.add_argument("--max-chars", type=int, default=12000)
    a = ap.parse_args()

    text = open(a.path, encoding="utf-8", errors="replace").read()[:a.max_chars]
    prompt = build_prompt(a.kind, text, naive=a.naive)
    from llm import generate
    res = generate([{"role": "user", "content": prompt}], temp=a.temp, max_tokens=2000)
    if res.get("error"):
        print(json.dumps({"ok": False, "error": res["error"]}, ensure_ascii=False))
        return 1
    out = _json_out(res.get("content") or "")
    findings = out.get("findings") or []
    print(json.dumps({"ok": True, "kind": a.kind, "naive": a.naive, "count": len(findings),
                      "findings": findings, "parse_error": out.get("parse_error")},
                     ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
