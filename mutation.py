# -*- coding: utf-8 -*-
"""mutation.py — 变异抽样（P4 收尾）

为什么：先红后绿证明"改动有行为变化"，独立验证者证明"另一个人看着还行"，
但都不能证明**测试本身能抓住错**。变异抽样就是往代码里塞一个明显错误，看测试会不会红：
红了 = 测试有效；不红 = 测试是摆设，前面的绿灯也不可信。

实现：只做确定性变异（运算符/布尔/常量），在目标文件上就地改、跑测试、立刻还原；
最多抽 N 个变异体，任何一个"存活"（测试仍绿）就判失败。
"""
from __future__ import annotations

import os
import re
import shlex
import subprocess
import sys
from typing import List, Optional

MUTATORS = [
    ("eq_to_ne", lambda s: s.replace(" == ", " != ", 1)),
    ("plus_to_minus", lambda s: re.sub(r"(?<![+\-])\+(?![+=])", "-", s, count=1)),
    ("true_to_false", lambda s: s.replace("True", "False", 1)),
    ("and_to_or", lambda s: s.replace(" and ", " or ", 1)),
]


def _clear_pycache(cwd: str) -> None:
    """把 __pycache__ 改名挪走（不删除），避免等长变异被旧 .pyc 吞掉。

    实测坑：`+`→`-` 是等长替换，size 不变、mtime 只到秒，CPython 会复用旧 .pyc，
    测试读到的是没被变异的代码，于是变异体"存活"——结论完全反了。
    """
    stamp = str(os.getpid())
    for base, dirs, _files in os.walk(cwd):
        if "__pycache__" in dirs:
            src = os.path.join(base, "__pycache__")
            dst = src + ".mutbak" + stamp
            try:
                os.rename(src, dst)
            except OSError:
                pass  # fail-open: 挪不动就算了，下一步靠 PYTHONDONTWRITEBYTECODE 兜底
            dirs.remove("__pycache__")


def _argv(cmd: str) -> List[str]:
    """把命令行字符串切成 argv，不走 shell。"""
    argv = shlex.split(cmd, posix=(os.name != "nt"))
    if os.name == "nt":
        argv = [t.strip('"') for t in argv]
    return argv


def _run(cmd: str, cwd: str, timeout: int = 120) -> int:
    try:
        p = subprocess.run(_argv(cmd), cwd=cwd, capture_output=True, timeout=timeout)
        return p.returncode
    except subprocess.TimeoutExpired:
        return 124


def check(path: str, test_cmd: str, max_mutants: int = 3, timeout: int = 120) -> dict:
    """返回 {ok, mutants:[{name,killed}], survivors:[...]}；ok=所有变异体都被测试抓住。"""
    path = os.path.abspath(path)
    try:
        # newline="" 保留原始行尾：否则 Windows 上读成 \n、写回变 LF，整文件 diff 全是行尾噪音
        with open(path, encoding="utf-8", errors="replace", newline="") as fh:
            original = fh.read()
    except OSError as exc:
        return {"ok": False, "error": "读不到目标文件：%s" % exc, "mutants": [], "survivors": []}

    cwd = os.path.dirname(path) or "."
    _clear_pycache(cwd)
    baseline = _run(test_cmd, cwd, timeout)
    if baseline != 0:
        return {"ok": False, "error": "基线测试没过，先修测试再做变异抽样", "mutants": [], "survivors": []}

    mutants: List[dict] = []
    survivors: List[str] = []
    try:
        for name, fn in MUTATORS[:max_mutants]:
            mutated = fn(original)
            if mutated == original:
                continue
            with open(path, "w", encoding="utf-8", newline="") as fh:
                fh.write(mutated)
            _clear_pycache(cwd)
            code = _run(test_cmd, cwd, timeout)
            killed = code != 0
            mutants.append({"name": name, "killed": killed})
            if not killed:
                survivors.append(name)
    finally:
        with open(path, "w", encoding="utf-8", newline="") as fh:
            fh.write(original)

    return {"ok": bool(mutants) and not survivors, "mutants": mutants, "survivors": survivors,
            "baseline": baseline}


def main() -> int:
    import argparse
    import json
    ap = argparse.ArgumentParser()
    ap.add_argument("--path", required=True)
    ap.add_argument("--test", required=True)
    ap.add_argument("--max", type=int, default=3)
    a = ap.parse_args()
    print(json.dumps(check(a.path, a.test, a.max), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
