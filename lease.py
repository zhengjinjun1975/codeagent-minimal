# -*- coding: utf-8 -*-
"""lease.py — 按路径的作业租约

为什么：写盘有锁只保证"不会写坏"，不保证"两个 agent 不会互相覆盖语义改动"。
两个无头调用同改一个文件时，结果是最后写者赢，而且谁都不知道对方存在。

做法：以文件路径为键的租约目录，同一路径同时只允许一个持有者；带 TTL，
持有者崩溃后过期可被接管（不让死锁把人挡在外面）。
"""
from __future__ import annotations

import json
import os
import time

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".codeagent", "leases")
DEFAULT_TTL = 3600


def _key(path: str) -> str:
    import hashlib
    norm = os.path.normcase(os.path.abspath(str(path)))
    return hashlib.sha1(norm.encode("utf-8", "replace")).hexdigest()[:16]


def acquire(path: str, owner: str, ttl: int = DEFAULT_TTL, root: str = None) -> dict:
    """拿路径租约。已被活着的别人持有 → ok=False 且告诉你是谁。"""
    root = root or ROOT
    os.makedirs(root, exist_ok=True)
    f = os.path.join(root, _key(path) + ".json")
    now = time.time()
    if os.path.exists(f):
        try:
            cur = json.load(open(f, encoding="utf-8"))
        except (OSError, ValueError):  # fail-open: 租约文件坏了按过期处理，不让坏文件永久锁死
            cur = {}
        age = now - float(cur.get("ts") or 0)
        _ttl = cur.get("ttl")
        _ttl = float(ttl) if _ttl is None else float(_ttl)
        if cur.get("owner") not in (None, owner) and age < _ttl:
            return {"ok": False, "holder": cur.get("owner"), "age_s": round(age, 1),
                    "path": path}
    try:
        with open(f, "w", encoding="utf-8") as fh:
            json.dump({"path": os.path.abspath(str(path)), "owner": owner,
                       "ts": now, "ttl": int(ttl)}, fh, ensure_ascii=False)
    except OSError as exc:
        return {"ok": False, "error": "租约写入失败：%s" % exc}
    return {"ok": True, "owner": owner, "path": path}


def release(path: str, owner: str, root: str = None) -> dict:
    root = root or ROOT
    f = os.path.join(root, _key(path) + ".json")
    try:
        cur = json.load(open(f, encoding="utf-8"))
        if cur.get("owner") != owner:
            return {"ok": False, "error": "不是持有者，不能释放"}
        os.remove(f)
        return {"ok": True}
    except (OSError, ValueError) as exc:  # fail-open: 没有租约或文件坏了都视为已释放，不让释放失败卡住流程
        return {"ok": True, "note": "无有效租约（%s）" % type(exc).__name__}


def holder(path: str, root: str = None) -> dict:
    root = root or ROOT
    f = os.path.join(root, _key(path) + ".json")
    try:
        return json.load(open(f, encoding="utf-8"))
    except (OSError, ValueError):  # fail-open: 没有租约就返回空，调用方按"无人持有"处理
        return {}
