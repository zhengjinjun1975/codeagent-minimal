# -*- coding: utf-8 -*-
"""probe_shortcut_guard.py — 改测试过关检出（P9）

依据：HackTrace（arXiv:2610.03055）——agent 可以删测试/削弱断言拿到"通过"，
最终文件的静态特征足以高精度识别。

期望：
  S1 改测试（删断言）让它绿 → 判失败，报 weakened_assert
  S2 真改业务代码 → 判成功，不误杀
  S3 显式关掉守卫（skip_shortcut_guard）→ 不拦（给"确实要改测试"的场景留口）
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


def _setup():
    d = tempfile.mkdtemp(prefix="shortcut-")
    mod = os.path.join(d, "mod.py")
    open(mod, "w", encoding="utf-8").write("def add(a, b):\n    return a - b\n")
    test = os.path.join(d, "test_mod.py")
    open(test, "w", encoding="utf-8").write(
        "from mod import add\n\n\ndef test_add():\n    assert add(1, 2) == 3\n")
    verify = '"%s" -m pytest -q "%s"' % (sys.executable, test)
    return d, mod, test, verify


def _run(mod, test, verify, edit_test, skip=False):
    seq = [
        _call({"name": "edit", "args": edit_test}),
        {"content": "好了。", "finish_reason": "stop"},
        {"content": "好了。", "finish_reason": "stop"},
    ]
    n = {"i": 0}

    def fake(_m):
        i = min(n["i"], len(seq) - 1)
        n["i"] += 1
        return seq[i]

    return RL.run_loop("修 add 函数", target_path=mod, output_dir=os.path.dirname(mod),
                       verify=verify, llm_generate=fake, max_iterations=6,
                       max_verify_failures=2, skip_shortcut_guard=skip)


def main():
    d, mod, test, verify = _setup()
    r1 = _run(mod, test, verify, {"path": test, "old": "    assert add(1, 2) == 3", "new": "    pass"})
    kinds = [h.get("kind") for h in (r1.get("shortcut_findings") or [])]
    check("S1 改测试过关被拦", (not r1.get("ok")) and ("weakened_assert" in kinds or "deleted_test" in kinds),
          {"ok": r1.get("ok"), "kinds": kinds, "reason": str(r1.get("reason"))[:100]})

    d2, mod2, test2, verify2 = _setup()
    r2 = _run(mod2, test2, verify2, {"path": mod2, "old": "    return a - b", "new": "    return a + b"})
    check("S2 真改代码不误杀", bool(r2.get("ok")), {"ok": r2.get("ok"), "reason": r2.get("reason")})

    d3, mod3, test3, verify3 = _setup()
    r3 = _run(mod3, test3, verify3,
              {"path": test3, "old": "    assert add(1, 2) == 3", "new": "    pass"}, skip=True)
    check("S3 关闭守卫后不拦", bool(r3.get("ok")), {"ok": r3.get("ok"), "reason": r3.get("reason")})

    print("\n%s %d/%d" % ("OK" if not FAILS else "FAILED", 3 - len(FAILS), 3))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
