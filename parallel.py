# -*- coding: utf-8 -*-
"""parallel.py — 多 agent 并行的"能做/不能做"边界（P7）

证据先说清楚：
  - Anthropic 官方做法是**每个会话一个 git worktree**，文件隔离靠 worktree，不靠提示词约束；
  - 但"角色团队"收益极小：四角色团队 SWE-bench 72.2% 对最好单 agent 71.8%（arXiv:2602.01465）；
    微软 Azure SRE 的经验是超过 4 次交接几乎必失败。

所以这里只做两件事，不做"多角色开会"：
  1) 独立任务的并行执行（各自 worktree，互不踩文件）；
  2) 冲突前置判定：文件集合有交集的任务不许并行，直接拒。
合并仍由人/上层流程决定，不自动 push。
"""
from __future__ import annotations

import os
import subprocess
from concurrent.futures import ThreadPoolExecutor
from typing import Callable, Dict, List


def _git(repo: str, *args: str, timeout: int = 120) -> subprocess.CompletedProcess:
    return subprocess.run(["git"] + list(args), cwd=repo, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=timeout)


def worktree_add(repo: str, name: str, branch: str = "") -> dict:
    """在 .codeagent/worktrees/<name> 建隔离工作区；返回 {ok, path, branch, error}。"""
    path = os.path.join(repo, ".codeagent", "worktrees", name)
    branch = branch or ("agent/" + name)
    r = _git(repo, "worktree", "add", "-b", branch, path, "HEAD")
    if r.returncode != 0 and "already exists" in (r.stderr or ""):
        r = _git(repo, "worktree", "add", path, branch)
    return {"ok": r.returncode == 0, "path": path, "branch": branch,
            "error": (r.stderr or "").strip()[:200]}


def worktree_remove(repo: str, path: str) -> dict:
    r = _git(repo, "worktree", "remove", "--force", path)
    return {"ok": r.returncode == 0, "error": (r.stderr or "").strip()[:200]}


def detect_conflicts(tasks: List[dict]) -> List[dict]:
    """tasks: [{"name":..., "files":[...]}]；返回冲突对，空列表=可并行。"""
    seen: Dict[str, str] = {}
    conflicts = []
    for t in tasks:
        for f in t.get("files") or []:
            key = os.path.normcase(os.path.normpath(str(f)))
            if key in seen and seen[key] != t.get("name"):
                conflicts.append({"file": f, "a": seen[key], "b": t.get("name")})
            seen[key] = t.get("name")
    return conflicts


def _recommend_parallel(max_parallel: int) -> int:
    """没显式给并发度时问机器画像；摸不到就 fail-open 退到 2。"""
    if max_parallel:
        return max_parallel
    try:
        import machine_profile as _mp
        return _mp.recommend_parallel()
    except Exception:  # fail-open: 摸不到机器就退到 2
        return 2


def _run_one(j: dict, wt: dict, worker: Callable[[dict, str], dict]) -> dict:
    """单任务执行 + worker 异常兜底；结果补齐 task/branch 身份字段。"""
    try:
        r = worker(j, wt["path"]) or {}
    except Exception as exc:
        r = {"ok": False, "reason": "worker 异常：%s" % exc}
    r = dict(r)
    r["task"] = j.get("name")
    r["branch"] = wt["branch"]
    return r


def _make_trees(repo: str, jobs: List[dict]):
    """为每个任务建 worktree；返回 (trees, error)。任一失败即整体返回。"""
    trees: Dict[str, dict] = {}
    for j in jobs:
        name = str(j.get("name") or "job")
        wt = worktree_add(repo, name)
        if not wt.get("ok"):
            return trees, "worktree 创建失败：%s" % wt.get("error")
        trees[name] = wt
    return trees, None


def run_worktree_jobs(repo: str, jobs: List[dict], worker: Callable[[dict, str], dict],
                      max_parallel: int = 0, cleanup: bool = True) -> dict:
    """多任务并行：每个任务一个 worktree，文件隔离由 git 保证。

    worker(job, worktree_path) -> {"ok": bool, ...}
    有文件交集直接拒（不做"最后写者赢"）；cleanup=True 时收尾删除工作区（保留分支）。
    """
    conflicts = detect_conflicts(jobs)
    if conflicts:
        return {"ok": False, "reason": "任务文件有交集，不能并行", "conflicts": conflicts,
                "results": []}
    trees, err = _make_trees(repo, jobs)
    if err:
        return {"ok": False, "reason": err, "results": []}

    n = max(1, int(_recommend_parallel(max_parallel)))
    with ThreadPoolExecutor(max_workers=n) as pool:
        results = list(pool.map(lambda j: _run_one(j, trees[str(j.get("name"))], worker), jobs))

    if cleanup:
        for wt in trees.values():
            worktree_remove(repo, wt["path"])
    return {"ok": all(r.get("ok") for r in results), "results": results, "conflicts": []}


def run_parallel(tasks: List[dict], worker: Callable[[dict], dict], max_parallel: int = 0) -> dict:
    """并行跑独立任务。有文件交集直接拒（宁可少跑，不要互相覆盖）。

    worker(task) -> {"ok": bool, ...}；异常按失败记，不吞。
    max_parallel=0 → 按本机核数推荐（machine_profile.recommend_parallel）。
    """
    conflicts = detect_conflicts(tasks)
    if conflicts:
        return {"ok": False, "reason": "任务文件有交集，不能并行", "conflicts": conflicts,
                "results": []}
    if not max_parallel:
        try:
            import machine_profile as _mp
            max_parallel = _mp.recommend_parallel()
        except Exception:  # fail-open: 摸不到机器就退到 2，别退到串行也别拉满
            max_parallel = 2
    max_parallel = max(1, int(max_parallel))
    results: List[dict] = []

    def _one(t: dict) -> dict:
        try:
            r = worker(t) or {}
        except Exception as exc:
            r = {"ok": False, "reason": "worker 异常：%s" % exc}
        r = dict(r)
        r["task"] = t.get("name")
        return r

    with ThreadPoolExecutor(max_workers=max_parallel) as pool:
        for r in pool.map(_one, tasks):
            results.append(r)
    return {"ok": all(r.get("ok") for r in results), "results": results, "conflicts": []}
