# -*- coding: utf-8 -*-
"""probe_ownership.py — 改动来源可证

期望：
  O1 作业记录里有的文件 → 判 OK（退出码 0）
  O2 没有作业记录的文件 → 判 MISS（退出码 1）
  O3 --ext 只检查指定后缀
"""
import json
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
TOOL = os.path.join(ROOT, "tools", "ownership_check.py")

FAILS = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (("  " + str(detail)[:180]) if detail else ""))
    if not cond:
        FAILS.append(name)


def main():
    d = tempfile.mkdtemp(prefix="own-")
    covered = os.path.join(d, "covered.py")
    orphan = os.path.join(d, "orphan.py")
    other = os.path.join(d, "note.txt")
    for p in (covered, orphan, other):
        open(p, "w", encoding="utf-8").write("x = 1\n")

    # 伪造一条作业记录（只写 result.json，工具不关心怎么来的）
    jobs_root = os.path.join(ROOT, ".codeagent", "jobs", "probe-own-0001")
    os.makedirs(jobs_root, exist_ok=True)
    with open(os.path.join(jobs_root, "result.json"), "w", encoding="utf-8") as fh:
        json.dump({"ok": True, "data": {"files": [covered]}}, fh)

    r1 = subprocess.run([sys.executable, TOOL, "--files", covered], capture_output=True, text=True,
                        encoding="utf-8")
    check("O1 有记录判 OK", r1.returncode == 0 and "OK" in r1.stdout, r1.stdout[-120:])

    r2 = subprocess.run([sys.executable, TOOL, "--files", orphan], capture_output=True, text=True,
                        encoding="utf-8")
    check("O2 无记录判 MISS", r2.returncode == 1 and "MISS" in r2.stdout, r2.stdout[-120:])

    r3 = subprocess.run([sys.executable, TOOL, "--files", other, "--ext", ".py"],
                        capture_output=True, text=True, encoding="utf-8")
    check("O3 后缀过滤生效", "检查 0 个文件" in r3.stdout, r3.stdout[:80])

    print("\n%s %d/%d" % ("OK" if not FAILS else "FAILED", 3 - len(FAILS), 3))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
