# -*- coding: utf-8 -*-
"""probe_independent_verifier.py — 独立验证者（P4）

依据：SWE-bench 7.8% 假阳性、29.6% 行为不符（arXiv:2503.15223）；Self-Correction
64.5% 自纠盲区（arXiv:2507.02778）。所以 DoD 绿之后要再过一道"另一个视角"。

期望：
  V1 复审反对 → 判失败，理由带反对意见
  V2 复审通过 → 判成功
  V3 复审抛异常 → fail-closed 判失败（不能因为复审坏了就放行）
  V4 复审返回非 JSON → 同样 fail-closed
"""
import json
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "agents", "code", "code-runloop"))
sys.path.insert(0, ROOT)

import run_loop as RL  # noqa: E402
import verifier as VF  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (("  " + str(detail)[:180]) if detail else ""))
    if not cond:
        FAILS.append(name)


def _run(judge):
    d = tempfile.mkdtemp(prefix="verif-")
    f = os.path.join(d, "v.py")
    with open(f, "w", encoding="utf-8") as fh:
        fh.write("v = 1\n")

    def fake(_m):
        return {"content": "<tool_call>%s</tool_call>"
                           % json.dumps({"name": "write", "args": {"path": f, "content": "v = 2\n"}}),
                "finish_reason": "stop"}

    def verifier(task, diff):
        return VF.review(task, diff, judge=judge)

    return RL.run_loop("把 v 改成 2", target_path=f, output_dir=d, verify="echo ok",
                       llm_generate=fake, max_iterations=2, allow_skip_verify=True,
                       independent_verifier=verifier)


def main():
    r1 = _run(lambda _p: '{"approve": false, "objections": ["只是改了常量，没有完成需求"]}')
    check("V1 反对则判失败", not r1.get("ok") and "独立验证" in str(r1.get("reason")),
          r1.get("reason"))

    r2 = _run(lambda _p: '{"approve": true, "objections": []}')
    check("V2 通过则判成功", bool(r2.get("ok")), r2.get("reason"))

    def boom(_p):
        raise RuntimeError("judge 挂了")
    r3 = _run(boom)
    check("V3 复审异常 fail-closed", not r3.get("ok"), r3.get("reason"))

    r4 = _run(lambda _p: "我觉得没问题")   # 非 JSON
    check("V4 非 JSON fail-closed", not r4.get("ok"), r4.get("reason"))

    print("\n%s %d/%d" % ("OK" if not FAILS else "FAILED", 4 - len(FAILS), 4))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
