# -*- coding: utf-8 -*-
"""probe_runloop_protocol_repair.py — 工具调用协议坏掉时要能修回来

真实现象（2026-11-20，真实任务）：模型连发三次坏标签（`<invoke name=...>` 结构缺闭合），
run_loop 直接熔断："工具调用格式连续 3 次不可解析…这不是任务难度问题，是输出协议问题"。
但它其实还有一条没走：让模型按原生 JSON 协议重发一次。

期望：
  P1 第一次格式坏 → 回喂"请只输出 <tool_call>{...}</tool_call> 的 JSON"，不下结论
  P2 模型按 JSON 重发后能执行并落盘
  P3 trace 里有 protocol_repair 事件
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


def main():
    tmp = tempfile.mkdtemp(prefix="proto-")
    target = os.path.join(tmp, "y.py")
    with open(target, "w", encoding="utf-8") as fh:
        fh.write("y = 1\n")

    replies = [
        {"content": '<invoke name="write"><parameter name="path">%s' % target,
         "finish_reason": "stop"},
        {"content": '<tool_call>{"name":"write","args":{"path":"%s","content":"y = 2\\n"}}</tool_call>'
                    % target.replace("\\", "\\\\"),
         "finish_reason": "stop"},
    ]
    seen = {"n": 0}

    def fake(_msgs):
        i = min(seen["n"], len(replies) - 1)
        seen["n"] += 1
        return replies[i]

    trace = []
    res = RL.run_loop("把 y 改成 2", target_path=target, output_dir=tmp,
                      verify="echo ok", llm_generate=fake, max_iterations=5,
                      trace=trace, allow_skip_verify=True)
    stages = [t.get("stage") for t in trace if isinstance(t, dict)]
    with open(target, encoding="utf-8") as fh:
        body = fh.read()

    repaired = ("protocol_repair" in stages) or ("tool_format_error" in stages)
    check("P3 trace 有格式修复事件", repaired, stages)
    hint = RL.FORMAT_FIX_HINT
    check("P3 修复提示给了 JSON 兜底写法", '"name"' in hint and "tool_call" in hint, hint[-120:])
    check("P2 修好后真落盘", body.strip() == "y = 2", body)
    check("P1 最终判成功", bool(res.get("ok")), res.get("error") or res.get("reason"))

    print("\n%s %d/%d" % ("OK" if not FAILS else "FAILED", 3 - len(FAILS), 3))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
