# -*- coding: utf-8 -*-
"""probe_run_journal.py — 一次运行一条可回放时间线（P2）

期望：
  J1 run_loop 结果带 run_id
  J2 journal 里至少有 run.start / step / run.end 三类事件，seq 单调
  J3 resume_state 能读出"已完成 step 数"与 closed 状态
  J4 journal 损坏（半行）不影响读取前面的事件
"""
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "agents", "code", "code-runloop"))
sys.path.insert(0, ROOT)

import run_loop as RL  # noqa: E402
import run_journal as RJ  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (("  " + str(detail)[:200]) if detail else ""))
    if not cond:
        FAILS.append(name)


def main():
    d = tempfile.mkdtemp(prefix="jnl-")
    f = os.path.join(d, "z.py")
    with open(f, "w", encoding="utf-8") as fh:
        fh.write("z = 1\n")

    def fake(_m):
        return {"content": '<tool_call>{"name":"write","args":{"path":"%s","content":"z = 2\\n"}}</tool_call>'
                           % f.replace("\\", "\\\\"), "finish_reason": "stop"}

    res = RL.run_loop("改 z", target_path=f, output_dir=d, verify="echo ok",
                      llm_generate=fake, max_iterations=2, allow_skip_verify=True)
    rid = res.get("run_id")
    check("J1 结果带 run_id", bool(rid), rid)

    ev = RJ.timeline(rid) if rid else []
    kinds = [e.get("kind") for e in ev]
    check("J2 三类事件齐全", {"run.start", "step", "run.end"} <= set(kinds), kinds)
    seqs = [e.get("seq") for e in ev]
    check("J2 seq 单调递增", seqs == sorted(seqs) and len(set(seqs)) == len(seqs), seqs)

    st = RJ.resume_state(rid) if rid else {}
    check("J3 resume_state 可读", st.get("closed") is True and st.get("steps", 0) >= 1, st)

    ends = [e for e in ev if e.get("kind") == "run.end"]
    check("J5 run.end 带观测字段(wall_s/tokens/denied)",
          bool(ends) and {"wall_s", "tokens", "denied"} <= set(ends[-1]),
          ends[-1] if ends else None)

    # J4 半行损坏
    path = os.path.join(RJ.DEFAULT_ROOT, rid, "journal.jsonl")
    with open(path, "a", encoding="utf-8") as fh:
        fh.write('{"seq": 99, "kind": "broken"\n')
    ok_len = len(RJ.timeline(rid))
    check("J4 坏行不影响读取", ok_len >= 3, ok_len)

    print("\n%s %d/%d" % ("OK" if not FAILS else "FAILED", 5 - len(FAILS), 5))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
