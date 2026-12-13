# -*- coding: utf-8 -*-
"""probe_write_safety.py — 写盘边界（本轮补齐）

  W1 目标是目录 → 明确"目标是目录"，不是底层 WinError
  W2 expect_sha 不符 → 拒绝且文件不变（防覆盖别人刚改的内容）
  W3 expect_sha 相符 → 正常写入
  W4 junction 指向白名单外 → 拒绝（realpath 归一是否真的挡住）
  W5 10 线程并发写同一文件 → 内容是某一次的完整版本，不出现交错/半截
  W6 -O 下 mcp_guard 自检仍执行（assert 换成显式 raise）
"""
import hashlib
import os
import subprocess
import sys
import tempfile
import threading

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "agents", "code", "code-runloop"))

import tools  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (("  " + str(detail)[:160]) if detail else ""))
    if not cond:
        FAILS.append(name)


def _dir_rejected(r):
    return r.get("status") == "error" and "目录" in str(r.get("reason"))


def _sha_kept_file(r, f):
    return r.get("status") == "error" and open(f, encoding="utf-8").read() == "v = 1\n"


def _sha_written(r, f):
    return r.get("status") == "ok" and "v = 2" in open(f, encoding="utf-8").read()


def _junction_blocked(r, outside):
    return r.get("status") == "error" and not os.path.exists(os.path.join(outside, "escape.txt"))


def _writer(target, errs, i):
    try:
        tools.write(target, "x = %d\n" % i)
    except Exception as exc:
        errs.append(str(exc))


def _race_clean(errs, body):
    return (not errs) and body.startswith("x = ") and body.endswith("\n") and body.count("x = ") == 1


def _selfcheck_ok(r):
    return r.returncode == 0 and "self-check OK" in (r.stdout or "")


def main():
    d = tempfile.mkdtemp(prefix="wsafe-")

    # W1
    ad = os.path.join(d, "adir")
    os.makedirs(ad)
    r1 = tools.write(ad, "x")
    check("W1 目录写入报清楚", _dir_rejected(r1), r1.get("reason"))

    # W2/W3
    f = os.path.join(d, "f.py")
    tools.write(f, "v = 1\n")
    good = hashlib.sha256(open(f, "rb").read()).hexdigest()
    r2 = tools.write(f, "v = 2\n", expect_sha="deadbeef")
    check("W2 sha 不符拒绝且不改文件", _sha_kept_file(r2, f), r2.get("reason"))
    r3 = tools.write(f, "v = 2\n", expect_sha=good)
    check("W3 sha 相符可写", _sha_written(r3, f), r3.get("status"))

    # W4 junction 逃逸
    inside = os.path.join(d, "in")
    outside = os.path.join(d, "out")
    os.makedirs(inside)
    os.makedirs(outside)
    link = os.path.join(inside, "jump")
    subprocess.run(["cmd", "/c", "mklink", "/J", link, outside], capture_output=True)
    r4 = tools.write(os.path.join(link, "escape.txt"), "pwn", roots=[inside])
    check("W4 junction 逃逸被拒", _junction_blocked(r4, outside), r4.get("reason"))

    # W5 并发写
    target = os.path.join(d, "race.py")
    tools.write(target, "x = 0\n")
    errs = []
    ts = [threading.Thread(target=_writer, args=(target, errs, i)) for i in range(10)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    body = open(target, encoding="utf-8").read()
    check("W5 并发写无交错/半截", _race_clean(errs, body), repr(body[:40]))

    # W6 -O 自检
    r6 = subprocess.run([sys.executable, "-O", os.path.join(ROOT, "mcp_guard.py")],
                        capture_output=True, text=True, encoding="utf-8")
    check("W6 -O 下自检仍执行", _selfcheck_ok(r6), (r6.stdout or "").strip()[:60])

    print("\n%s %d/%d" % ("OK" if not FAILS else "FAILED", 6 - len(FAILS), 6))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
