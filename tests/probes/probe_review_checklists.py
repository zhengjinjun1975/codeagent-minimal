# -*- coding: utf-8 -*-
"""probe_review_checklists.py — 审查清单（结构面）

为什么只测结构：模型输出天然有波动，把"必须报出某条 bug"写进探针会变成 flaky。
真实验收见 docs/审查最优配置-20261121.md 的单次实跑记录（6/6 命中）。

期望：
  R1 三类清单都在，且条目数 >= 4
  R2 合并模式包含三类标题（bug/boundary/security）
  R3 提示词强制要求 evidence + JSON
  R4 naive 对照也要求 JSON（否则对比不公平）
  R5 非 JSON 输出被识别为 parse_error 而不是当成 0 命中
"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

from capabilities.review.checklists import CHECKLISTS, build_prompt  # noqa: E402
from tools.review_check import _json_out  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (("  " + str(detail)[:180]) if detail else ""))
    if not cond:
        FAILS.append(name)


def main():
    check("R1 三类清单齐备", set(CHECKLISTS) == {"bug", "boundary", "security"}
          and all(len(v) >= 4 for v in CHECKLISTS.values()), {k: len(v) for k, v in CHECKLISTS.items()})

    merged = build_prompt("all", "x = 1\n")
    check("R2 合并含三类标题", all(t in merged for t in ("【bug】", "【boundary】", "【security】")),
          merged[:80])
    check("R3 强约束 evidence+JSON", "evidence" in merged and "\"findings\"" in merged)

    naive = build_prompt("security", "x = 1\n", naive=True)
    check("R4 naive 也要求 JSON", "\"findings\"" in naive and "【" not in naive, naive[:60])

    bad = _json_out("这不是 JSON")
    check("R5 非 JSON 报 parse_error", bad.get("parse_error") and not bad.get("findings"), bad)

    print("\n%s %d/%d" % ("OK" if not FAILS else "FAILED", 5 - len(FAILS), 5))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
