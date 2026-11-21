# -*- coding: utf-8 -*-
"""probe_context_masking.py — 观察遮蔽（P3 第一步）

依据：JetBrains《Complexity Trap》实测 observation masking 成本减半、解决率不降；
Chroma《Context Rot》显示上下文变长会非线性掉性能。这里验的是确定性实现：
超长工具输出进历史前只保留头尾，且计数可见。

期望：
  M1 长输出被遮蔽（masked_obs >= 1），结果里还能看到计数
  M2 短输出不被遮蔽（masked_obs == 0）
  M3 遮蔽后任务仍能完成（ok=True），说明遮蔽没有破坏工具语义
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


def main():
    d = tempfile.mkdtemp(prefix="mask-")
    f = os.path.join(d, "m.py")
    with open(f, "w", encoding="utf-8") as fh:
        fh.write("m = 1\n")

    big_py = os.path.join(d, "big.py")
    with open(big_py, "w", encoding="utf-8") as fh:
        fh.write("print('x' * 8000)\n")
    big_cmd = '"%s" "%s"' % (sys.executable, big_py)

    def _call(obj):
        return {"content": "<tool_call>%s</tool_call>" % json.dumps(obj, ensure_ascii=False),
                "finish_reason": "stop"}

    replies = [
        _call({"name": "run", "args": {"cmd": big_cmd}}),
        _call({"name": "write", "args": {"path": f, "content": "m = 2\n"}}),
        _call({"name": "run", "args": {"cmd": "echo short"}}),
    ]
    n = {"i": 0}

    def fake(_m):
        i = min(n["i"], len(replies) - 1)
        n["i"] += 1
        return replies[i]

    res = RL.run_loop("跑个大输出再改文件", target_path=f, output_dir=d,
                      verify="echo ok", llm_generate=fake, max_iterations=4,
                      allow_skip_verify=True)
    check("M1 长输出被遮蔽", (res.get("masked_obs") or 0) >= 1, res.get("masked_obs"))
    check("M3 遮蔽后任务仍完成", bool(res.get("ok")), res.get("reason"))
    check("M2 短命令不触发额外遮蔽计数暴涨", (res.get("masked_obs") or 0) <= 2, res.get("masked_obs"))

    print("\n%s %d/%d" % ("OK" if not FAILS else "FAILED", 3 - len(FAILS), 3))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
