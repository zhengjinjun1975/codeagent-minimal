#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""manifest_caps.py — 从原子源码**推导**它的能力面与资源口径（P1-6）。

为什么：`manifest.json` 要跟业界事实标准对齐（Dify 的 `manifest.yaml`、Agent Plugins 1.0.0），
差的正是两个字段——`permission`（声明）与 `resource`（配额）。但声明不能靠人拍脑袋写：
写宽了是骗人，写窄了是误导。所以这里把声明做成**可从源码复核的推导结果**：

    permission.needs   ← 代码里真有 read/write/exec/net 的证据才写（词表复用 capability_scope.FACETS，
                         不另造一套）
    resource.model_calls ← 有模型调用证据才是 >0（**推导下限**：只说"至少会调"，不虚报次数）
    resource.timeout_sec / memory_mb ← 固定的推导规则（下有说明），不是随手给的数

`scripts/verify_manifest_caps.py` 用同一套逻辑重推导，与 manifest 声明比对 → 声明陈旧就红。

口径与天花板（有意保留，别当 bug）：
- 证据扫描是**正则 + 去注释/去字符串**的近似法，不是 AST。跨行拼接、动态 import、
  `getattr(os, "system")` 这类绕法认不出来 —— 这是"够用的下限"，不是完备的权限分析。
- 只认**下限**：`needs` 可能是实际能力的子集（原子用了我们没认出的路径时），
  但绝不会多报（宁可少报面，也不给一个原子安上它没有的权限）。
"""

import os
import re

try:
    from capability_scope import FACETS          # 复用同一套词，别另造
except Exception:                                # 独立可用：拿不到就用同值的兜底
    FACETS = ("read", "write", "exec", "net")

# 证据模式（在**去掉注释与字符串**后的源码上匹配）
_P = {
    "net": (
        r"\bengine_llm\b", r"\bllm_router\b", r"\burllib\b", r"\brequests\b",
        r"\bsocket\b", r"\bhttp\.client\b", r"\bhttpx\b", r"\bOpenAI\b",
    ),
    "exec": (
        r"\bsubprocess\b", r"\bos\.system\b", r"\bos\.popen\b", r"\bos\.spawn",
        r"\bpytest\.main\b", r"\bwin32\w*\b", r"\bcreate_subprocess",
    ),
    "write": (
        r"\bshutil\.(rmtree|copy|move|copyfile|copy2)\b", r"\bos\.(remove|unlink|rename|replace)\b",
        r"\bos\.(makedirs|mkdir|rmdir)\b", r"\bPath\([^)]*\)\.(write_text|write_bytes|unlink|mkdir)\b",
        r"\bjson\.dump\b", r"\bcsv\.writer\b", r"\.to_csv\b", r"\.to_excel\b",
        r"\bopen\([^)]*[\"'][wax]",                     # open(..., "w")
    ),
    "read": (
        r"\bopen\(", r"\.read_text\b", r"\.read_bytes\b", r"\bos\.walk\b",
        r"\bglob\.glob\b", r"\bPath\([^)]*\)\.(rglob|glob|iterdir|exists)\b",
        r"\bjson\.load\b", r"\bcsv\.reader\b", r"\bast\.parse\b", r"\bos\.listdir\b",
    ),
}

# 资源口径的固定规则（推导，不是手填）
RULES = """
- timeout_sec：默认 120（纯内存启发式/写入型）；证据里有 exec（要起子进程/跑测试）→ 600；
  证据面只有 read 的纯扫描 → 300。
  这三个档位对齐 config_center 的 sandbox.timeout_default 口径（默认值见那里，改一处就一致）。
- memory_mb：默认 512；用 ast/依赖图这类全量载入分析的（证据见 _HEAVY）→ 1024。
- model_calls：0 = 纯本地确定性；1 = 至少会调一次模型（**下限**，真实次数由运行时预算管，
  不是这里声明的数）。
