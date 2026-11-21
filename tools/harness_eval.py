# -*- coding: utf-8 -*-
"""harness_eval.py — 给 harness 自己打分的口子（P8）

依据：Marmelab《The State of AI Harness Engineering 2026》统计 246 个仓库，
只有 5 个记录过"harness 到底被怎么用"；最常见的问题是没人测 harness 本身，规则腐烂也无人察觉。

这里做最小版本：把 tests/probes 全跑一遍，产出可比的分数表（每项 n/m + 耗时），
写 JSON 供趋势对比；任何一项不满分 => 退出码 1。
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import re
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROBES = os.path.join(ROOT, "tests", "probes")
OUT = os.path.join(ROOT, "config", "harness_score.json")
_TAIL = re.compile(r"(OK|FAILED)\s+(\d+)/(\d+)")


def run_one(path: str, timeout: int) -> dict:
    t0 = time.time()
    try:
        p = subprocess.run([sys.executable, path], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=timeout)
        out = (p.stdout or "") + (p.stderr or "")
        code = p.returncode
    except subprocess.TimeoutExpired:
        out, code = "", 124
    m = None
    for m in _TAIL.finditer(out):
        pass
    passed, total = (int(m.group(2)), int(m.group(3))) if m else (0, 0)
    return {"probe": os.path.basename(path), "exit": code, "passed": passed, "total": total,
            "ok": code == 0 and total > 0 and passed == total,
            "seconds": round(time.time() - t0, 1)}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default="", help="只跑文件名包含该子串的探针")
    ap.add_argument("--timeout", type=int, default=600)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--out", default=OUT)
    a = ap.parse_args()

    files = sorted(glob.glob(os.path.join(PROBES, "probe_*.py")))
    if a.only:
        files = [f for f in files if a.only in os.path.basename(f)]
    rows = [run_one(f, a.timeout) for f in files]
    total_checks = sum(r["total"] for r in rows)
    passed_checks = sum(r["passed"] for r in rows)
    doc = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "probes": len(rows),
           "checks": total_checks, "passed": passed_checks,
           "all_green": bool(rows) and all(r["ok"] for r in rows), "rows": rows}

    if a.json:
        print(json.dumps(doc, ensure_ascii=False, indent=2))
    else:
        for r in rows:
            print("%-40s %s %2d/%-2d %5.1fs" % (r["probe"], "OK  " if r["ok"] else "FAIL",
                                                r["passed"], r["total"], r["seconds"]))
        print("\n合计 %d 个探针 / %d 项检查，通过 %d 项，%s"
              % (doc["probes"], doc["checks"], doc["passed"],
                 "全绿" if doc["all_green"] else "有红"))

    try:
        os.makedirs(os.path.dirname(a.out), exist_ok=True)
        with open(a.out, "w", encoding="utf-8") as fh:
            json.dump(doc, fh, ensure_ascii=False, indent=2)
    except OSError as exc:  # fail-open: 分数落盘失败不影响判定
        print("写分数失败：%s" % exc, file=sys.stderr)

    return 0 if doc["all_green"] else 1


if __name__ == "__main__":
    sys.exit(main())
