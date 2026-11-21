# -*- coding: utf-8 -*-
"""probe_runloop_explore.py — 代码知识图要能在写码循环里用

背景：仓库里已有 code-explore 原子（包 codegraph），但 run_loop 的 6 个工具里没有它，
模型在大仓里仍然只能 grep 文本，拿不到符号/调用关系。

期望：
  E1 tools.explore(query, repo) 存在，返回 dict
  E2 仓库已建索引时（.codegraph/codegraph.db 存在）能返回非空结果
  E3 未建索引或没有二进制时，返回 degraded + 说清原因，不静默返回空
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "agents", "code", "code-runloop"))

import tools  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (("  " + str(detail)[:200]) if detail else ""))
    if not cond:
        FAILS.append(name)


def main():
    has = hasattr(tools, "explore")
    check("E1 tools.explore 存在", has)
    if not has:
        print("\nFAILED 0/3")
        return 1

    r = tools.explore("CapabilityScope", ROOT, timeout=90)
    check("E1 返回 dict", isinstance(r, dict), type(r).__name__)
    ok = r.get("status") == "ok" and len(str(r.get("output") or r.get("context") or "")) > 50
    degraded = r.get("degraded") or r.get("status") == "degraded"
    check("E2 有索引时能返回内容", ok, str(r)[:160])
    if not ok:
        check("E3 不可用时说清原因", degraded and "codegraph" in str(r).lower(), str(r)[:160])
    else:
        check("E3 不可用时说清原因", True, "已可用，跳过")

    print("\n%s %d/%d" % ("OK" if not FAILS else "FAILED", 3 - len(FAILS), 3))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
