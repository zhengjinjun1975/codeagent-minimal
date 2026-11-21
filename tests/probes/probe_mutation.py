# -*- coding: utf-8 -*-
"""probe_mutation.py — 变异抽样（P4 收尾）

期望：
  M1 有效测试：变异体被抓住（ok=True）
  M2 摆设测试（只 assert True）：变异体存活 → ok=False，能报出 survivor
  M3 基线不过时直接拒绝（不拿坏测试做抽样）
  M4 抽样后原文件字节完全还原
"""
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

import mutation  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (("  " + str(detail)[:180]) if detail else ""))
    if not cond:
        FAILS.append(name)


def _box(strong=True):
    d = tempfile.mkdtemp(prefix="mut-")
    src = os.path.join(d, "calc.py")
    with open(src, "w", encoding="utf-8") as fh:
        fh.write("def add(a, b):\n    return a + b\n")
    test = os.path.join(d, "t.py")
    body = ("from calc import add\nassert add(1, 2) == 3\nprint('ok')\n" if strong
            else "print('ok')\n")
    with open(test, "w", encoding="utf-8") as fh:
        fh.write(body)
    return d, src, "%s t.py" % sys.executable


def main():
    d, src, cmd = _box(strong=True)
    before = open(src, "rb").read()
    r1 = mutation.check(src, cmd, max_mutants=2)
    check("M1 有效测试能抓住变异", r1.get("ok") is True, r1)
    check("M4 抽样后文件还原", open(src, "rb").read() == before)

    d2, src2, cmd2 = _box(strong=False)
    r2 = mutation.check(src2, cmd2, max_mutants=2)
    check("M2 摆设测试暴露存活变异", r2.get("ok") is False and bool(r2.get("survivors")), r2)

    d3, src3, _ = _box()
    r3 = mutation.check(src3, '"%s" -c "import sys;sys.exit(1)"' % sys.executable, max_mutants=1)
    check("M3 基线不过直接拒绝", r3.get("ok") is False and "基线" in str(r3.get("error")), r3)

    print("\n%s %d/%d" % ("OK" if not FAILS else "FAILED", 4 - len(FAILS), 4))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
