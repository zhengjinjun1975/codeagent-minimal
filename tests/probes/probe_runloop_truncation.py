# -*- coding: utf-8 -*-
"""probe_runloop_truncation.py — 输出被截断时必须降级（P1-1）

现象（2026-11-20 实测）：模型每轮想输出整份文件，在 44k 字符处被截断，
run_loop 只是重放同一句提示，模型原样重试到 max_iterations，零文件改动。

期望：连续两次 finish_reason=length 后，必须切换到"只允许一个最小 edit"的降级提示，
并在 trace 里留 length_degrade 事件；最终失败原因要说"输出被截断"，不能只说"达到上限"。
"""
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "agents", "code", "code-runloop"))

import run_loop as RL  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (("  " + str(detail)[:160]) if detail else ""))
    if not cond:
        FAILS.append(name)


def main():
    tmp = tempfile.mkdtemp(prefix="trunc-")
    target = os.path.join(tmp, "x.py")
    with open(target, "w", encoding="utf-8") as fh:
        fh.write("x = 1\n")

    def fake(_msgs):
        return {"content": "A" * 5000, "finish_reason": "length"}

    trace = []
    res = RL.run_loop("改这个文件", target_path=target, output_dir=tmp,
                      verify="echo ok", llm_generate=fake, max_iterations=4,
                      trace=trace, allow_skip_verify=True)
    stages = [t.get("stage") for t in trace if isinstance(t, dict)]
    check("T1 出现 length_degrade 事件", "length_degrade" in stages, stages)
    check("T2 结果不宣称成功", not res.get("ok"), res.get("error") or res.get("summary"))
    reason = str(res.get("error") or res.get("reason") or "")
    check("T3 失败原因提到截断", "截断" in reason or "length" in reason.lower(), reason[:80])

    print("\n%s %d/%d" % ("OK" if not FAILS else "FAILED", 3 - len(FAILS), 3))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
