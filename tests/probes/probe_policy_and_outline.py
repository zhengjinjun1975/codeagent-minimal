# -*- coding: utf-8 -*-
"""probe_policy_and_outline.py — 云端口径 + 目标文件摘要预载

口径（用户最终明确）：**代码一律云端**。CodeAgent 内不用任何本地模型——
ornith 9B 也不用，4B 更不用；测试/排查类任务同样走云端。

依据：ReCUBE（arXiv:2603.25770）指出仓库级上下文利用是独立能力维度——先把目标文件签名给模型，
省掉"先读两轮再动手"的浪费。

期望：
  P1 本地 ornith → 拒（failure_class=policy）
  P2 本地 4B(agent_AB_sft) → 拒
  P3 云端 deepseek → 放行
  P4 首条消息带目标文件签名摘要
  P7 摘要不含函数体
"""
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "agents", "code", "code-runloop"))
sys.path.insert(0, ROOT)

import run_loop as RL  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (("  " + str(detail)[:200]) if detail else ""))
    if not cond:
        FAILS.append(name)


def main():
    import llm
    orig = llm.load_config

    def local(model):
        llm.load_config = lambda *a, **k: {"ok": True, "config": {
            "type": "ollama", "base_url": "http://localhost:11434", "model": model}}

    try:
        local("ornith:latest")
        v_code = RL._model_policy_violation("把 add 函数改成返回 a-b")
        v_test = RL._model_policy_violation("跑一下冒烟测试，看哪里报错")
        r1 = RL.run_loop("把 add 修好", target_path=os.path.join(tempfile.mkdtemp(), "a.py"))
        local("agent_AB_sft:latest")
        v_4b = RL._model_policy_violation("跑一下测试找出 bug")
        llm.load_config = lambda *a, **k: {"ok": True, "config": {"type": "openai",
                                                                "base_url": "https://api.deepseek.com/v1", "model": "deepseek-chat"}}
        v_cloud = RL._model_policy_violation("把 add 修好")
    finally:
        llm.load_config = orig
    check("P1 ornith 做代码改动被拒", v_code is not None and "云端" in v_code, v_code)
    check("P2 ornith 做测试被放行", v_test is None, v_test)
    check("P3 4B 一律禁用", v_4b is not None and "9B" in v_4b, v_4b)
    check("P4 云端放行", v_cloud is None, v_cloud)
    check("P5 run_loop 对代码改动拒本地", (not r1.get("ok")) and r1.get("failure_class") == "policy",
          r1.get("reason"))

    # P3/P4 摘要
    d = tempfile.mkdtemp(prefix="outline-")
    f = os.path.join(d, "m.py")
    with open(f, "w", encoding="utf-8") as fh:
        fh.write("import os\n\n\ndef add(a, b):\n    secret_body_marker = 1\n    return a + b\n\n\nclass K:\n    pass\n")
    seen = {}

    def fake(messages):
        seen["first"] = messages[1]["content"]
        return {"content": "看过了，无需改动。", "finish_reason": "stop"}

    RL.run_loop("看看这个文件", target_path=f, output_dir=d, llm_generate=fake,
                max_iterations=1, allow_skip_verify=True)
    first = seen.get("first", "")
    check("P6 首条消息带签名摘要", "[目标文件现状摘要" in first and "def add(a, b):" in first
          and "class K:" in first, first[-200:])
    check("P7 摘要不含函数体", "secret_body_marker" not in first)

    print("\n%s %d/%d" % ("OK" if not FAILS else "FAILED", 7 - len(FAILS), 7))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
