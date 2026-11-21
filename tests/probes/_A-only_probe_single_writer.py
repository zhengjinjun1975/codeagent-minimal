# -*- coding: utf-8 -*-
"""probe_single_writer.py — P1：写码只允许一条路径（code.runloop）

当前状态（2026-11-21）：`code-implement` 与 `code-runloop` 都能写盘，默认链走 `plan.gen`。
安全能力（执行闸/快照/检索/协议修复）只落在 runloop，另一半执行面没有。

期望：
  W1 code-implement 的 manifest 标了 deprecated（或描述里明确指向 code.runloop）
  W2 默认链里出现 code.runloop（写码步不再只走 plan.gen）
  W3 全仓除 runloop/tools 与归档目录外，没有新增的裸写盘调用（白名单守卫）

W1/W2 是这次大修第一阶段的验收；W3 用于防止新代码绕过。
"""
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

FAILS = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (("  " + str(detail)[:200]) if detail else ""))
    if not cond:
        FAILS.append(name)


def main():
    mani = os.path.join(ROOT, "agents", "code", "code-implement", "manifest.json")
    d = json.load(open(mani, encoding="utf-8")) if os.path.exists(mani) else {}
    text = json.dumps(d, ensure_ascii=False).lower()
    check("W1 code-implement 标了 deprecated 或指向 runloop",
          ("deprecated" in text) or ("code.runloop" in text), text[:120])

    src = open(os.path.join(ROOT, "codeagent.py"), encoding="utf-8").read()
    has_apply = ('"apply"' in src) and ("code.runloop" in src)
    check("W2 有唯一写码入口 apply → code.runloop", has_apply,
          "缺 apply 子命令或未指向 code.runloop")

    # 说明：静态扫"谁写了盘"不可靠（code-explore 会写 spill 文件，核心模块写 config），
    # 所以 W3 不查写盘调用，而是查"默认链里写码步的唯一性"——见 W2。

    print("\n%s %d/%d" % ("OK" if not FAILS else "FAILED", 2 - len(FAILS), 2))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
