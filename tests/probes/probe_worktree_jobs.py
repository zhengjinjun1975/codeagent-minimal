# -*- coding: utf-8 -*-
"""probe_worktree_jobs.py — 多任务并行（worktree 调度）

期望：
  W1 两个任务各自 worktree 并行，互不影响主工作区
  W2 文件交集任务被拒
  W3 cleanup 后工作区删除，分支保留
  W4 worker 异常按失败记，不拖垮其它任务
"""
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

import parallel as P  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (("  " + str(detail)[:200]) if detail else ""))
    if not cond:
        FAILS.append(name)


def _repo():
    d = tempfile.mkdtemp(prefix="wtj-")
    subprocess.run(["git", "init", "-q"], cwd=d)
    open(os.path.join(d, "a.txt"), "w").write("base\n")
    subprocess.run(["git", "add", "-A"], cwd=d)
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "i"], cwd=d)
    return d


def main():
    repo = _repo()

    def worker(job, path):
        open(os.path.join(path, job["name"] + ".txt"), "w").write("x\n")
        return {"ok": True, "path": path}

    jobs = [{"name": "j1", "files": ["j1.txt"]}, {"name": "j2", "files": ["j2.txt"]}]
    r = P.run_worktree_jobs(repo, jobs, worker, max_parallel=2)
    main_clean = not os.path.exists(os.path.join(repo, "j1.txt")) and \
                 not os.path.exists(os.path.join(repo, "j2.txt"))
    check("W1 并行完成且主区未污染", r["ok"] and len(r["results"]) == 2 and main_clean, r["results"])
    check("W3 cleanup 后工作区已清理",
          not os.path.exists(os.path.join(repo, ".codeagent", "worktrees", "j1")))

    r2 = P.run_worktree_jobs(repo, [{"name": "a", "files": ["s.py"]},
                                    {"name": "b", "files": ["s.py"]}], worker)
    check("W2 文件交集被拒", r2["ok"] is False and r2.get("conflicts"), r2.get("reason"))

    def boom(job, path):
        if job["name"] == "bad":
            raise RuntimeError("挂了")
        return {"ok": True}
    r3 = P.run_worktree_jobs(repo, [{"name": "good2", "files": ["g.txt"]},
                                    {"name": "bad", "files": ["b.txt"]}], boom)
    check("W4 异常按失败记", r3["ok"] is False and any("异常" in str(x.get("reason"))
                                                    for x in r3["results"]), r3["results"])

    print("\n%s %d/%d" % ("OK" if not FAILS else "FAILED", 4 - len(FAILS), 4))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
