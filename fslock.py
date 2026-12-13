# -*- coding: utf-8 -*-
"""fslock.py — 跨进程文件锁（单一实现，journal 与写盘共用）

为什么要单独一层：原先 `run_journal` 里手写了一份，`tools.write` 没有；
并发写同一文件"最后写者赢"且完全静默。锁要只有一份实现，才不会被某处遗漏。
"""
from __future__ import annotations

import contextlib
import os


def _acquire(fh) -> None:
    """按平台给文件句柄加独占锁；锁不可用就 fail-open。"""
    try:
        if os.name == "nt":
            import msvcrt
            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
    except OSError:  # fail-open: 锁不可用时仍有进程内锁兜底
        pass


def _release(fh) -> None:
    """解锁并关闭；解锁失败不影响结果。"""
    try:
        if os.name == "nt":
            import msvcrt
            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
    except OSError:  # fail-open: 解锁失败不影响结果
        pass
    fh.close()


@contextlib.contextmanager
def file_lock(lock_path: str):
    """占用 lock_path；拿不到锁也继续（fail-open），由调用方的前置检查兜底。"""
    fh = None
    try:
        os.makedirs(os.path.dirname(lock_path) or ".", exist_ok=True)
    except OSError:  # fail-open: 目录建不出来就退化为不加锁
        pass
    try:
        fh = open(lock_path, "a+b")
        _acquire(fh)
        yield
    finally:
        if fh is not None:
            _release(fh)
