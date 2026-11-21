# -*- coding: utf-8 -*-
"""failclass.py — 失败分类学（P6 第二步）

现状：失败统一叫 `degraded`，把"没钱了""格式坏了""被闸拦了"混在一张布尔里，
看日志的人无法判断该加预算、改提示词还是改权限。SWE-agent 的做法是给六种 exit reason，
每种对应不同补救；这里照这个思路做最小实现。

类别（稳定字符串，可被统计/告警消费）：
    denied           被审批/路径闸拒绝
    scope            改动越界或改动过小
    edit_mismatch    edit 的 old 找不到
    timeout          命令超时
    budget           轮数/预算耗尽
    truncation       输出被截断
    format           工具调用格式坏
    verify_failed    验收没过
    verifier_rejected 独立验证反对
    unknown          兜底
"""
from __future__ import annotations

_RULES = [
    ("denied", ("拒绝", "denied", "不在允许范围", "白名单")),
    ("scope", ("越界", "改动过小", "没有行为变化")),
    ("edit_mismatch", ("blocks failed to match", "找不到该 old")),
    ("timeout", ("超时", "timeout", "124")),
    ("truncation", ("截断", "length")),
    ("format", ("格式", "不可解析", "protocol")),
    ("verifier_rejected", ("独立验证",)),
    ("budget", ("max_iterations", "轮数", "预算")),
    ("verify_failed", ("DoD", "verify", "验收")),
]


_HINTS = {
    "syntax": "语法错误：先 `py_compile` 目标文件看行号，别整份重写。",
    "import": "导入/依赖问题：确认模块路径与依赖是否装了，别改业务逻辑。",
    "assert_logic": "断言失败：改逻辑，不要改测试或硬编码返回值。",
    "not_found": "old 文本对不上：重新 read 目标文件，复制精确片段（含缩进）。",
    "timeout": "超时：缩小命令范围或加超时，不要在超时上盲目重试。",
    "denied": "被闸拒绝：换成 write/edit 工具，不要绕。",
}


def hint(text: str) -> str:
    """按失败文本给一条具体动作建议（给模型看的，不是给人看的）。"""
    t = str(text or "").lower()
    if "syntaxerror" in t or "indentationerror" in t:
        return _HINTS["syntax"]
    if "modulenotfounderror" in t or "no module named" in t:
        return _HINTS["import"]
    if "assertionerror" in t or "assert " in t:
        return _HINTS["assert_logic"]
    if "failed to match" in t or "找不到该 old" in t:
        return _HINTS["not_found"]
    if "timeout" in t or "超时" in t:
        return _HINTS["timeout"]
    if "拒绝" in t or "denied" in t:
        return _HINTS["denied"]
    return ""


def classify(reason: str) -> str:
    text = str(reason or "")
    if not text:
        return "unknown"
    low = text.lower()
    for name, keys in _RULES:
        for k in keys:
            if k.lower() in low:
                return name
    return "unknown"
