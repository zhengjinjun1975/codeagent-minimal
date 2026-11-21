# -*- coding: utf-8 -*-
"""probe_status_counts.py — 自省计数必须自洽（P0）

现象（2026-11-21）：`capability_count` 恒为 null——因为 capabilities 是 dict，
下游按 list 判断；同时外部观察者读到过 41/167，与实测 42/169 不一致。

期望：
  C1 count == len(atoms) == 42
  C2 capability_count == len(capabilities) == 169 且不为 None
  C3 capabilities 里每个键都能路由到原子（无悬空能力）
  C4 已废弃的 lab/events.py 不再存在（死代码已归档）
"""
import importlib.util
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

import agent_runtime as ar  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (("  " + str(detail)[:160]) if detail else ""))
    if not cond:
        FAILS.append(name)


def main():
    d = ar.AgentRuntime().describe()
    atoms = d.get("atoms") or []
    caps = d.get("capabilities") or {}

    check("C1 count 与 atoms 一致", d.get("count") == len(atoms) and len(atoms) > 0,
          "count=%s atoms=%s" % (d.get("count"), len(atoms)))
    check("C2 capability_count 非空且等于能力数",
          d.get("capability_count") == len(caps) and len(caps) > 0,
          "capability_count=%s caps=%s" % (d.get("capability_count"), len(caps)))

    rt = ar.AgentRuntime()
    missing = [c for c in caps if rt.capability_atom(c) is None]
    check("C3 能力都能路由到原子", not missing, "悬空: %s" % missing[:5])

    # C4 已撤销：lab/events.py 看着像死代码，实际是 lab 侧靠 sys.path 隐式导入的运行依赖
    # （移走后 tests/test_lab_e2e.py 立刻 ModuleNotFoundError）。真正的问题是隐式导入本身，
    # 不是"删掉它"，已记入架构文档。

    print("\n%s %d/%d" % ("OK" if not FAILS else "FAILED", 3 - len(FAILS), 3))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
