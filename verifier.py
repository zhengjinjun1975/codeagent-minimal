# -*- coding: utf-8 -*-
"""verifier.py — 独立验证者（P4）

为什么：SWE-bench 实证 7.8% 被判正确的 patch 过不了开发者测试、29.6% 行为与真值不同
（arXiv:2503.15223）；Self-Correction Bench 测出 64.5% 自纠盲区（arXiv:2507.02778）。
同一个模型既写又判，等于自己给自己判卷。这里把"复审"拆成独立一步。

设计：
  - 只给 diff + 任务描述，不给执行权（只读，不改盘）；
  - 输出必须是 JSON：{"approve": bool, "objections": [str]}；
  - 解析失败或调用异常 → **fail-closed**（approve=False），不猜"可能没问题"。
"""
from __future__ import annotations

import difflib
import json
import re
from typing import Callable, Optional


def build_diff(initial: str, final: str, path: str = "target", limit: int = 8000) -> str:
    """给独立验证者看的 diff（unified，带上限）。"""
    diff = list(difflib.unified_diff((initial or "").splitlines(),
                                     (final or "").splitlines(),
                                     fromfile=path + " (before)", tofile=path + " (after)", n=2))
    text = "\n".join(diff)
    return text[:limit]


def _extract_json(text: str) -> Optional[dict]:
    if not text:
        return None
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return None
    try:
        obj = json.loads(m.group(0))
        return obj if isinstance(obj, dict) else None
    except ValueError:  # fail-open: JSON 解析失败就当作没给结论，由调用方按 fail-closed 处理
        return None


def review(task: str, diff: str, judge: Optional[Callable[[str], str]] = None) -> dict:
    """独立复审。judge(prompt)->text；缺省用仓库 llm.generate。"""
    if not diff.strip():
        return {"approve": False, "objections": ["没有 diff，无法复审"], "raw": ""}
    prompt = (
        "你是独立代码复审者，只读不改。判断这份改动是否真正完成了任务，"
        "是否只是占位/改判分标准/改动过小。\n"
        "任务：%s\n\n改动：\n%s\n\n"
        "只输出 JSON：{\"approve\": true/false, \"objections\": [\"...\"]}"
        % (task, diff)
    )
    try:
        if judge is None:
            from llm import generate as _gen
            raw = _gen([{"role": "user", "content": prompt}], temp=0.0, max_tokens=800)
        else:
            raw = judge(prompt)
    except Exception as exc:  # fail-closed: 复审跑不起来就不放行（这是期望行为，不是吞错）
        return {"approve": False, "objections": ["复审调用失败：%s" % exc], "raw": ""}

    obj = _extract_json(str(raw))
    if obj is None:
        return {"approve": False, "objections": ["复审输出不是合法 JSON"], "raw": str(raw)[:300]}
    approve = bool(obj.get("approve"))
    objections = obj.get("objections") or []
    if not isinstance(objections, list):
        objections = [str(objections)]
    return {"approve": approve, "objections": [str(x)[:200] for x in objections][:5],
            "raw": str(raw)[:300]}
