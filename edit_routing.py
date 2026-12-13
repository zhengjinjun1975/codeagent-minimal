"""编辑型任务分流：自动选链选出的第一步若是 code.implement / code.write，
对"只改已有、不新建"的任务会把整条链卡死（守卫拒绝越集写盘）。
这里把这类任务的链首步改走 code.runloop（自带 edit 工具 + DoD 闭环）。

从母体 `code-agent-lab` 迁入。母体原版 import engine_agent_impl.looks_edit_only，
开源线没有该模块，故把判定常量与函数内置进来，保持判定口径一致、自包含、零依赖。
"""
from __future__ import annotations

# 与母体 engine_agent_impl 的口径一致：子串判定，宁可漏报不可误判。
_EDIT_ONLY_HINTS = ("只改", "只修改", "只动", "不要新建", "别新建", "不新建",
                    "最小 diff", "最小diff", "最小改动", "最小修改", "最小 patch",
                    "不改其他", "不要动其他")
_NEW_THINGS = ("新建一个", "写一个新的", "写个新的", "生成一个新的", "新写一个", "重新实现一个")

_ROUTE_FROM = ("code.implement", "code.write")
_ROUTE_TO = "code.runloop"


def looks_edit_only(task) -> bool:
    """任务是不是"编辑型约束"（只改已有/不新建/最小 diff）。

    明确要"新建/新写"的一律不算。子串判定，宁可漏报不可误判。
    """
    t = str(task or "")
    if any(n in t for n in _NEW_THINGS):
        return False
    return any(h in t for h in _EDIT_ONLY_HINTS)


def _reroute_step(step):
    """改写一个链步骤；非写类步骤原样返回。"""
    if isinstance(step, dict):
        if step.get("capability") in _ROUTE_FROM:
            new = dict(step)
            new["capability"] = _ROUTE_TO
            return new
        return step
    if step in _ROUTE_FROM:
        return _ROUTE_TO
    return step


def apply_edit_only_routing(chain, task):
    """编辑型任务把链里的写类步骤改走 runloop；其它情况原样返回。

    不改入参：命中时返回新列表，未命中时返回原对象（调用方可据此判断是否变更）。
    """
    if not chain or not task:
        return chain
    if not looks_edit_only(task):
        return chain
    return [_reroute_step(step) for step in chain]


if __name__ == "__main__":
    chain = [{"capability": "code.implement", "inputs": {"task": "$task"}}, "test.run"]
    r = apply_edit_only_routing(chain, "只改 modules/store.py 里的 save 函数")
    # 显式 raise：assert 在 python -O 下会被整体跳过，自检就成了摆设
    if r[0]["capability"] != "code.runloop" or r[1] != "test.run":
        raise SystemExit("SELFCHECK FAIL: 只改不写 路由未落到 runloop: %r" % (r,))
    if chain[0]["capability"] != "code.implement":
        raise SystemExit("SELFCHECK FAIL: 原链路被就地修改: %r" % (chain,))
    r2 = apply_edit_only_routing(chain, "写一个新的解析模块")
    if r2 is not chain:
        raise SystemExit("SELFCHECK FAIL: 非 edit-only 任务不该改链路: %r" % (r2,))
    print("SELFCHECK PASS")
