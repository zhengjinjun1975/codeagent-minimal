# -*- coding: utf-8 -*-
"""run_journal.py — 一次运行 = 一个 append-only journal（P2）

为什么：状态现在散在 hooks 事件、task-state 原子、cost_ledger、快照目录、内存 RunBudget 五处，
halted 之后没有权威依据续跑，审计要拼五份文件。这里把"这一跑发生了什么"收成一条时间线。

格式：`.codeagent/runs/<run_id>/journal.jsonl`，每行一个事件：
    {"seq":1,"ts":...,"kind":"run.start","task":"..."}
    {"seq":2,"ts":...,"kind":"step","tool":"write","ok":true}
    {"seq":3,"ts":...,"kind":"run.end","ok":true,"turns":3}

只追加、不改写；坏了最多丢最后一行，前面的仍可读（这是选 JSONL 而不是 JSON 的原因）。
"""
from __future__ import annotations

import json
import re
import os
import contextlib
import threading
import time
import uuid

DEFAULT_ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".codeagent", "runs")


def _dir(run_id: str, root: str = None) -> str:
    return os.path.join(root or DEFAULT_ROOT, run_id)


def new_run(task: str = "", root: str = None) -> str:
    run_id = "%s-%s" % (time.strftime("%Y%m%d-%H%M%S"), uuid.uuid4().hex[:6])
    os.makedirs(_dir(run_id, root), exist_ok=True)
    append(run_id, "run.start", root=root, task=(task or "")[:300])
    return run_id


_TLOCK = threading.Lock()

_SECRET_PAT = re.compile(
    r"(sk-[A-Za-z0-9_\-]{12,}|gh[pousr]_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}"
    r"|(?:api[_-]?key|token|passwd|pwd)\s*[=:]\s*[^\s,;\"']{6,})", re.I)


def _redact(obj):
    """审计日志不存明文凭据：命中即替换为 [REDACTED]。"""
    if isinstance(obj, str):
        return _SECRET_PAT.sub("[REDACTED]", obj)
    if isinstance(obj, dict):
        return {k: _redact(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_redact(v) for v in obj]
    return obj


def _lock_fh(fh) -> None:
    """跨平台加独占锁；拿不到锁也继续，靠 seq 去重兜底。"""
    try:
        if os.name == "nt":
            import msvcrt
            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
    except OSError:
        pass  # fail-open: 跨进程锁不可用时仍有进程内锁


def _unlock_fh(fh) -> None:
    """解锁并关闭；解锁失败不影响写入结果。"""
    try:
        if os.name == "nt":
            import msvcrt
            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
    except OSError:
        pass  # fail-open: 解锁失败不影响写入结果
    fh.close()


@contextlib.contextmanager
def _file_lock(lock_path: str):
    """跨进程互斥（Windows 用 msvcrt，类 Unix 用 fcntl）。拿不到锁也要继续，靠 seq 去重兜底。"""
    fh = None
    try:
        fh = open(lock_path, "a+b")
        _lock_fh(fh)
        yield
    finally:
        if fh is not None:
            _unlock_fh(fh)


def append(run_id: str, kind: str, root: str = None, **fields) -> bool:
    """追加一条事件。写失败返回 False，绝不抛（journal 是旁路，不能拖垮主流程）。

    并发下"读最后一条算 seq"不是原子的：4 线程写 40 条实测出 18 个重复 seq。
    这里用进程内锁 + 文件锁把"读 seq + 追加"锁成一步。
    """
    path = os.path.join(_dir(run_id, root), "journal.jsonl")
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with _TLOCK, _file_lock(path + ".lock"):
            rec = {"seq": _next_seq(path), "ts": round(time.time(), 3), "kind": kind}
            rec.update(_redact(fields))
            with open(path, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
        return True
    except OSError:
        return False  # fail-open: journal 写失败不能影响主流程


def _next_seq(path: str) -> int:
    try:
        with open(path, encoding="utf-8") as fh:
            lines = [x for x in fh.read().splitlines() if x.strip()]
        if not lines:
            return 1
        return int(json.loads(lines[-1]).get("seq", len(lines))) + 1
    except (OSError, ValueError):  # fail-open: journal 读不到或最后一行坏掉就从头计 seq
        return 1


def _parse_line(line: str):
    """单行 JSON 解析；空行/坏行返回 None，不让整条时间线读不出来。"""
    line = line.strip()
    if not line:
        return None
    try:
        return json.loads(line)
    except ValueError:  # fail-open: 单行 JSON 坏掉就跳过
        return None


def timeline(run_id: str, root: str = None) -> list:
    path = os.path.join(_dir(run_id, root), "journal.jsonl")
    try:
        with open(path, encoding="utf-8") as fh:
            return [e for e in (_parse_line(line) for line in fh) if e is not None]
    except OSError:  # fail-open: journal 不存在/不可读时返回空时间线
        return []


def resume_state(run_id: str, root: str = None) -> dict:
    """续跑依据：已完成哪些 step、最后一次 run.end 是否成功。"""
    ev = timeline(run_id, root)
    steps = [e for e in ev if e.get("kind") == "step"]
    ends = [e for e in ev if e.get("kind") == "run.end"]
    return {"run_id": run_id, "steps": len(steps),
            "completed": [e.get("tool") for e in steps if e.get("ok")],
            "last_ok": bool(ends[-1].get("ok")) if ends else None,
            "closed": bool(ends)}