"""

_HEAVY = (r"\bast\b", r"\bbuild_graph\b", r"\bdep_graph\b", r"\bnx\b", r"\bnetworkx\b")
_TIMEOUT_DEFAULT, _TIMEOUT_EXEC, _TIMEOUT_ANALYZE = 120, 600, 300
_MEM_DEFAULT, _MEM_HEAVY = 512, 1024


def strip_comments_and_strings(src: str) -> str:
    """去掉注释与字符串字面量——避免"docstring 里提了 subprocess"被当成证据。

    ponytail: 正则近似（不处理嵌套引号/raw 字符串的所有边角），够用即可；
    真要完备请上 tokenize/AST，代价是引入对源码结构的假设。
    """
    src = re.sub(r"'''[\s\S]*?'''|\"\"\"[\s\S]*?\"\"\"", " ", src)   # 三引号
    src = re.sub(r"#[^\n]*", " ", src)                              # 行注释
    src = re.sub(r"(?<![\\\w])'(?:[^'\\\n]|\\.)*'", "''", src)       # 单引号串
    src = re.sub(r'(?<![\\\w])"(?:[^"\\\n]|\\.)*"', '""', src)       # 双引号串
    return src


def _find_repo_root(atom_dir: str, hops: int = 6) -> str:
    """从原子目录往上找仓库根（认 `agents/` 目录或 `agent_runtime.py` 这两个标记）。

    原子目录是 `agents/<域>/<原子>`，所以不能只往上退一层——退一层得到的是域目录，
    根模块（dep_scan.py 之类）在那里是找不到的，闭包会空转（实测就是这个问题）。
    """
    d = os.path.abspath(atom_dir)
    for _ in range(hops):
        d = os.path.dirname(d)
        if os.path.isdir(os.path.join(d, "agents")) or os.path.isfile(os.path.join(d, "agent_runtime.py")):
            return d
    return os.path.dirname(os.path.abspath(atom_dir))


_SHELL_MODULES = {"atomic_base.py"}


def _resolve_import(path: str, name: str, repo_root: str):
    """把 import 名解析成仓库内的模块文件；找不到返回 None。"""
    tgt = os.path.join(repo_root, name + ".py")
    if not os.path.isfile(tgt):
        tgt = os.path.join(repo_root, name, "__init__.py")
    return tgt if os.path.isfile(tgt) else None


def _imports_of(path: str):
    """读一个文件里 strip 后的 import 名；读不到 fail-open 返回空。"""
    try:
        with open(path, encoding="utf-8", errors="ignore") as f:
            return sorted(_import_names(strip_comments_and_strings(f.read())))
    except Exception:  # fail-open: _atom_sources 里出错就跳过该条继续扫
        return ()


def _atom_sources(atom_dir: str, repo_root: str = None, max_depth: int = 3, limit: int = 400):
    """原子目录下的 .py **+ 它 import 到的仓库根模块**（闭包，最多 3 跳）。

    为什么必须跟闭包：原子是薄壳（`import dep_scan` / `import code_agent_engine`），真逻辑住仓库根；
    只扫原子目录会得出"什么都没干"的假结论（实测 dep-scan/code-plan 就是这样漏成 []）。

    例外：`atomic_base.py` 是共享“壳”（每个原子都 import 它）。它替所有原子做的
    事（如跨进程文件锁 open(".lock", "a+b")）**不算某个原子的能力面**，否则 39 个
    原子会集体被迫声明 write，声明彻底失去分辨力。铁律见 atomic_base.py 文档头。
    """
    repo_root = repo_root or _find_repo_root(atom_dir)
    out, seen, work = [], set(), [(p, 0) for p in _py_files(atom_dir)]
    while work and len(out) < limit:
        path, depth = work.pop(0)
        rp = os.path.realpath(path)
        if rp in seen or os.path.basename(path) in _SHELL_MODULES:
            continue
        seen.add(rp)
        out.append(path)
        work.extend(_next_hops(path, depth, repo_root, max_depth))
    return sorted(out)


def _next_hops(path: str, depth: int, repo_root: str, max_depth: int):
    """当前文件的下一跳闭包；到深度上限就返回空。"""
    if depth >= max_depth:
        return ()
    hops = (_resolve_import(path, name, repo_root) for name in _imports_of(path))
    return [(tgt, depth + 1) for tgt in hops if tgt]


def _py_files(root_dir: str):
    out = []
    for dp, dn, fn in os.walk(root_dir):
        dn[:] = [d for d in dn if d not in ("__pycache__", "_impl_output", ".git", "tests")]
        for f in fn:
            if f.endswith(".py"):
                out.append(os.path.join(dp, f))
    return sorted(out)


def _import_names(src: str):
    """源码里的顶层 import 名（`from x import y` 取 x）。stdlib/第三方名解析不到文件就会被忽略。"""
    return set(m.group(1) for m in
               re.finditer(r"^[ \t]*(?:import|from)[ \t]+([A-Za-z_]\w*)", src, re.M))


def derive(atom_dir: str, repo_root: str = None) -> dict:
    """扫源码闭包 → {"permission": {...}, "resource": {...}, "evidence": {...}}。"""
    blob, files = "", []
    for p in _atom_sources(atom_dir, repo_root):
        try:
            with open(p, encoding="utf-8", errors="ignore") as f:
                blob += "\n" + strip_comments_and_strings(f.read())
            files.append(os.path.basename(p))
        except Exception:  # fail-open: derive 里出错就跳过该条继续扫
            continue
    return _from_blob(blob, files)


def derive_texts(texts) -> dict:
    """只有源码文本（还没落盘的脚手架场景）也能算声明——同一套证据逻辑，不另写一份。"""
    blob = "\n".join(strip_comments_and_strings(t) for t in texts)
    return _from_blob(blob, [])


def _from_blob(blob: str, files) -> dict:
    hits = {facet: [] for facet in FACETS}
    for facet, pats in _P.items():
        for pat in pats:
            m = re.search(pat, blob)
            if m:
                hits[facet].append(m.group(0))
    needs = [f for f in FACETS if hits.get(f)]      # 按 FACETS 定序，可复现
    model_calls = 1 if hits["net"] else 0
    if "exec" in needs:
        timeout = _TIMEOUT_EXEC          # 要起子进程/跑测试
    elif needs == ["read"]:
        timeout = _TIMEOUT_ANALYZE       # 纯扫描
    else:
        timeout = _TIMEOUT_DEFAULT       # 纯内存启发式（无 IO 证据）或写入型
    mem = _MEM_HEAVY if any(re.search(p, blob) for p in _HEAVY) else _MEM_DEFAULT
    return {
        "permission": {"needs": needs, "network": "net" in needs},
        "resource": {"model_calls": model_calls, "timeout_sec": timeout, "memory_mb": mem},
        "evidence": {k: sorted(set(v)) for k, v in hits.items() if v},
        "files": files,
    }


def diff(manifest: dict, derived: dict) -> list:
    """声明 vs 推导的差异清单（空 = 声明没陈旧）。只比对**可复核**的三项。"""
    bad = []
    mp = (manifest.get("permission") or {})
    mr = (manifest.get("resource") or {})
    if not mp or not mr:
        return ["manifest 缺 permission/resource 字段"]
    if list(mp.get("needs") or []) != derived["permission"]["needs"]:
        bad.append("permission.needs 声明 %s ≠ 推导 %s"
                   % (mp.get("needs"), derived["permission"]["needs"]))
    if bool(mp.get("network")) != derived["permission"]["network"]:
        bad.append("permission.network 声明 %s ≠ 推导 %s"
                   % (mp.get("network"), derived["permission"]["network"]))
    for k in ("model_calls", "timeout_sec", "memory_mb"):
        if mr.get(k) != derived["resource"][k]:
            bad.append("resource.%s 声明 %s ≠ 推导 %s" % (k, mr.get(k), derived["resource"][k]))
    return bad


def write_manifest(manifest_path: str, derived: dict) -> bool:
    """把 permission/resource 写回 manifest（保留其它键原样，只增不改）。返回是否变更。"""
    import json
    with open(manifest_path, "rb") as f:
        raw = f.read()
    text = raw.decode("utf-8")
    m = json.loads(text)
    changed = (m.get("permission") != derived["permission"]) or (m.get("resource") != derived["resource"])
    if not changed:
        return False
    nl = "\r\n" if "\r\n" in text else "\n"
    if m.get("permission") is not None or m.get("resource") is not None:
        # 字段已在文件里（改值）：走整体重排，代价是这文件格式会被归一（少见）
        m["permission"], m["resource"] = derived["permission"], derived["resource"]
        out = json.dumps(m, ensure_ascii=False, indent=2) + "\n"
        with open(manifest_path, "w", encoding="utf-8", newline="") as f:
            f.write(out.replace("\n", nl))
        return True
    # 字段还没写过：**纯文本插入**，保住这份 manifest 已有的手写格式与行尾（否则整个文件都变成 diff）
    block = json.dumps({"permission": derived["permission"], "resource": derived["resource"]},
                       ensure_ascii=False, indent=2)
    inner = "\n".join(block.split("\n")[1:-1])          # json.dumps 已带 2 空格缩进，与文件顶层一致
    i = text.rstrip().rfind("}")
    if i < 0:
        return False
    head = text[:i].rstrip()
    if head.endswith(","):
        head = head[:-1]
    out = head + "," + nl + inner + nl + "}" + nl
    with open(manifest_path, "w", encoding="utf-8", newline="") as f:
        f.write(out)
    return True


if __name__ == "__main__":
    import json
    import sys
    args = [a for a in sys.argv[1:] if not a.startswith("-")]
    root = args[0] if args else "agents"
    write = "--write" in sys.argv
    n = chg = 0
    for dp, dn, fn in os.walk(root):
        if "manifest.json" not in fn:
            continue
        d = derive(dp)
        n += 1
        if write:
            if write_manifest(os.path.join(dp, "manifest.json"), d):
                chg += 1
                print("%-28s 已写入 %s" % (os.path.basename(dp), d["permission"]["needs"]))
        else:
            print("%-28s %s" % (os.path.basename(dp), json.dumps(d["permission"], ensure_ascii=False)))
    print("共 %d 个原子%s" % (n, ("，写入 %d 个" % chg) if write else ""))
