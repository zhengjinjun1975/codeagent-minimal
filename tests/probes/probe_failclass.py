# -*- coding: utf-8 -*-
"""probe_failclass.py — 失败分类（P6 第二步）

期望：
  F1 常见失败原因能落到正确类别
  F2 未知原因落到 unknown（不瞎猜）
  F3 run_loop 失败结果带 failure_class
"""
import json
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "agents", "code", "code-runloop"))

import failclass  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (("  " + str(detail)[:160]) if detail else ""))
    if not cond:
        FAILS.append(name)


def main():
    cases = {
        "python 内联代码可绕过路径白名单：请改用 write/edit": "denied",
        "改动过小：实际变更 2 行 < 要求 3 行": "scope",
        "0 blocks failed to match(找不到该 old 字面量)": "edit_mismatch",
        "命令超时 30s": "timeout",
        "输出连续被截断": "truncation",
        "工具调用格式连续 3 次不可解析": "format",
        "独立验证未通过：只是改了常量": "verifier_rejected",
        "达到 max_iterations(8) 仍未完成": "budget",
        "DoD 没过": "verify_failed",
    }
    wrong = {k: failclass.classify(k) for k, v in cases.items() if failclass.classify(k) != v}
    check("F1 九类原因落点正确", not wrong, wrong)
    check("F2 未知原因归 unknown", failclass.classify("莫名其妙") == "unknown")

    # F3 接入 run_loop
    import run_loop as RL
    d = tempfile.mkdtemp(prefix="fc-")
    f = os.path.join(d, "f.py")
    open(f, "w", encoding="utf-8").write("f = 1\n")

    def fake(_m):
        return {"content": "我改好了。", "finish_reason": "stop"}

    res = RL.run_loop("改文件", target_path=f, output_dir=d, verify="echo ok",
                      llm_generate=fake, max_iterations=2)
    check("F3 失败结果带 failure_class", bool(res.get("failure_class")), res.get("failure_class"))

    print("\n%s %d/%d" % ("OK" if not FAILS else "FAILED", 3 - len(FAILS), 3))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
