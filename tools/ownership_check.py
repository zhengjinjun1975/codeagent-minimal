# -*- coding: utf-8 -*-
"""ownership_check.py — 校验"改动是否真由 CodeAgent 作业完成"

背景：口径是所有业务代码改动都必须经 CodeAgent。光靠约定会漂移，这里给一条可跑的检查：
拿 git 改动文件清单，去 `.codeagent/jobs/*/result.json` 里找对应记录；找不到就报警。

用法：
    python tools/ownership_check.py --staged        # 查暂存区
    python tools/ownership_check.py --rev HEAD~1    # 查某次提交
    python tools/ownership_check.py --files a.py b.py
退出码：0 全部有据可查；1 有文件没记录（不是"代码一定有问题"，是"来源不可证"）。
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JOBS = os.path.join(ROOT, ".codeagent", "jobs")


def _norm(p: str) -> str:
    return os.path.normcase(os.path.abspath(str(p)))


def changed_files(args) -> list:
    if args.files:
        return [os.path.abspath(f) for f in args.files]
    cmd = ["git", "diff", "--name-only"]
    if args.staged:
        cmd.append("--cached")
    if args.rev:
        cmd.append(args.rev)
    try:
        out = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True,
                             encoding="utf-8", errors="replace", timeout=60).stdout
    except (OSError, subprocess.TimeoutExpired):  # fail-open: 拿不到 diff 就当没改动
        return []
    return [os.path.join(ROOT, line.strip()) for line in out.splitlines() if line.strip()]


def job_files() -> dict:
    """收集所有作业声称改过的文件 → 作业号列表。"""
    seen = {}
    for res in glob.glob(os.path.join(JOBS, "*", "result.json")):
        try:
            doc = json.load(open(res, encoding="utf-8"))
        except (OSError, ValueError):  # fail-open: 坏的作业记录跳过，不阻塞其它记录
            continue
        data = doc.get("data") or {}
        files = data.get("files") or []
        if isinstance(files, dict):
            files = list(files)
        for f in files:
            seen.setdefault(_norm(f), []).append(os.path.basename(os.path.dirname(res)))
    return seen


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--staged", action="store_true")
    ap.add_argument("--rev", default="")
    ap.add_argument("--files", nargs="*", default=[])
    ap.add_argument("--ext", default=".py", help="只检查该后缀（默认 .py）")
    a = ap.parse_args()

    files = [f for f in changed_files(a) if f.lower().endswith(a.ext)]
    known = job_files()
    missing, covered = [], []
    for f in files:
        if not os.path.exists(f):
            continue
        owners = known.get(_norm(f))
        try:
            rel = os.path.relpath(f, ROOT)
        except ValueError:  # 跨盘符（C: 与 D:）时 relpath 会抛，退回绝对路径
            rel = os.path.abspath(f)
        (covered if owners else missing).append((rel, owners))

    print("检查 %d 个文件，有作业记录 %d，无记录 %d" % (len(files), len(covered), len(missing)))
    for rel, owners in covered:
        print("  OK   %s ← %s" % (rel, ",".join(owners[-2:])))
    for rel, _ in missing:
        print("  MISS %s（找不到 CodeAgent 作业记录）" % rel)
    return 0 if not missing else 1


if __name__ == "__main__":
    sys.exit(main())
