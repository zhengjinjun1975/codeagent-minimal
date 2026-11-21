# -*- coding: utf-8 -*-
"""jobs.py — 无头异步作业（提交 / 查询）

为什么：MCP 与 CLI 都是同步阻塞，一个跑十分钟的任务会把调用方挂住，
而 Hermes / WorkBuddy 这类调用方需要"提交后去干别的，回头查结果"。

契约：
  submit(argv) -> {"job_id", "log"}     子进程独立跑，结果落 result.json
  status(id)   -> {"state", "exit_code", "result", "log_tail"}
state: running | done | failed | unknown
"""
from __future__ import annotations

import os
import subprocess
import sys
import time
import uuid

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".codeagent", "jobs")


def _dir(job_id: str, root: str = None) -> str:
    return os.path.join(root or ROOT, job_id)


def submit(argv: list, cwd: str = None, root: str = None) -> dict:
    job_id = time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]
    d = _dir(job_id, root)
    os.makedirs(d, exist_ok=True)
    log = os.path.join(d, "out.log")
    env = dict(os.environ)
    env["CODEAGENT_JOB_ID"] = job_id
    env["CODEAGENT_JOB_DIR"] = d
    with open(log, "ab") as fh:
        p = subprocess.Popen([sys.executable] + [str(a) for a in argv], cwd=cwd, env=env,
                             stdout=fh, stderr=subprocess.STDOUT,
                             creationflags=(subprocess.CREATE_NO_WINDOW
                                            if os.name == "nt" else 0))
    with open(os.path.join(d, "pid"), "w", encoding="utf-8") as fh:
        fh.write(str(p.pid))
    return {"job_id": job_id, "dir": d, "log": log, "pid": p.pid}


def status(job_id: str, root: str = None) -> dict:
    d = _dir(job_id, root)
    if not os.path.isdir(d):
        return {"state": "unknown", "job_id": job_id, "error": "没有这个作业"}
    res_path = os.path.join(d, "result.json")
    out = {"job_id": job_id, "dir": d}
    if os.path.exists(res_path):
        try:
            import json
            out["result"] = json.load(open(res_path, encoding="utf-8"))
            out["exit_code"] = out["result"].get("_exit_code")
            out["state"] = "done" if out["exit_code"] == 0 else "failed"
        except (OSError, ValueError) as exc:  # fail-open: 结果文件半截时按运行中报，不假报成功
            out["state"] = "running"
            out["note"] = "结果文件未写完：%s" % type(exc).__name__
    else:
        out["state"] = "running"
        try:
            out["pid"] = int(open(os.path.join(d, "pid"), encoding="utf-8").read().strip())
        except (OSError, ValueError):  # fail-open: 没有 pid 也照样能查日志
            out["pid"] = None
        out["elapsed_s"] = round(time.time() - os.path.getmtime(d), 1)
    log = os.path.join(d, "out.log")
    if os.path.exists(log):
        try:
            with open(log, "rb") as fh:
                fh.seek(0, os.SEEK_END)
                size = fh.tell()
                fh.seek(max(0, size - 800))
                out["log_tail"] = fh.read().decode("utf-8", "replace")
        except OSError:  # fail-open: 日志读不到不影响状态判定
            pass
    return out
