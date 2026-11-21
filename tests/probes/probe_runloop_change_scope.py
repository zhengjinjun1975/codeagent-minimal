# -*- coding: utf-8 -*-
"""probe_runloop_change_scope.py — 编码任务过小/不受控的守卫

背景（2026-11-21 实测）：任务「给 add 加参数校验并返回和」，模型只写 `def add(a,b): pass`，
DoD 只编译 → ok=True。先红后绿能挡"没行为变化"，但挡不住"改动过小但行为碰巧对"
和"改到了不该改的文件"。

期望：
  S1 require_min_change=3，模型只改 1 行 → 判失败，reason 说明"改动过小"
  S2 expect_paths 限定目录，模型写到别处 → 判失败，reason 说明"越界"
  S3 正常足量改动 + 在范围内 → 判成功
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


def _writer(path, body):
    def fake(_m):
        return {"content": '<tool_call>{"name":"write","args":{"path":"%s","content":"%s"}}</tool_call>'
                           % (path.replace("\\", "\\\\"), body.replace("\n", "\\n").replace('"', '\\"')),
                "finish_reason": "stop"}
    return fake


def main():
    d = tempfile.mkdtemp(prefix="scope-")
    f = os.path.join(d, "a.py")
    with open(f, "w", encoding="utf-8") as fh:
        fh.write("x = 1\ny = 2\nz = 3\n")

    # S1 只改一行 < 要求 3 行
    r1 = RL.run_loop("改三行", target_path=f, output_dir=d, verify="echo ok",
                     llm_generate=_writer(f, "x = 1\ny = 2\nz = 99\n"),
                     max_iterations=2, allow_skip_verify=True, require_min_change=3)
    check("S1 改动过小判失败", not r1.get("ok") and "过小" in str(r1.get("reason")),
          r1.get("reason"))

    # S2 写到允许范围之外
    other = os.path.join(d, "other.py")
    r2 = RL.run_loop("改文件", target_path=f, output_dir=d, verify="echo ok",
                     llm_generate=_writer(other, "a = 1\nb = 2\nc = 3\n"),
                     max_iterations=2, allow_skip_verify=True,
                     expect_paths=[f])
    check("S2 越界改动判失败", not r2.get("ok") and "越界" in str(r2.get("reason")),
          r2.get("reason"))

    # S3 足量且范围内
    r3 = RL.run_loop("改三行", target_path=f, output_dir=d, verify="echo ok",
                     llm_generate=_writer(f, "x = 10\ny = 20\nz = 30\n"),
                     max_iterations=2, allow_skip_verify=True,
                     require_min_change=3, expect_paths=[f])
    check("S3 正常改动判成功", bool(r3.get("ok")), r3.get("reason"))

    print("\n%s %d/%d" % ("OK" if not FAILS else "FAILED", 3 - len(FAILS), 3))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
