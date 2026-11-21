# -*- coding: utf-8 -*-
"""probe_history_compaction.py — 历史折叠（P3 第二步）

观察遮蔽只管"单条太长"，管不了"条数太多"。长任务里 history 单调增长，
最终仍会把上下文撑爆。这里验确定性折叠：超过 30 条后，中间长消息压成一行摘要，
保留头部（任务/复述）与尾部若干条。

期望：
  H1 多轮长输出后触发折叠（compacted_msgs >= 1）
  H2 history_msgs 仍可见，且任务能正常收尾
  H3 短任务不触发折叠（compacted_msgs == 0）
"""
import json
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "agents", "code", "code-runloop"))

import run_loop as RL  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (("  " + str(detail)[:180]) if detail else ""))
    if not cond:
        FAILS.append(name)


def _call(obj):
    return {"content": "<tool_call>%s</tool_call>" % json.dumps(obj, ensure_ascii=False),
            "finish_reason": "stop"}


def main():
    d = tempfile.mkdtemp(prefix="compact-")
    f = os.path.join(d, "c.py")
    with open(f, "w", encoding="utf-8") as fh:
        fh.write("c = 1\n")
    big_py = os.path.join(d, "big.py")
    with open(big_py, "w", encoding="utf-8") as fh:
        fh.write("print('y' * 3000)\n")

    long_call = _call({"name": "run", "args": {"cmd": '"%s" "%s"' % (sys.executable, big_py)}})
    write_call = _call({"name": "write", "args": {"path": f, "content": "c = 2\n"}})
    done = {"content": "已完成。", "finish_reason": "stop"}

    # 长任务：连续 18 轮长输出后收尾
    seq = [long_call] * 18 + [write_call, done]
    n = {"i": 0}

    def fake(_m):
        i = min(n["i"], len(seq) - 1)
        n["i"] += 1
        return seq[i]

    res = RL.run_loop("长任务", target_path=f, output_dir=d, verify="echo ok",
                      llm_generate=fake, max_iterations=20, allow_skip_verify=True)
    check("H1 触发历史折叠", (res.get("compacted_msgs") or 0) >= 1, res.get("compacted_msgs"))
    check("H2 history 长度可见且收尾正常", res.get("history_msgs", 0) > 30 and bool(res.get("ok")),
          "msgs=%s ok=%s" % (res.get("history_msgs"), res.get("ok")))

    # 短任务
    n2 = {"i": 0}
    short = [write_call, done]

    def fake2(_m):
        i = min(n2["i"], len(short) - 1)
        n2["i"] += 1
        return short[i]

    res2 = RL.run_loop("短任务", target_path=f, output_dir=d, verify="echo ok",
                       llm_generate=fake2, max_iterations=5, allow_skip_verify=True)
    check("H3 短任务不折叠", (res2.get("compacted_msgs") or 0) == 0, res2.get("compacted_msgs"))

    print("\n%s %d/%d" % ("OK" if not FAILS else "FAILED", 3 - len(FAILS), 3))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
