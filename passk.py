# -*- coding: utf-8 -*-
"""passk.py — pass^k 口径（P4）

为什么：τ-bench 的结论是"单次成功 ≠ 可靠"，pass^8 可低到 <25%（arXiv:2406.12045）。
一次绿可能是运气；同一任务连跑 k 次全绿才算稳。

用法：
    res = run_k(lambda i: run_once(), k=3)
    res["stable"]  # True 表示 k 次全过
"""
from __future__ import annotations

from typing import Callable, List


def run_k(fn: Callable[[int], dict], k: int = 3) -> dict:
    """跑 k 次，要求每次返回 {ok: bool}。任一失败即 stable=False。"""
    k = max(1, int(k))
    runs: List[dict] = []
    for i in range(k):
        try:
            r = fn(i)
        except Exception as exc:
            r = {"ok": False, "reason": "第 %d 次异常：%s" % (i + 1, exc)}
        runs.append(r if isinstance(r, dict) else {"ok": bool(r)})
    passes = sum(1 for r in runs if r.get("ok"))
    return {"k": k, "passes": passes, "stable": passes == k,
            "pass_rate": round(passes / k, 3),
            "runs": [{"ok": bool(r.get("ok")), "reason": str(r.get("reason") or "")[:160]} for r in runs]}
