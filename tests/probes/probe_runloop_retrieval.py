# -*- coding: utf-8 -*-
"""probe_runloop_retrieval.py — 大仓检索三件套（P0-3）

现状：grep 只能指单个文件，read_file 必须带行范围，模型在万行仓里只能猜文件。
期望：新增三个工具，都能在目录上工作、都能带上限、都能拒绝越界路径。

  R1 grep_tree(pattern, dir)      —— 目录级搜索，返回 [{path, line, text}]，带上限
  R2 find_files(glob, dir)        —— 按文件名找，返回路径列表
  R3 outline(path)                —— 只给符号与行号（AST），不给正文全文
"""
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "agents", "code", "code-runloop"))

import tools  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (("  " + str(detail)[:200]) if detail else ""))
    if not cond:
        FAILS.append(name)


def _matches(r):
    hits = r.get("matches") if isinstance(r, dict) else None
    return bool(hits) and any("b.py" in str(h.get("path")) for h in hits)


def _bounded(r):
    return isinstance(r, dict) and "truncated" in r


def _two_files(r):
    files = r.get("files") if isinstance(r, dict) else None
    return bool(files) and len(files) == 2


def _symbols(r):
    syms = r.get("symbols") if isinstance(r, dict) else None
    names = [s.get("name") for s in (syms or [])]
    return syms, "alpha" in names and "Beta" in names


def _no_bodies(syms):
    return bool(syms) and all("bodies" not in s for s in syms)


def _denied(r):
    return isinstance(r, dict) and (r.get("status") == "error" or r.get("denied"))


def main():
    base = tempfile.mkdtemp(prefix="retr-")
    os.makedirs(os.path.join(base, "pkg"))
    with open(os.path.join(base, "a.py"), "w", encoding="utf-8") as fh:
        fh.write("def alpha(x):\n    return x + 1\n\nclass Beta:\n    def gamma(self):\n        pass\n")
    with open(os.path.join(base, "pkg", "b.py"), "w", encoding="utf-8") as fh:
        fh.write("def delta():\n    return 'needle-42'\n")

    r1 = tools.grep_tree("needle-42", base)
    check("R1 grep_tree 目录级命中", _matches(r1), r1)
    check("R1 grep_tree 有上限字段", _bounded(r1), list(r1 or {})[:6])

    r2 = tools.find_files("*.py", base)
    check("R2 find_files 找到两个文件", _two_files(r2), r2)

    r3 = tools.outline(os.path.join(base, "a.py"))
    syms, ok3 = _symbols(r3)
    check("R3 outline 给出符号与行号", ok3, syms)
    check("R3 outline 不含正文", _no_bodies(syms), syms)

    r4 = tools.grep_tree("needle-42", os.path.join(base, "..", "..", "..", "Windows"))
    check("R4 越界目录被拒", _denied(r4), r4)

    print("\n%s %d/%d" % ("OK" if not FAILS else "FAILED", 6 - len(FAILS), 6))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
