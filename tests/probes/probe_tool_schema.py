# -*- coding: utf-8 -*-
"""probe_tool_schema.py — 工具 schema 与可观测（P6 第一步）

期望：
  T1 从 manifest 生成的 schema 覆盖全部 169 个能力
  T2 每个能力都是 object，且有 properties/required 字段
  T3 能力面与运行时 capabilities 一致（不多不少）
  T4 run_journal 事件字段齐全（span 最小集：seq/ts/kind）
"""
import json
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

FAILS = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (("  " + str(detail)[:180]) if detail else ""))
    if not cond:
        FAILS.append(name)


def _generated(r, out):
    return r.returncode == 0 and os.path.exists(out)


def _bad_schemas(tools):
    return [k for k, v in tools.items()
            if v.get("type") != "object" or "properties" not in v or "required" not in v]


def _span_ok(ev):
    return bool(ev) and all({"seq", "ts", "kind"} <= set(e) for e in ev)


def main():
    out = os.path.join(tempfile.mkdtemp(prefix="schema-"), "tool_schema.json")
    r = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "export_tool_schema.py"),
                        "--out", out], capture_output=True, text=True, encoding="utf-8")
    check("T1 生成成功", _generated(r, out), r.stdout + r.stderr)

    doc = json.load(open(out, encoding="utf-8")) if os.path.exists(out) else {}
    tools = doc.get("tools") or {}
    check("T1 覆盖 169 个能力", len(tools) == 169, len(tools))

    bad = _bad_schemas(tools)
    check("T2 每个能力都是 object 且有 properties/required", not bad, bad[:3])

    import agent_runtime as ar
    caps = set(ar.AgentRuntime().describe().get("capabilities") or {})
    diff = caps ^ set(tools)
    check("T3 schema 与运行时能力面一致", not diff, sorted(diff)[:5])

    # T4 journal span 字段
    sys.path.insert(0, ROOT)
    import run_journal as RJ
    rid = RJ.new_run("probe")
    ev = RJ.timeline(rid)
    check("T4 journal 事件含 seq/ts/kind", _span_ok(ev), ev[:1])

    print("\n%s %d/%d" % ("OK" if not FAILS else "FAILED", 4 - len(FAILS), 4))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
