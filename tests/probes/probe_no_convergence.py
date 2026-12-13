# -*- coding: utf-8 -*-
"""probe_no_convergence.py — 不收敛早停（P0，2026-11-21 由 r1 实测触发）

原由：r1_project_rules 在 14 轮里烧掉 1,040s / 2,190,564 tokens 仍未通过，
每轮都换一点改法，`path+old+new` 重复指纹抓不到 → 一路烧到轮数上限。
判据应当是**DoD 失败项集合**：同一集合连续 3 次没变 = 没有有效进展，立刻停。

期望（先红后绿，本探针写于实现之前）：
  N1 同一失败集连续 3 次 → 早停：ok=False、failure_class="no_convergence"、turns_used<=3
  N2 失败集每轮都不同 → 不早停（跑到轮数上限），failure_class != "no_convergence"
  N3 失败集相同但中途变绿 → 正常 ok=True（阈值判错会误杀正常收敛）
  N4 同一失败集只出现 2 次就消失 → 不早停（阈值必须正好是 3，不是 2）
  N5 工具观测（模型自己跑 DoD）重复同一失败集 → 同样早停（r1 的真实形态）
"""
import json
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "agents", "code", "code-runloop"))
sys.path.insert(0, ROOT)

import run_loop as RL  # noqa: E402

FAILS = []
DONE = []
WANT = set()
PY = sys.executable

DOD_TMPL = r'''# -*- coding: utf-8 -*-
import os, sys
here = os.path.dirname(os.path.abspath(__file__))
state = os.path.join(here, "state_@@MODE@@.txt")
n = 0
if os.path.exists(state):
    n = int(open(state).read().strip() or "0")
n += 1
open(state, "w").write(str(n))
mode = "@@MODE@@"
if mode == "same":
    print("[FAIL] B3 两份规则内容不同却没报冲突")
    print("[FAIL] B4 两份规则内容相同却报了冲突")
    sys.exit(1)
if mode == "vary":
    print("[FAIL] B%d 第 %d 项" % (n, n))
    sys.exit(1)
if mode == "heal":
    if n < 2:
        print("[FAIL] B3 两份规则内容不同却没报冲突")
        print("[FAIL] B4 两份规则内容相同却报了冲突")
        sys.exit(1)
    print("[ OK ] 全部通过")
    sys.exit(0)
if mode == "twice":
    if n <= 2:
        print("[FAIL] B3 两份规则内容不同却没报冲突")
        sys.exit(1)
    print("[ OK ] 全部通过")
    sys.exit(0)
sys.exit(1)
'''


def check(name, cond, detail="", stage="ALL"):
    if WANT and stage.upper() not in WANT:
        return
    DONE.append(name)
    print(("PASS " if cond else "FAIL ") + name + (("  " + str(detail)[:240]) if detail else ""))
    if not cond:
        FAILS.append(name)


def _mk(mode):
    d = tempfile.mkdtemp(prefix="conv-%s-" % mode)
    dod = os.path.join(d, "dod.py")
    with open(dod, "w", encoding="utf-8") as fh:
        fh.write(DOD_TMPL.replace("@@MODE@@", mode))
    f = os.path.join(d, "solution.py")
    with open(f, "w", encoding="utf-8") as fh:
        fh.write("VALUE = 0\n")
    return d, f, dod


def _verify_cmd(dod):
    return '"%s" "%s"' % (PY, dod)


def _text_done(msg="改完了。"):
    return {"content": msg, "finish_reason": "stop"}


def _tool_call(obj):
    return {"content": "<tool_call>%s</tool_call>" % json.dumps(obj, ensure_ascii=False),
            "finish_reason": "stop"}


def _fake(seq, counter):
    def fn(messages):
        i = min(counter["i"], len(seq) - 1)
        counter["i"] += 1
        return seq[i]
    return fn


def _n1():
    """同一失败集连续出现 → 早停，且停在轮数上限之前。"""
    d, f, dod = _mk("same")
    res = RL.run_loop("把规则冲突判定修对", target_path=f, output_dir=d,
                      verify=_verify_cmd(dod), llm_generate=_fake([_text_done()], {"i": 0}),
                      max_iterations=10, max_verify_failures=10)
    check("N1 同一失败集连续3次即早停",
          (not res.get("ok")) and res.get("failure_class") == "no_convergence",
          {"ok": res.get("ok"), "fc": res.get("failure_class"), "reason": (res.get("reason") or "")[:120]},
          stage="N1")
    check("N1b 早停发生在第 3 轮，不烧到上限",
          int(res.get("turns_used") or 99) <= 3,
          {"turns": res.get("turns_used"), "vf": res.get("verify_failures")}, stage="N1")


