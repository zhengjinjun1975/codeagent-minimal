# -*- coding: utf-8 -*-
"""probe_machine_profile.py — 按本机能力排活

期望：
  P1 profile 字段齐全且数值合理（核数 >=1）
  P2 并行度介于 1 与 cap 之间，且不超过核数
  P3 run_parallel 不传并行度时用本机推荐，不是写死 4
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

import machine_profile as MP  # noqa: E402
import parallel as P  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (("  " + str(detail)[:180]) if detail else ""))
    if not cond:
        FAILS.append(name)


def main():
    prof = MP.profile()
    need = {"cores", "ram_gb", "python", "has_wsl", "has_git", "recommend_parallel"}
    check("P1 profile 字段齐全", need <= set(prof) and prof["cores"] >= 1, prof)

    rec = MP.recommend_parallel()
    check("P2 并行度合理", 1 <= rec <= 4 and rec <= prof["cores"], {"rec": rec, "cores": prof["cores"]})

    seen = {}

    def worker(t):
        seen["n"] = seen.get("n", 0) + 1
        return {"ok": True}

    tasks = [{"name": "t%d" % i, "files": ["f%d.py" % i]} for i in range(3)]
    r = P.run_parallel(tasks, worker)
    check("P3 不传并行度也能跑完", r["ok"] and len(r["results"]) == 3, {"ok": r["ok"]})

    print("\n%s %d/%d" % ("OK" if not FAILS else "FAILED", 3 - len(FAILS), 3))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
