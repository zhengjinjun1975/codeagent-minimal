# -*- coding: utf-8 -*-
"""probe_cli_lease.py — CLI 层租约（同一文件不许两个作业同时改）

期望：
  C1 第一个作业持租约时，第二个调用被拒（退出码 2，failure_class=lease）
  C2 作业结束后租约释放，可再次调用
  C3 --no-lease 可显式绕过（给"确实要并发"的场景留口，但必须自己写出来）
"""
import json
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
MAIN = os.path.join(ROOT, "agents", "code", "code-runloop", "main.py")
sys.path.insert(0, ROOT)

import lease  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (("  " + str(detail)[:200]) if detail else ""))
    if not cond:
        FAILS.append(name)


def _file():
    d = tempfile.mkdtemp(prefix="leasecli-")
    p = os.path.join(d, "l.py")
    open(p, "w", encoding="utf-8").write("L = 0\n")
    return p


def _call(path, *extra):
    return subprocess.run([sys.executable, MAIN, "--capability", "code.runloop",
                           "--task", "改 L", "--path", path,
                           "--verify", '"%s" -c "print(1)"' % sys.executable,
                           "--fake-model", "smoke", "--max-iterations", "1",
                           "--json-only"] + list(extra),
                          capture_output=True, text=True, encoding="utf-8", errors="replace")


def main():
    p = _file()
    held = lease.acquire(p, "someone-else", ttl=300)
    r1 = _call(p)
    ok_json = True
    try:
        doc = json.loads(r1.stdout)
    except Exception:
        doc, ok_json = {}, False
    check("C1 被占用时拒绝", held["ok"] and r1.returncode == 2 and ok_json
          and doc.get("failure_class") == "lease", {"rc": r1.returncode, "out": r1.stdout[:120]})
    lease.release(p, "someone-else")

    r2 = _call(p)
    check("C2 释放后可调用", r2.returncode == 0, {"rc": r2.returncode, "out": r2.stdout[:80]})

    lease.acquire(p, "someone-else", ttl=300)
    r3 = _call(p, "--no-lease")
    check("C3 显式 no-lease 可绕过", r3.returncode == 0, {"rc": r3.returncode})
    lease.release(p, "someone-else")

    print("\n%s %d/%d" % ("OK" if not FAILS else "FAILED", 3 - len(FAILS), 3))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
