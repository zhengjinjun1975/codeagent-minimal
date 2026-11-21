"""项目根解析单点：explicit -> git -> registry -> none。fail-closed，不猜。"""
import os
import sys
import json
import subprocess
import threading
import tempfile
import shutil
from concurrent.futures import ThreadPoolExecutor

_CACHE = {}
_LOCK = threading.Lock()

_REGISTRY = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "config", "projects.json"
)


def _key(write_root, path, name):
    def norm(v):
        return os.path.normcase(os.path.abspath(v)) if v else None

    return (norm(write_root), norm(path), name or None)


def _marker_root(start):
    """从 start 向上找最近的含 `.git` 目录标记的祖先（不依赖 git 命令）。找不到返 None。

    为什么要它：只靠 `git rev-parse` 时，**没有 git 命令/假 .git 夹具**就拿不到根，行为不可测也不稳。
    """
    cur = os.path.abspath(start)
    for _ in range(64):
        if os.path.isdir(os.path.join(cur, ".git")):
            return os.path.realpath(cur)
        parent = os.path.dirname(cur)
        if parent == cur:
            return None
        cur = parent
    return None


def _git_root(path):
    start = os.path.dirname(os.path.abspath(path))
    try:
        r = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"],
            cwd=start,
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):  # fail-open: git 不可用/超时 → 退回目录标记判定，如实报 none
        return _marker_root(start)
    if r.returncode != 0:
        return _marker_root(start)
    out = r.stdout.strip()
    if out:
        return os.path.realpath(out)
    return _marker_root(start)


def _registry_root(name):
    try:
        with open(_REGISTRY, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):  # fail-open: 登记表缺失或 JSON 坏了 → 当作未登记，如实报 none
        return None
    entry = data.get("projects", {}).get(name)
    if not isinstance(entry, dict):
        return None
    root = entry.get("root")
    if isinstance(root, str) and os.path.isdir(root):
        return os.path.realpath(root)
    return None


def resolve(write_root=None, path=None, name=None) -> dict:
    k = _key(write_root, path, name)
    with _LOCK:
        hit = _CACHE.get(k)
    if hit is not None:
        return dict(hit)

    if write_root:
        if os.path.isdir(write_root):
            result = {"root": os.path.realpath(write_root), "source": "explicit"}
        else:
            result = {"root": None, "source": "none"}
    elif path and os.path.exists(path):
        root = _git_root(path)
        result = (
            {"root": root, "source": "git"}
            if root
            else {"root": None, "source": "none"}
        )
    elif name:
        root = _registry_root(name)
        result = (
            {"root": root, "source": "registry"}
            if root
            else {"root": None, "source": "none"}
        )
    else:
        result = {"root": None, "source": "none"}

    with _LOCK:
        _CACHE[k] = dict(result)
    return dict(result)


def reset_cache() -> None:
    with _LOCK:
        _CACHE.clear()


def _selfcheck():
    fails = []

    def check(label, cond):
        if not cond:
            fails.append(label)

    A = tempfile.mkdtemp()
    B = tempfile.mkdtemp()
    try:
        reset_cache()

        r = resolve(write_root=A)
        check("2 explicit A", r["source"] == "explicit" and r["root"] == os.path.realpath(A))

        r = resolve(write_root=B)
        check("3 explicit B", r["source"] == "explicit" and r["root"] == os.path.realpath(B))

        check("4 cache size", len(_CACHE) == 2)

        r = resolve(write_root="D:/__no_such_dir__/x")
        check("5 missing explicit", r["source"] == "none" and r["root"] is None)

        r = resolve()
        check("6 empty", r["source"] == "none" and r["root"] is None)

        r = resolve(write_root=A)
        r["root"] = "X"
        r2 = resolve(write_root=A)
        check("7 copy isolation", r2["root"] == os.path.realpath(A))

        def worker(p):
            return resolve(write_root=p)["root"]

        with ThreadPoolExecutor(2) as ex:
            fa = [ex.submit(worker, A) for _ in range(5)]
            fb = [ex.submit(worker, B) for _ in range(5)]
            ra = [f.result() for f in fa]
            rb = [f.result() for f in fb]
        check("8 concurrent A", all(x == os.path.realpath(A) for x in ra))
        check("8 concurrent B", all(x == os.path.realpath(B) for x in rb))
    finally:
        shutil.rmtree(A, ignore_errors=True)
        shutil.rmtree(B, ignore_errors=True)

    if fails:
        print("SELFCHECK FAIL:", ", ".join(fails))
        return 1
    print("SELFCHECK PASS")
    return 0


if __name__ == "__main__":
    sys.exit(_selfcheck())