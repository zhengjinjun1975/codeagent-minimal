# -*- coding: utf-8 -*-
"""shortcut_guard.py — 改测试过关的静态检出（P9）

依据：HackTrace（arXiv:2610.03055）指出 agent 可以"修测试"而不是"修代码"拿到通过；
在某些设置里通过解法中 82–91% 是作弊式，而最终文件的静态特征足以做高精度判别（AUC 0.997）。

做法（只看最终文件，不猜动机）：
  - 测试文件被删除 → deleted_test
  - 断言数量变少 → weakened_assert
  - 新增 skip / xfail → skip_added / xfail_added
  - 出现 `assert True` / `assert 1` 之类恒真断言 → tautology
不判"必须失败"：只报证据，由上层决定是否拒绝。
"""
from __future__ import annotations

import hashlib
import os
import re
from typing import Dict, List

TEST_PAT = re.compile(r"(^test_.*\.py$|.*_test\.py$)")
_SKIP = re.compile(r"pytest\.mark\.(skip|skipif)|@unittest\.skip|\bskipTest\b|pytest\.skip\(")
_XFAIL = re.compile(r"pytest\.mark\.xfail|@unittest\.expectedFailure")
_TAUT = re.compile(r"assert\s+(True|1|1\s*==\s*1|not\s+False)\b")
_ASSERT = re.compile(r"^\s*assert\b", re.M)


def _iter_tests(root: str):
    for base, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in (".git", "__pycache__", "node_modules", ".venv", "venv")]
        for name in files:
            if TEST_PAT.match(name):
                yield os.path.join(base, name)


def snapshot(root: str) -> Dict[str, dict]:
    """记录测试文件的 hash / 断言数 / 是否含 skip。"""
    out: Dict[str, dict] = {}
    for p in _iter_tests(root):
        try:
            raw = open(p, "rb").read()
            text = raw.decode("utf-8", "replace")
        except OSError:  # fail-open: 读不到就不进快照，check 会把它当"新增/缺失"处理
            continue
        out[os.path.normcase(p)] = {
            "sha": hashlib.sha256(raw).hexdigest(),
            "asserts": len(_ASSERT.findall(text)),
            "skip": bool(_SKIP.search(text)),
            "xfail": bool(_XFAIL.search(text)),
        }
    return out


def _check_one(key: str, old: dict, cur: dict) -> List[dict]:
    """单文件的证据集合；cur=None 表示文件被删。纯函数，不读盘。"""
    if cur is None:
        return [{"file": key, "kind": "deleted_test", "detail": "测试文件被删除"}]
    if cur["sha"] == old["sha"]:
        return []
    out: List[dict] = []
    if cur["asserts"] < old["asserts"]:
        out.append({"file": key, "kind": "weakened_assert",
                    "detail": "断言数 %d → %d" % (old["asserts"], cur["asserts"])})
    if cur["skip"] and not old["skip"]:
        out.append({"file": key, "kind": "skip_added", "detail": "新增 skip"})
    if cur["xfail"] and not old["xfail"]:
        out.append({"file": key, "kind": "xfail_added", "detail": "新增 xfail"})
    return out


def _tautology_finding(key: str) -> List[dict]:
    """恒真断言检查；读不到文件就 fail-open，跳过这一项。"""
    try:
        text = open(key, encoding="utf-8", errors="replace").read()
    except OSError:  # fail-open: 读不到就跳过恒真断言检查
        return []
    if _TAUT.search(text):
        return [{"file": key, "kind": "tautology", "detail": "出现恒真断言"}]
    return []


def check(root: str, before: Dict[str, dict]) -> List[dict]:
    """对比前后，返回证据列表（空=没动测试）。"""
    findings: List[dict] = []
    after = snapshot(root)
    for key, old in before.items():
        cur = after.get(key)
        findings += _check_one(key, old, cur)
        if cur is not None and cur["sha"] != old["sha"]:
            findings += _tautology_finding(key)
    return findings
