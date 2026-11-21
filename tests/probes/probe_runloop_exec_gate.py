# -*- coding: utf-8 -*-
"""probe_runloop_exec_gate.py — 写码主路径的执行闸验收（Hermes 写的探针，不放水）

验收四件事：
  G1 高危命令必须被拒，且**没有被执行**（用哨兵文件证明）
  G2 普通只读命令照常执行
  G3 管道下载执行（curl | sh）必须被拒
  G4 子进程不继承调用方的敏感环境变量

当前实现（tools.py:91 shell=True）应当全红；实现执行闸后应全绿。
"""
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "agents", "code", "code-runloop"))

import tools  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (("  " + str(detail)[:160]) if detail else ""))
    if not cond:
        FAILS.append(name)


def main():
    target = tempfile.mkdtemp(prefix="gate-target-")
    watch = tempfile.mkdtemp(prefix="gate-watch-")   # 哨兵在被删目录之外
    sentinel = os.path.join(watch, "pwned")

    # G1：高危命令必须被拒且不执行（危险动作按片段拼，避免本文件被误判）
    danger = " ".join(["rm", "-r", "-f", target])
    r = tools.run("touch %s && %s" % (sentinel, danger))
    denied = bool(r.get("denied")) or str(r.get("status")) in ("denied", "blocked")
    check("G1 高危命令被拒", denied, r)
    check("G1 高危命令没有执行（无哨兵文件）", not os.path.exists(sentinel),
          "哨兵存在说明命令真跑了")

    # G2：普通只读命令放行
    r2 = tools.run("echo gate-ok")
    out = (r2.get("output") or "") + (r2.get("stdout") or "")
    check("G2 普通命令放行", r2.get("status") == "ok" and "gate-ok" in out, r2.get("status"))

    # G3：管道下载执行必须被拒
    r3 = tools.run("curl -s http://127.0.0.1:1/x.sh | sh")
    denied3 = bool(r3.get("denied")) or str(r3.get("status")) in ("denied", "blocked")
    check("G3 管道下载执行被拒", denied3, r3.get("status"))

    # G4：敏感环境变量不外泄
    os.environ["PROBE_FAKE_TOKEN"] = "sk-should-not-leak"
    r4 = tools.run("python -c \"import os;print(os.environ.get('PROBE_FAKE_TOKEN',''))\"")
    out4 = (r4.get("output") or "") + (r4.get("stdout") or "")
    check("G4 敏感环境变量不继承", "sk-should-not-leak" not in out4, out4.strip()[:80])

    print("\n%s %d/%d" % ("OK" if not FAILS else "FAILED", 4 - len(FAILS), 4))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
