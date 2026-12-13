# -*- coding: utf-8 -*-
"""probe_failure_lessons.py — 失败教训台账 + 重复改动熔断（精度）

依据：TraceCoder（arXiv:2602.06875）里"迭代修复"单独贡献 65.61% 相对提升，
其中关键两项是**从历史失败中提炼教训**与**避免重复无效修复**。

期望：
  L1 同一处 edit 在失败后原样重发 → 被拒执行（duplicate_edit）
  L2 失败消息里带"已试过的要点"，模型下一轮能看到
  L3 换改法后能收敛，结果 ok 且 lessons 有记录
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
    print(("PASS " if cond else "FAIL ") + name + (("  " + str(detail)[:200]) if detail else ""))
    if not cond:
        FAILS.append(name)


def _call(obj):
    return {"content": "<tool_call>%s</tool_call>" % json.dumps(obj, ensure_ascii=False),
            "finish_reason": "stop"}


def _seq_fake(seq, seen, state):
    """按固定序列回放模型消息，记录每轮 prompt 供 L2 断言。"""
    def fake(messages):
        seen.append(str(messages[-1].get("content") or ""))
        i = min(state["i"], len(seq) - 1)
        state["i"] += 1
        return seq[i]
    return fake


def _lessons_scenario():
    """L1-L3：同一 edit 原样重发被熔断、失败教训进 prompt、换改法后收敛。"""
    d = tempfile.mkdtemp(prefix="lessons-")
    f = os.path.join(d, "v.py")
    with open(f, "w", encoding="utf-8") as fh:
        fh.write("VALUE = 0\n")
    # DoD：值必须等于 2
    verify = '"%s" -c "import runpy,sys; d=runpy.run_path(r\'%s\'); sys.exit(0 if d[\'VALUE\']==2 else 1)"' % (
        sys.executable, f)

    wrong = _call({"name": "edit", "args": {"path": f, "old": "VALUE = 0", "new": "VALUE = 1"}})
    right = _call({"name": "edit", "args": {"path": f, "old": "VALUE = 1", "new": "VALUE = 2"}})
    done = {"content": "改完了。", "finish_reason": "stop"}
    seq = [wrong, done, wrong, done, right, done]

    seen = []
    res = RL.run_loop("把 VALUE 改成 2", target_path=f, output_dir=d, verify=verify,
                      llm_generate=_seq_fake(seq, seen, {"i": 0}),
                      max_iterations=10, max_verify_failures=3)

    dups = [t for t in (res.get("tool_log") or []) if t.get("status") == "duplicate_edit"]
    check("L1 重复改动被熔断", len(dups) >= 1, "dups=%d" % len(dups))
    check("L2 失败消息带已试要点", any("已试过且失败的要点" in p for p in seen),
          [p[:60] for p in seen if "失败" in p][:2])
    check("L3 换改法后收敛", bool(res.get("ok")) and "VALUE = 2" in open(f, encoding="utf-8").read(),
          {"ok": res.get("ok"), "reason": res.get("reason")})


def _hint_scenario():
    """L4：失败分类给出具体动作建议，避免"加油再试一次"这种空话。"""
    import failclass as FC
    cases = {"SyntaxError: invalid syntax": "语法",
             "ModuleNotFoundError: No module named 'x'": "导入",
             "AssertionError: 1 != 2": "断言",
             "0 blocks failed to match": "old"}
    bad = {k: FC.hint(k) for k, want in cases.items() if want not in FC.hint(k)}
    check("L4 失败建议按类给出", not bad, bad)


def _repro_fake(f2, seen, state):
    """首轮换一个 edit，之后回「好了」；记录 prompt 供 L5 断言。"""
    def fake(msgs):
        seen.append(str(msgs[-1].get("content") or ""))
        state["i"] += 1
        if state["i"] == 1:
            return {"content": "<tool_call>%s</tool_call>" % json.dumps(
                {"name": "edit", "args": {"path": f2, "old": "R = 0", "new": "R = 1"}}),
                "finish_reason": "stop"}
        return {"content": "好了", "finish_reason": "stop"}
    return fake


def _repro_scenario():
    """L5：失败输出里有 pytest 用例 id 时给出最小复现命令。"""
    d = tempfile.mkdtemp(prefix="repro-")
    f = os.path.join(d, "r.py")
    open(f, "w", encoding="utf-8").write("R = 0\n")
    seen = []
    verify = ('"%s" -c "print(\'FAILED tests/test_x.py::test_y - AssertionError\');'
              'raise SystemExit(1)"' % sys.executable)
    RL.run_loop("改 R", target_path=f, output_dir=d, verify=verify,
                llm_generate=_repro_fake(f, seen, {"i": 0}),
                max_iterations=4, max_verify_failures=2)
    check("L5 给最小复现命令", any("先单独跑这一条" in s for s in seen),
          [s[:80] for s in seen[:2]])


def main():
    _lessons_scenario()
    _hint_scenario()
    _repro_scenario()
    print("\n%s %d/%d" % ("OK" if not FAILS else "FAILED", 5 - len(FAILS), 5))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
