# -*- coding: utf-8 -*-
"""probe_journal_redact.py — 审计日志不留明文凭据

为什么：journal 会被导出、贴进工单、进日志系统。凭据一旦写进去就等于泄露，
而 agent 的 tool 参数里很容易带上 key。
"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

import run_journal as RJ  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (("  " + str(detail)[:160]) if detail else ""))
    if not cond:
        FAILS.append(name)


def main():
    rid = RJ.new_run("redact")
    RJ.append(rid, "step", tool="run", note="key=sk-abcdefghijklmnop123456")
    RJ.append(rid, "step", tool="run", note="token: ghp_abcdefghijklmnopqrstuvwxyz0123")
    RJ.append(rid, "run.end", ok=True, nested={"api_key": "AKIAABCDEFGHIJKLMNOP"})
    blob = json.dumps(RJ.timeline(rid), ensure_ascii=False)

    check("J6 明文 key 不入日志", "sk-abcdefghijklmnop123456" not in blob, blob[:160])
    check("J6 明文 token 不入日志", "ghp_abcdefghijklmnopqrstuvwxyz0123" not in blob)
    check("J6 嵌套字段也脱敏", "AKIAABCDEFGHIJKLMNOP" not in blob)
    check("J6 有 [REDACTED] 留痕", "[REDACTED]" in blob)

    print("\n%s %d/%d" % ("OK" if not FAILS else "FAILED", 4 - len(FAILS), 4))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
