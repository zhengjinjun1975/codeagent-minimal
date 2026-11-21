#!/usr/bin/env python3
"""code-runloop 原子（写码 · 真跑反馈闭环）。open_source:true，纯 stdlib 自包含。

与 code-implement 并列的新写码原子(设计 v2 §1-§10): 把"单发无真跑"升级为
agentic run_loop —— harness 一次 LLM generate 后用真工具执行+观测回喂, 循环到
无 tool_call 收尾 + verify_cmd DoD 硬校验绿。引擎本体(run_loop/tools/llm/prompts)
不 import 任何跨库活目录 / 闭源编排; 唯一 LLM 调用读 config/model_config.json。

能力: code.runloop — 真跑反馈闭环写码（要模型）。
     code.patch   — 定点替换（**零模型调用**）：调用方给 old→new，直接改盘 + 可选跑一次 DoD。
输入: task / path / output_dir / verify / language / max_iterations / fake_model / edits
输出: files / verify_passed / turns_used / tool_log / trace / engine / ...
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from atomic_base import AtomicAgent            # noqa: E402  仓库内开源壳(纯 stdlib)
from run_loop import run_loop                  # noqa: E402  引擎核心(自包含)
import tools                                   # noqa: E402  写盘/执行工具(自包含, patch 与 runloop 共用)

DEFAULT_OUTPUT_DIR = os.path.join(REPO_ROOT, "_impl_output")
# 轮数上限：**默认 8 轮**。历史口径是 5 轮（理由：超过 5 轮还没完成 = 这活太重/需求没说清，
# 该失败退出而不是让它磨，实测磨到 24 轮里有 19 轮白烧）。2026-10-15 用 HumanEval 164 题把口径拉出来重测：
# 同样本、同模型（deepseek-chat，温度 0.3）、同 DoD，max_iter=6 是 139/164 = 84.76%，
# max_iter=8 是 156/164 = 95.12%（+17 题得救、0 题变差），平均耗时反而从 7.1s 降到 4.3s/题；
# 对照 one-shot 93.29%。⇒ 6 轮是预算不够而非策略错，默认抬到 8；仍受步数/墙钟/token 三重预算约束，
# 更长的任务由派活方显式传 max_iterations（知情才加）。
DEFAULT_MAX_ITER = 8
# 编辑型任务（目标文件已存在 = 改旧代码）默认 12 轮。
# 依据（2026-10-16 实测 0/2 + trace 逐轮读）：编辑型的轮次大头花在「edit 不匹配 → 重读全文 → 再试」，
# 生成型 8 轮不够用。两种任务用一个数盖，就是把「策略错」当成「预算够」。
EDIT_DEFAULT_MAX_ITER = 12
TRACE_KEEP = 60


def _pick_max_iter(max_iterations, target_path):
    """调用方显式给了就听调用方的；没给按任务类型取默认（改旧文件 12 / 从零生成 8）。"""
    if max_iterations:
        return int(max_iterations)
    if target_path and os.path.isfile(target_path):
        return EDIT_DEFAULT_MAX_ITER
    return DEFAULT_MAX_ITER



class CodeRunLoopAgent(AtomicAgent):
    name = "code-runloop"
    version = "0.3.0"
    domain = "code"
    description = ("写码原子(真跑反馈闭环, agentic run_loop): 纯 stdlib 自包含, 不进 import 跨库活目录; "
                   "一次 LLM generate + 真工具执行回喂(设计v2), verify_cmd DoD 硬校验绿才算完成。")
    open_source = True
    provides = ["code.runloop", "code.patch"]
    depends_on = []
    inputs = ["task", "path", "output_dir", "verify", "language",
              "max_iterations", "fake_model", "edits", "write_root"]
    outputs = ["files", "summary", "verify_passed", "verify_cmd", "turns_used",
               "tool_log", "trace", "engine", "last_model_text"]

    def _register_defaults(self):
        self.register("code.runloop", self._runloop)
        self.register("code.patch", self._patch)

    def _patch(self, path=None, edits=None, verify=None, output_dir=None,
               write_root=None, timeout=120):
        """定点替换：按调用方给的 old→new 直接改盘 —— **零模型调用、零探索**。

        为什么单列一个能力（2026-09-21 用户拍板）：改一两行的活本来不需要模型，走 run_loop 却要
        5~6 轮云端调用，实测连派 4 次全烧在读文件上、零改动。这条路径只做确定性的事：
        预检（每条 old 唯一匹配，任一不中就一条也不落盘）→ 落盘 → 可选跑一次 DoD。

        输入: path 目标文件(必给); edits [{old,new},...]（也接受 [[old,new],...]）
              verify 可选 DoD 命令; output_dir DoD 的工作目录(缺省=目标文件所在目录)
              write_root 可选写盘白名单根(缺省=目标文件所在目录)
        输出: {ok, data:{files, changed, applied, verify_passed, verify_cmd,
                         verify_output, engine}}；ok = 落盘成功 且 (没给 verify 或 verify 绿)
        """
        if not path:
            return {"ok": False, "data": {}, "degraded": True,
                    "error": "缺少必需参数 path（定点替换要有明确的目标文件）"}
        if not edits:
            return {"ok": False, "data": {}, "degraded": True,
                    "error": "缺少必需参数 edits（[{old,new},...]；old 必须能唯一匹配）"}
        target = os.path.abspath(str(path))
        out_dir = os.path.normpath(str(output_dir or os.path.dirname(target)
                                       or DEFAULT_OUTPUT_DIR))
        roots = [write_root] if write_root else [os.path.dirname(target) or out_dir]

        r = tools.apply_edits(target, edits, roots=roots)
        data = {"files": [r.get("path", target)], "changed": bool(r.get("ok")),
                "applied": r.get("applied", []), "edits_count": len(edits),
                "output_dir": out_dir,
                "engine": "code-patch (确定性定点替换, 零模型调用)"}
        if not r.get("ok"):
            return {"ok": False, "data": data, "degraded": True,
                    "error": r.get("error", "定点替换失败")}

        if verify:
            v = tools.verify_cmd(verify, cwd=out_dir, timeout=int(timeout or 120))
            data["verify_cmd"] = verify
            data["verify_passed"] = bool(v.get("ok"))
            data["verify_output"] = (v.get("output") or "")[-2000:]
            if not v.get("ok"):
                return {"ok": False, "data": data, "degraded": True,
                        "error": "改完了但 DoD 没过(别当成功): %s" % verify}
        else:
            data["verify_cmd"] = None
            data["verify_passed"] = None       # 没给 DoD 就不假装验过
        return {"ok": True, "data": data}

    def _runloop(self, task=None, path=None, output_dir=None, verify=None,
                 language="python", max_iterations=None,
                 fake_model=None, model_config=None, write_root=None):
        """真跑反馈闭环写码。

        输入: task 任务描述; path 目标文件(权威, 必给做 DoD); verify DoD 命令
              (缺省且 path 以 .py 结尾 → 自动 python -m py_compile path);
              output_dir 工作目录(缺省 path 所在目录); fake_model='smoke' 走
              确定性自纠冒烟(不连网), 否则读 config 真调模型。
        输出: {ok, data:{files, verify_passed, turns_used, tool_log, trace, ...}}
        """
        if not task:
            return {"ok": False, "data": {}, "error": "缺少必需参数 task",
                    "degraded": True}
        target_path = os.path.abspath(path) if path else None
        out_dir = output_dir or (os.path.dirname(target_path) if target_path
                                 else DEFAULT_OUTPUT_DIR)
        out_dir = os.path.normpath(str(out_dir))

        llm_generate = None
        if str(fake_model or "").lower() == "smoke":
            if not target_path:
                return {"ok": False, "data": {}, "degraded": True,
                        "error": "fake_model=smoke 需提供 --path 作为目标文件"}
            from smoke_model import SmokeFake
            llm_generate = SmokeFake(target_path)

        trace = []
        _iters = _pick_max_iter(max_iterations, target_path)
        try:
            r = run_loop(task, target_path=target_path, output_dir=out_dir,
                         verify=verify, language=language,
                         llm_generate=llm_generate,
                         max_iterations=_iters,
                         config_path=model_config, trace=trace,
                         write_root=write_root,
                         allow_skip_verify=False)
        except Exception as e:  # noqa 引擎异常 → 降级不隐藏
            return {"ok": False, "data": {}, "degraded": True,
                    "error": f"run_loop 异常: {type(e).__name__}: {e}"}
        data = {k: v for k, v in r.items() if k != "ok"}
        data["trace"] = trace[-TRACE_KEEP:]
        data["fake_model"] = fake_model or None
        if r["ok"]:
            return {"ok": True, "data": data}
        return {"ok": False, "data": data,
                "error": r.get("reason", "run_loop 未通过 DoD"), "degraded": True}


agent = CodeRunLoopAgent()


def _print_trace(trace):
    print("\n── 轨迹(回合) ──")
    for t in trace:
        if t.get("stage") == "generate_start":
            print(f"[turn {t['turn']}] generate (hist_msgs={t.get('hist_msgs')})")
        elif t.get("stage") == "tool_calls":
            print(f"  → tool_calls ×{t.get('n')}: {t.get('content')!r}")
            obs = (t.get("obs") or "").replace("\n", " ")
            print(f"      obs: {obs[:180]}")
        elif t.get("stage") == "verify_fail":
            print(f"  ✗ DoD 失败 #{t.get('n')}: {t.get('out','')[:180]!r}")
        elif t.get("stage") == "verify_ok":
            print("  ✓ DoD 绿: " + str(t.get("verify_cmd")))
        elif t.get("stage") == "finish_length":
            print(f"  ! FinishReasonLength(len={t.get('len')}) → 续写")
    print("── 轨迹结束 ──\n")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(
        description="code-runloop 原子 CLI(真跑反馈闭环写码自测入口)")
    ap.add_argument("--capability", default="code.runloop",
                    choices=["code.runloop", "code.patch"])
    ap.add_argument("--task", default="实现一个 greet(name) 返回问候语, 纯标准库, 并确保可 import")
    ap.add_argument("--path", default=None, help="目标文件绝对路径(权威, 做 DoD)")
    ap.add_argument("--output_dir", default=None, help="工作目录(缺省 path 所在目录)")
    ap.add_argument("--verify", default=None,
                    help="DoD 校验命令(缺省 .py → python -m py_compile <path>)")
    ap.add_argument("--language", default="python")
    ap.add_argument("--max-iterations", type=int, default=None,
                    help="轮数上限（缺省按任务类型：改旧文件 12 / 从零生成 8）")
    ap.add_argument("--fake-model", default=None, choices=[None, "smoke", "none"],
                    help="smoke=确定性自纠冒烟(不连网); none/省略=读 config 真调模型")
    ap.add_argument("--verbose", action="store_true", help="打印回合轨迹")
    ap.add_argument("--async", dest="async_run", action="store_true",
                    help="提交后台作业，立刻返回 job_id（配合 --status 查询）")
    ap.add_argument("--status", default="", help="查询作业状态：--status <job_id>")
    ap.add_argument("--budget-tokens", type=int, default=0, help="token 上限，超限中止")
    ap.add_argument("--no-lease", action="store_true", help="不申请按路径租约（默认申请）")
    ap.add_argument("--json-only", action="store_true",
                    help="无头模式：stdout 只留 JSON（横幅转 stderr），退出码 0=ok / 2=被拒 / 3=校验未过")
    ap.add_argument("--edits-json", default=None,
                    help='code.patch 用：JSON 数组，也接受一个 JSON 文件的路径。'
                         '如 [{"old":"a=1","new":"a=2"}]')
    args = ap.parse_args()

    def _load_edits(raw):
        """edits 入参：既收内联 JSON，也收文件路径。

        命令行里带中文长 spec 很容易被 shell 撕碎，落成 .dispatch/*.json 再传路径更稳。
        先前只认内联字符串，传路径会报 "Expecting value: line 1 column 1"，
        看着像 JSON 格式错，其实只是没做文件分支（2026-11-20 实测踩到）。
        """
        if not raw:
            return None
        stripped = raw.strip()
        if stripped[:1] in ("[", "{"):
            return json.loads(stripped)
        if os.path.isfile(stripped):
            with open(stripped, encoding="utf-8") as f:
                return json.load(f)
        return json.loads(stripped)

    if args.status:
        sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..")))
        import jobs as _jobs
        print(json.dumps(_jobs.status(args.status), ensure_ascii=False, indent=2))
        sys.exit(0)

    if args.async_run:
        sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..")))
        import jobs as _jobs
        _argv = [a for a in sys.argv[1:] if a not in ("--async",)]
        print(json.dumps(_jobs.submit([__file__] + _argv, cwd=os.getcwd()), ensure_ascii=False))
        sys.exit(0)

    agent.load()
    _banner = f"══ {agent.name} 原子自测 ══ v{agent.version} status={agent.describe()['status']}"
    # --json-only：给无头调用方（WorkBuddy / Hermes / cron）用。stdout 只留 JSON，横幅走 stderr，
    # 否则调用方拿到的第一行是中文横幅，json.loads 直接失败（实测 2026-11-21）。
    print(_banner, file=sys.stderr if args.json_only else sys.stdout)
    # 入参按能力对齐: edits 只有 code.patch 收(传了 code.runloop 会因未知入参直接拒)。
    # code.patch 也不收 task/language/max_iterations/fake_model —— 硬塞会被原子拒成
    # "不收参数 'task'"，这条路径永远跑不通（2026-11-20 实测）。按能力分别组装。
    if args.capability == "code.patch":
        kw = dict(path=args.path, output_dir=args.output_dir, verify=args.verify)
        kw["edits"] = _load_edits(args.edits_json)
    else:
        kw = dict(task=args.task, path=args.path, output_dir=args.output_dir,
                  verify=args.verify, language=args.language,
                  max_iterations=args.max_iterations, fake_model=args.fake_model)
        if args.budget_tokens:
            kw["budget_tokens"] = args.budget_tokens
    _lease_mod = None
    if args.path and not args.no_lease and args.capability == "code.runloop":
        import lease as _lease_mod  # noqa: F811
        _owner = os.environ.get("CODEAGENT_JOB_ID") or ("pid-%d" % os.getpid())
        _lr = _lease_mod.acquire(args.path, _owner, ttl=max(600, int(args.max_iterations or 12) * 300))
        if not _lr.get("ok"):
            _msg = {"ok": False, "failure_class": "lease",
                    "reason": "该文件正被另一个作业占用：%s" % (_lr.get("holder") or "?")}
            print(json.dumps(_msg, ensure_ascii=False))
            sys.exit(2)

    try:
        r = agent.run(_capability=args.capability, **kw)
    finally:
        if _lease_mod is not None:
            _lease_mod.release(args.path, _owner)
    if r.get("ok") and args.verbose:
        _print_trace(r["data"].get("trace", []))
    _code = 0 if r.get("ok") else (2 if str(r.get("failure_class") or "") in ("denied", "scope", "lease") else 3)
    _jd = os.environ.get("CODEAGENT_JOB_DIR")
    if _jd:
        try:
            _payload = dict(r)
            _payload["_exit_code"] = _code
            with open(os.path.join(_jd, "result.json"), "w", encoding="utf-8") as _fh:
                json.dump(_payload, _fh, ensure_ascii=False, default=str)
        except OSError as _exc:  # fail-open: 结果落盘失败仍按退出码返回
            print("结果落盘失败：%s" % _exc, file=sys.stderr)

    print(json.dumps(r, ensure_ascii=False, indent=2 if not args.json_only else None, default=str))
    sys.exit(_code)
