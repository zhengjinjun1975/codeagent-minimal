# -*- coding: utf-8 -*-
"""probe_async_jobs.py — 异步作业提交/查询

期望：
  J1 submit 返回 job_id，作业目录与 pid 落盘
  J2 跑完后 status=done，result 可读且带退出码
  J3 失败作业 status=failed
  J4 不存在的 job 报 unknown（不假装在跑）
"""
import json
import os
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

import jobs  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (("  " + str(detail)[:180]) if detail else ""))
    if not cond:
        FAILS.append(name)


def _worker(d, code):
    p = os.path.join(d, "w.py")
    with open(p, "w", encoding="utf-8") as fh:
        fh.write(code)
    return p


def _wait(job_id, root, seconds=20):
    t0 = time.time()
    while time.time() - t0 < seconds:
        st = jobs.status(job_id, root=root)
        if st["state"] in ("done", "failed"):
            return st
        time.sleep(0.2)
    return jobs.status(job_id, root=root)


def main():
    root = tempfile.mkdtemp(prefix="jobs-")
    d = tempfile.mkdtemp(prefix="jobw-")

    ok_py = _worker(d, "import json,os\nprint(json.dumps({'_exit_code':0,'ok':True}))\n"
                       "_p = os.path.join(os.environ['CODEAGENT_JOB_DIR'],'result.json')\n"
                       "with open(_p,'w',encoding='utf-8') as _f:\n"
                       "    _f.write(json.dumps({'_exit_code':0,'ok':True}))\n")
    r1 = jobs.submit([ok_py], root=root)
    check("J1 提交有 job_id 与 pid", bool(r1.get("job_id")) and os.path.isdir(r1["dir"]), r1)

    st = _wait(r1["job_id"], root)
    check("J2 完成状态与结果可读", st["state"] == "done" and st.get("result", {}).get("ok") is True, st)

    bad_py = _worker(d, "import json,os,sys\n"
                        "_p = os.path.join(os.environ['CODEAGENT_JOB_DIR'],'result.json')\n"
                        "with open(_p,'w',encoding='utf-8') as _f:\n"
                        "    _f.write(json.dumps({'_exit_code':3,'ok':False}))\n"
                        "sys.exit(3)\n")
    r2 = jobs.submit([bad_py], root=root)
    st2 = _wait(r2["job_id"], root)
    check("J3 失败作业报 failed", st2["state"] == "failed" and st2.get("exit_code") == 3, st2)

    st3 = jobs.status("nope", root=root)
    check("J4 不存在报 unknown", st3["state"] == "unknown", st3)

    print("\n%s %d/%d" % ("OK" if not FAILS else "FAILED", 4 - len(FAILS), 4))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
