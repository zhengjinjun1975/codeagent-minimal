# -*- coding: utf-8 -*-
"""probe_passk.py — pass^k 口径（P4）

依据：τ-bench 显示单次成功不代表可靠，pass^8 可低到 <25%（arXiv:2406.12045）。

期望：
  K1 k 次全过 → stable=True
  K2 有一次失败 → stable=False，pass_rate 如实
  K3 抛异常的那次按失败计，不吞
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

import passk  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (("  " + str(detail)[:160]) if detail else ""))
    if not cond:
        FAILS.append(name)


def main():
    r1 = passk.run_k(lambda i: {"ok": True}, k=3)
    check("K1 全过判定稳定", r1["stable"] and r1["passes"] == 3, r1)

    r2 = passk.run_k(lambda i: {"ok": i != 1}, k=3)
    check("K2 一次失败即不稳定", (not r2["stable"]) and r2["passes"] == 2 and r2["pass_rate"] == 0.667,
          r2)

    def boom(i):
        raise RuntimeError("model timeout")
    r3 = passk.run_k(boom, k=2)
    check("K3 异常按失败计", (not r3["stable"]) and r3["passes"] == 0, r3["runs"][0])

    print("\n%s %d/%d" % ("OK" if not FAILS else "FAILED", 3 - len(FAILS), 3))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