def _n2():
    """失败集每轮不同 → 跑满，不能误判成不收敛。"""
    d, f, dod = _mk("vary")
    res = RL.run_loop("把规则冲突判定修对", target_path=f, output_dir=d,
                      verify=_verify_cmd(dod), llm_generate=_fake([_text_done()], {"i": 0}),
                      max_iterations=6, max_verify_failures=10)
    check("N2 失败集在变不早停",
          res.get("failure_class") != "no_convergence" and int(res.get("turns_used") or 0) >= 6,
          {"fc": res.get("failure_class"), "turns": res.get("turns_used")}, stage="N2")


def _n3():
    """失败集相同但中途变绿 → 正常收敛，不许误杀。"""
    d, f, dod = _mk("heal")
    res = RL.run_loop("把规则冲突判定修对", target_path=f, output_dir=d,
                      verify=_verify_cmd(dod), llm_generate=_fake(
                          [_text_done(), _text_done("又改了一版")], {"i": 0}),
                      max_iterations=6, max_verify_failures=10, require_write=False)
    check("N3 中途变绿判成功", bool(res.get("ok")),
          {"ok": res.get("ok"), "fc": res.get("failure_class"), "reason": (res.get("reason") or "")[:120]},
          stage="N3")


def _n4():
    """同一失败集只出现 2 次 → 不早停（阈值必须正好 3）。"""
    d, f, dod = _mk("twice")
    res = RL.run_loop("把规则冲突判定修对", target_path=f, output_dir=d,
                      verify=_verify_cmd(dod), llm_generate=_fake([_text_done()], {"i": 0}),
                      max_iterations=6, max_verify_failures=10, require_write=False)
    check("N4 连击 2 次不早停", res.get("failure_class") != "no_convergence" and bool(res.get("ok")),
          {"ok": res.get("ok"), "fc": res.get("failure_class")}, stage="N4")


def _n5():
    """模型自己用 verify_cmd 反复跑 DoD 重复同一失败集 → 同样早停（r1 真实形态）。"""
    d, f, dod = _mk("same")
    call = _tool_call({"name": "verify_cmd", "args": {"cmd": _verify_cmd(dod)}})
    res = RL.run_loop("把规则冲突判定修对", target_path=f, output_dir=d,
                      verify=_verify_cmd(dod), llm_generate=_fake([call], {"i": 0}),
                      max_iterations=12, max_verify_failures=10, require_write=False)
    check("N5 工具观测重复失败集也早停",
          res.get("failure_class") == "no_convergence" and int(res.get("turns_used") or 99) <= 4,
          {"fc": res.get("failure_class"), "turns": res.get("turns_used"),
           "reason": (res.get("reason") or "")[:120]}, stage="N5")


def _s1():
    """指纹函数口径：无失败项必须是 None，失败项集合与行序无关。"""
    fn = getattr(RL, "_dod_fail_sig", None)
    if fn is None:
        check("S1 失败集指纹函数存在", False, "run_loop._dod_fail_sig 缺失", stage="S1")
        return
    a = fn("[FAIL] B3 冲突没报\n[FAIL] B4 误报\n全部完成")
    b = fn("[FAIL] B4 误报\n[FAIL] B3 冲突没报")
    c = fn("[ OK ] 全部通过\nSELFCHECK PASS")
    dd = fn("[FAIL] B3 冲突没报\nSELFCHECK FAIL: 6-含冲突")
    check("S1 失败集指纹函数存在", bool(a), a, stage="S1")
    check("S1b 失败项集合与行序无关", a == b and bool(a), {"a": a, "b": b}, stage="S1")
    check("S1c 全绿时返回 None", c is None, c, stage="S1")
    check("S1d SELFCHECK FAIL 计入集合", bool(dd) and "SELFCHECK FAIL" in dd, dd, stage="S1")


def main(stages=None):
    if stages:
        WANT.update({s.strip().upper() for s in str(stages).split(",") if s.strip()})
    _n1()
    _n2()
    _n3()
    _n4()
    _n5()
    _s1()
    total = len(DONE)
    print("\n%s %d/%d" % ("OK" if not FAILS else "FAILED", total - len(FAILS), total))
    return 1 if FAILS else 0


if __name__ == "__main__":
    _only = None
    if "--only" in sys.argv:
        _only = sys.argv[sys.argv.index("--only") + 1]
    sys.exit(main(_only))
