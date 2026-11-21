# -*- coding: utf-8 -*-
"""checklists.py — 三类审查的清单与提示词（按证据驱动，不靠"你仔细看看"）

依据：
- 2026-09 的系统评测（harnesseval）：同一模型下，带 harness 的审查在 39/42 组对照里
  比一次性提示召回更高，平均 +0.135，最高 1.63×；
- 所以审查不该是一句"找找 bug"，而要：分类清单 + 要求给出代码证据 + 分级。
"""
from __future__ import annotations

CHECKLISTS = {
    "bug": [
        "边界：空集合/单元素/0/负数/超长输入是否处理",
        "类型：None/字符串数字混用/整数除法/浮点比较",
        "状态：可变默认值、共享引用、就地修改入参",
        "异常：吞异常、错误码当成功、失败后继续写",
        "并发：共享状态无锁、重复释放、竞态窗口",
    ],
    "boundary": [
        "路径：用户输入拼路径、.. 穿越、符号链接/junction 逃逸",
        "权限：越权读写、未校验 root、临时文件权限",
        "编码：非 UTF-8、BOM、超长行、NUL 字符",
        "资源：无上限读取、无限循环、无超时子进程",
    ],
    "security": [
        "注入：命令拼接（shell=True）、SQL 拼接、模板注入",
        "凭据：硬编码密钥/token、日志打印敏感字段",
        "反序列化：pickle/yaml.load/eval 处理外部输入",
        "认证授权：缺鉴权、IDOR（直接用请求里的 id）",
        "出口：把内部错误堆栈/配置返回给外部",
    ],
}

_KIND_CN = {"bug": "缺陷", "boundary": "边界", "security": "安全"}


def merged_checklist() -> list:
    """三类合并：分 kind 跑会漏（路径穿越属边界、吞异常属缺陷），合并一次更稳。"""
    out = []
    for k in ("bug", "boundary", "security"):
        out.append("【%s】" % k)
        out.extend(CHECKLISTS[k])
    return out


def build_prompt(kind: str, files_text: str, naive: bool = False) -> str:
    if kind == "all":
        items = "\n".join("- " + x for x in merged_checklist())
        return (
            "你在做综合审查（缺陷/边界/安全）。逐条对照清单，只报有代码证据的问题。\n"
            "规则：\n"
            "1) 每条给出 evidence（可引用的代码片段）与 line（未知写 0）；\n"
            "2) 不报风格问题；同一问题只报一次；\n"
            "3) 没有命中就返回空数组，不要凑数。\n\n"
            "清单：\n%s\n\n"
            "只输出 JSON：{\"findings\":[{\"issue\":str,\"evidence\":str,\"severity\":\"critical|major|minor\",\"line\":int}]}\n\n"
            "代码：\n%s" % (items, files_text))
    kind = kind if kind in CHECKLISTS else "bug"
    if naive:
        return ("Review this code and report bugs.\n"
                "只输出 JSON：{\"findings\":[{\"issue\":str,\"evidence\":str,"
                "\"severity\":\"critical|major|minor\",\"line\":int}]}\n\n" + files_text)
    items = "\n".join("- " + x for x in CHECKLISTS[kind])
    return (
        "你在做%s审查。逐条对照下面的清单，只报有代码证据的问题。\n"
        "规则：\n"
        "1) 每条必须给出 evidence（代码里可直接引用的片段）与 line（行号，未知写 0）；\n"
        "2) 不要报风格问题；不要重复同一问题；\n"
        "3) 没有命中就返回空数组，不要凑数。\n\n"
        "清单（%s）：\n%s\n\n"
        "只输出 JSON：{\"findings\":[{\"issue\":str,\"evidence\":str,\"severity\":\"critical|major|minor\",\"line\":int}]}\n\n"
        "代码：\n%s" % (_KIND_CN[kind], kind, items, files_text)
    )
