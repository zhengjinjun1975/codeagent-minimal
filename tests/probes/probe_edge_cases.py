# -*- coding: utf-8 -*-
"""probe_edge_cases.py — 补边界：中文路径、深路径、并发 journal、空响应

这些是"真实客户环境里最先炸"的几类，之前的边界探针没覆盖：
  E1 中文路径写读（编码/路径处理）
  E2 深层嵌套路径（长度 ~200，不触 Windows MAX_PATH）
  E3 并发写 journal 不丢事件、seq 不重复
  E4 空内容/None 写入不崩（要么明确拒绝，要么写空文件）
"""
import os
import sys
import tempfile
import threading

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "agents", "code", "code-runloop"))

import run_journal as RJ  # noqa: E402
import tools  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (("  " + str(detail)[:180]) if detail else ""))
    if not cond:
        FAILS.append(name)


def main():
    d = tempfile.mkdtemp(prefix="edge-")

    # E1 中文路径
    p1 = os.path.join(d, "中文目录", "测试文件.py")
    r1 = tools.write(p1, "x = 1\n")
    ok1 = r1.get("status") == "ok" and os.path.exists(p1)
    check("E1 中文路径可写", ok1, r1.get("reason") or r1.get("status"))

    # E2 深层路径
    deep = os.path.join(d, *(["lvl%02d" % i for i in range(12)]), "deep.py")
    r2 = tools.write(deep, "y = 2\n")
    check("E2 深路径可写", r2.get("status") == "ok" and os.path.exists(deep), r2.get("status"))

    # E3 并发 journal
    rid = RJ.new_run("concurrency")
    errs = []

    def worker(i):
        try:
            for k in range(10):
                RJ.append(rid, "step", tool="w%d-%d" % (i, k), ok=True)
        except Exception as exc:
            errs.append(str(exc))

    ts = [threading.Thread(target=worker, args=(i,)) for i in range(4)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    ev = RJ.timeline(rid)
    seqs = [e.get("seq") for e in ev]
    steps = [e for e in ev if e.get("kind") == "step"]
    check("E3 并发不抛异常", not errs, errs[:2])
    check("E3 事件不丢（40 条 step）", len(steps) == 40, len(steps))
    check("E3 seq 无重复", len(seqs) == len(set(seqs)), "dup=%d" % (len(seqs) - len(set(seqs))))

    # E4 空内容
    p4 = os.path.join(d, "empty.txt")
    r4 = tools.write(p4, "")
    check("E4 空内容不崩", r4.get("status") in ("ok", "error"), r4.get("status"))

    print("\n%s %d/%d" % ("OK" if not FAILS else "FAILED", 6 - len(FAILS), 6))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
