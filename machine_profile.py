# -*- coding: utf-8 -*-
"""machine_profile.py — 摸清本机能力，别按"假设的机器"排活

用途：并行度、预算、执行器选择都该按实际机器定，而不是拍脑袋写 4。
注意：这里只读系统信息，不改任何东西。
"""
from __future__ import annotations

import os
import shutil

try:
    import psutil  # 可选
except ImportError:  # 没有 psutil 就用 stdlib 兜底
    psutil = None


def cores() -> int:
    return max(1, os.cpu_count() or 1)


def ram_gb() -> float:
    if psutil is not None:
        try:
            return round(psutil.virtual_memory().total / (1024 ** 3), 1)
        except Exception:  # fail-open: 取不到就报 0，调用方按未知处理
            return 0.0
    return 0.0


def recommend_parallel(cap: int = 4) -> int:
    """并行度：核数的一半，至少 1，最多 cap。

    为什么不是 = 核数：每个作业还会起子进程（pytest/编译器），拉满会把机器打到
    换页，实测比串行还慢。
    """
    return max(1, min(int(cap), cores() // 2))


def recommend_budget_tokens(per_task: int = 60000) -> int:
    """单任务 token 预算建议：机器只影响并行数，不影响单任务预算，这里给个统一默认。"""
    return int(per_task)


def profile() -> dict:
    return {
        "cores": cores(),
        "ram_gb": ram_gb(),
        "python": ".".join(str(x) for x in __import__("sys").version_info[:3]),
        "shell": "bash" if os.name != "nt" else "cmd",
        "has_wsl": bool(shutil.which("wsl.exe") or shutil.which("wsl")),
        "has_git": bool(shutil.which("git")),
        "recommend_parallel": recommend_parallel(),
    }


if __name__ == "__main__":
    import json
    print(json.dumps(profile(), ensure_ascii=False, indent=2))
