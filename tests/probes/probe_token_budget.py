# -*- coding: utf-8 -*-
"""probe_token_budget.py — token 预算硬闸

为什么：无头调用没人盯，模型可能在同一任务上反复重试，成本线性涨；
调用方必须能说"最多花这么多"。

期望：
  B1 超预算即中止，failure_class=budget
  B2 预算内不误杀
  B3 未给预算时行为不变
"""
import json
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "agents", "code", "code-runloop"))
sys.path.insert(0, ROOT)

import run_loop as RL  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (("  " + str(detail)[:180]) if detail else ""))
    if not cond:
        FAILS.append(name)


def _box():
    d = tempfile.mkdtemp(prefix="budget-")
    f = os.path.join(d, "b.py")
    open(f, "w", encoding="utf-8").write("B = 0\n")
    return d, f


def _run(f, d, budget, usage=500):
    n = {"i": 0}

    def fake(_m):
        n["i"] += 1
        if n["i"] == 1:
            return {"content": "<tool_call>%s</tool_call>" % json.dumps(
                {"name": "edit", "args": {"path": f, "old": "B = 0", "new": "B = 1"}}),
                "finish_reason": "stop", "usage": {"total_tokens": usage}}
        return {"content": "好了。", "finish_reason": "stop",
                "usage": {"total_tokens": usage}}
    return RL.run_loop("改 B", target_path=f, output_dir=d, verify='"{}" -c "print(1)"'.format(sys.executable),
                       llm_generate=fake, max_iterations=3, budget_tokens=budget)


def main():
    d, f = _box()
    r1 = _run(f, d, budget=100, usage=500)
    check("B1 超预算中止", (not r1.get("ok")) and r1.get("failure_class") == "budget", r1.get("reason"))

    d2, f2 = _box()
    r2 = _run(f2, d2, budget=10000, usage=100)
    check("B2 预算内不误杀", bool(r2.get("ok")), r2.get("reason"))

    d3, f3 = _box()
    r3 = _run(f3, d3, budget=0, usage=10 ** 6)
    check("B3 未给预算行为不变", bool(r3.get("ok")), r3.get("reason"))

    print("\n%s %d/%d" % ("OK" if not FAILS else "FAILED", 3 - len(FAILS), 3))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
