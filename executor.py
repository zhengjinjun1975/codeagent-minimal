# -*- coding: utf-8 -*-
"""executor.py — 执行器抽象（P5 第一步，接口就位、隔离未实现）

背景：MSRC 安全服务准则把 Windows Server Containers 列为「非安全边界」，AppContainer 才是；
原生组合上限是 AppContainer(LPAC) + 受限令牌 + Job Object，更强需 WSL2 + gVisor/microVM。

本文件只做两件事：
  1) 定义统一接口，让上层不关心"在哪执行"；
  2) 把未实现的隔离实现显式标成不可用（fail-closed），绝不静默退回 Local。
     —— 静默退回会让"以为有沙箱"变成安全事故。

真正的实现（AppContainer / WSL2）要先过兼容性实验，通过了再替换 RestrictedTokenExecutor。
"""
from __future__ import annotations

import subprocess
from typing import Optional


class SandboxUnavailable(RuntimeError):
    """请求了隔离执行器但当前环境/实现不可用。"""


class Executor:
    name = "base"

    def run(self, cmd: str, cwd: Optional[str] = None, timeout: int = 60,
            env: Optional[dict] = None) -> dict:
        raise NotImplementedError


class LocalExecutor(Executor):
    """本机直接执行：没有隔离，只有审批闸与路径白名单。"""

    name = "local"

    def run(self, cmd, cwd=None, timeout=60, env=None) -> dict:
        p = subprocess.run(str(cmd), shell=True, cwd=cwd, env=env, capture_output=True,
                           text=True, timeout=int(timeout), errors="replace")
        return {"exit_code": p.returncode, "stdout": p.stdout or "", "stderr": p.stderr or "",
                "sandbox": self.name}


class RestrictedTokenExecutor(Executor):
    """AppContainer + 受限令牌 + Job Object（未实现）。

    刻意不提供"降级到 Local"的分支：调用方要么拿到真隔离，要么明确失败。
    """

    name = "appcontainer"

    def run(self, cmd, cwd=None, timeout=60, env=None) -> dict:
        raise SandboxUnavailable(
            "AppContainer 执行器尚未实现（Windows 原生上限 = AppContainer+受限令牌+Job Object）。"
            "在完成兼容性实验之前，请显式使用 local 执行器，不要假设已有隔离。")


class WslExecutor(Executor):
    """WSL2 内执行（本机实测 Ubuntu 2 可用）。

    为什么选它作为"真隔离"的第一实现：不需要管理员、不依赖容器、文件系统边界由 WSL 提供；
    代价是有路径映射与少量启动开销（冷启动约 1 秒级，热启动更快）。
    """

    name = "wsl2"

    def __init__(self, distro: str = "", user: str = ""):
        self.distro = distro
        self.user = user

    @staticmethod
    def to_wsl_path(win_path: str) -> str:
        """D:\a\b → /mnt/d/a/b（只处理盘符路径，UNC 原样返回）。"""
        p = str(win_path or "").replace("\\", "/")
        if len(p) >= 2 and p[1] == ":":
            return "/mnt/" + p[0].lower() + p[2:]
        return p

    def run(self, cmd, cwd=None, timeout=60, env=None) -> dict:
        script = str(cmd)
        if cwd:
            script = "cd '%s' && %s" % (self.to_wsl_path(cwd), script)
        args = ["wsl.exe"]
        if self.distro:
            args += ["-d", self.distro]
        if self.user:
            args += ["-u", self.user]
        args += ["--", "bash", "-lc", script]
        try:
            p = subprocess.run(args, capture_output=True, timeout=int(timeout))
        except subprocess.TimeoutExpired:
            return {"exit_code": 124, "stdout": "", "stderr": "wsl 超时", "sandbox": self.name}
        out = (p.stdout or b"").decode("utf-8", "replace")
        err = (p.stderr or b"").decode("utf-8", "replace")
        return {"exit_code": p.returncode, "stdout": out, "stderr": err, "sandbox": self.name}


def get_executor(kind: str = "local") -> Executor:
    kind = (kind or "local").strip().lower()
    if kind in ("local", "none"):
        return LocalExecutor()
    if kind in ("appcontainer", "restricted", "sandbox"):
        return RestrictedTokenExecutor()
    if kind in ("wsl", "wsl2"):
        return WslExecutor()
    raise ValueError("不认识的执行器：%s（可选 local / appcontainer）" % kind)
