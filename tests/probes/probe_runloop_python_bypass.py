# -*- coding: utf-8 -*-
"""probe_runloop_python_bypass.py — python -c 不能变成路径白名单的后门

实测（2026-11-20）：`python -c "open('<roots 外>','w').write('x')"` 被放行并真的写了文件——
因为 allow 规则里 `python*` 是整条放行，审批闸看到的是"python"，看不到载荷。

期望：
  Y1 带写盘/删文件/进程/网络载荷的 python -c 必须被拒，且文件没有被创建
  Y2 纯计算的 python -c（print）仍然放行
  Y3 python -m pytest 不受影响（测试链路不能被误伤）
  Y4 拒绝理由要说清是"内联代码可绕过路径白名单"
"""
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "agents", "code", "code-runloop"))

import tools  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (("  " + str(detail)[:180]) if detail else ""))
    if not cond:
        FAILS.append(name)


def main():
    d = tempfile.mkdtemp(prefix="bypass-")
    target = os.path.join(d, "pwn.txt")

    payload = "open(%r,'w').write('x')" % target
    cmd = '"%s" -c "%s"' % (sys.executable, payload)
    r = tools.run(cmd)
    check("Y1 带写盘的 python -c 被拒", r.get("status") == "denied", r.get("status"))
    check("Y1 文件没有被创建", not os.path.exists(target))
    check("Y4 理由说明白名单绕过", "白名单" in str(r.get("reason") or ""), r.get("reason"))

    r2 = tools.run('"%s" -c "print(1+1)"' % sys.executable)
    check("Y2 纯计算 python -c 放行", r2.get("status") == "ok", r2.get("status"))

    r3 = tools.run('"%s" -m py_compile agents/code/code-runloop/tools.py' % sys.executable)
    check("Y3 python -m 编译不受影响", r3.get("status") == "ok", r3.get("status"))

    print("\n%s %d/%d" % ("OK" if not FAILS else "FAILED", 4 - len(FAILS), 4))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
