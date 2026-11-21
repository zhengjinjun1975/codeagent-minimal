# -*- coding: utf-8 -*-
"""probe_runloop_snapshot.py — 写盘快照/原子写/回滚验收（Hermes 写的探针）

S1 写前快照：tools.write(..., run_id=...) 在落盘前把原文件备份到 .codeagent/snapshots/<run_id>/
S2 原子写：os.replace 抛错时原文件字节不变
S3 回滚：tools.restore(run_id) 能把文件还原成写入前内容
S4 无快照时 restore 不报错，返回 missing 列表
"""
import os
import shutil
import sys
import tempfile
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "agents", "code", "code-runloop"))

import tools  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (("  " + str(detail)[:160]) if detail else ""))
    if not cond:
        FAILS.append(name)


def main():
    base = os.path.join(ROOT, ".probe_snap_test")
    shutil.rmtree(base, ignore_errors=True)
    os.makedirs(base)
    f = os.path.join(base, "a.txt")
    with open(f, "w", encoding="utf-8") as fh:
        fh.write("orig")

    run_id = "probe-snap"
    snap_root = os.path.join(ROOT, ".codeagent", "snapshots", run_id)
    shutil.rmtree(os.path.dirname(snap_root), ignore_errors=True)

    r = tools.write(f, "new", run_id=run_id)
    check("S1 写入成功", r.get("status") == "ok", r)
    with open(f, encoding="utf-8") as fh:
        check("S1 内容已更新", fh.read() == "new")
    snap_file = os.path.join(snap_root, ".probe_snap_test", "a.txt")
    check("S1 写前快照存在", os.path.exists(snap_file), snap_file)

    # S3 回滚
    rr = tools.restore(run_id)
    ok_restore = isinstance(rr, dict) and ".probe_snap_test/a.txt" in str(rr.get("restored"))
    with open(f, encoding="utf-8") as fh:
        back = fh.read()
    check("S3 回滚入口返回 restored", ok_restore, rr)
    check("S3 内容已还原", back == "orig", back)

    # S2 原子写：替换失败时原文件不变
    with mock.patch("os.replace", side_effect=OSError("disk full")):
        r2 = tools.write(f, "should-not-land", run_id=run_id + "-2")
    with open(f, encoding="utf-8") as fh:
        check("S2 替换失败时原文件不变", fh.read() == "orig", fh.read())
    check("S2 失败有明确状态", r2.get("status") != "ok", r2.get("status"))

    # S4 不存在的 run_id
    r3 = tools.restore("no-such-run")
    check("S4 不存在的快照不抛异常", isinstance(r3, dict) and r3.get("restored") == [], r3)

    shutil.rmtree(base, ignore_errors=True)
    shutil.rmtree(os.path.dirname(snap_root), ignore_errors=True)
    print("\n%s %d/%d" % ("OK" if not FAILS else "FAILED", 6 - len(FAILS), 6))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
