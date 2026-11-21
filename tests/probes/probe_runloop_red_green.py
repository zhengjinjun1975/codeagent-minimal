# -*- coding: utf-8 -*-
"""probe_runloop_red_green.py — 先红后绿门：挡住"改动过小/假报成功"

现象（2026-11-20 实测）：任务「给 add 加参数校验并返回和」，模型只写 `def add(a,b): pass`，
DoD 是 py_compile → run_loop 返回 ok=True。需求没实现，系统报成功。

期望（require_transition=True 时）：
  G1 改造前验收必须失败（红），改造后通过（绿）→ 判成功，trace 有 red_green 记录
  G2 改造后仍失败 → 判失败（不能假绿）
  G3 改造前后都通过（没有行为变化）→ 判失败，理由说"没有行为变化"
"""
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "agents", "code", "code-runloop"))

import run_loop as RL  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (("  " + str(detail)[:200]) if detail else ""))
    if not cond:
        FAILS.append(name)


def _box(wrong=True):
    d = tempfile.mkdtemp(prefix="rg-")
    mod = os.path.join(d, "m.py")
    test = os.path.join(d, "t.py")
    with open(mod, "w", encoding="utf-8") as fh:
        fh.write("def add(a, b):\n    return a - b\n" if wrong else "def add(a, b):\n    return a + b\n")
    with open(test, "w", encoding="utf-8") as fh:
        fh.write("import m\nassert m.add(1, 2) == 3, '期望 3'\nprint('OK')\n")
    return d, mod, test


def _writer(mod, body):
    def fake(_msgs):
        return {"content": '<tool_call>{"name":"write","args":{"path":"%s","content":"%s"}}</tool_call>'
                           % (mod.replace("\\", "\\\\"), body.replace("\n", "\\n").replace('"', '\\"')),
                "finish_reason": "stop"}
    return fake


def main():
    py = '"%s"' % sys.executable

    # G1 真修好：红 → 绿
    d, mod, test = _box()
    tr = []
    res = RL.run_loop("把 add 改成加法", target_path=mod, output_dir=d,
                      verify="%s t.py" % py, llm_generate=_writer(mod, "def add(a, b):\n    return a + b\n"),
                      max_iterations=3, require_transition=True, trace=tr)
    stages = [t.get("stage") for t in tr]
    check("G1 红→绿判成功", bool(res.get("ok")), res.get("reason"))
    check("G1 trace 有 red_green", "red_green" in stages, stages[:12])

    # G2 写完还是错：红 → 红
    d2, mod2, _ = _box()
    res2 = RL.run_loop("把 add 改成加法", target_path=mod2, output_dir=d2,
                       verify="%s t.py" % py,
                       llm_generate=_writer(mod2, "def add(a, b):\n    return a * b\n"),
                       max_iterations=3, require_transition=True)
    check("G2 改后仍失败判失败", not res2.get("ok"), res2.get("reason"))

    # G3 没有行为变化：绿 → 绿
    d3, mod3, _ = _box(wrong=False)
    res3 = RL.run_loop("重构 add", target_path=mod3, output_dir=d3,
                       verify="%s t.py" % py,
                       llm_generate=_writer(mod3, "def add(a, b):\n    return a + b  # refactor\n"),
                       max_iterations=3, require_transition=True)
    reason3 = str(res3.get("reason") or "")
    check("G3 绿→绿判失败并说明", (not res3.get("ok")) and "行为" in reason3, reason3[:100])

    print("\n%s %d/%d" % ("OK" if not FAILS else "FAILED", 4 - len(FAILS), 4))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
