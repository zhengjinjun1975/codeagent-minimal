#!/usr/bin/env python3
"""tools.py — code-runloop 工具集执行本体(纯 stdlib)。设计 §4。

run / read_file / grep / edit / write / verify_cmd。
每个工具返回 dict; run_loop 把 dict 统一格式化为 <tool_result> 文本回喂模型。
- run: subprocess 分列捕获 + 截断保尾 + 超时哨兵 124。
- edit: search-replace 字面量, 唯一匹配, 内存 dry-run 才落盘。
- write/edit: FS 白名单(root) 约束, 越界拒绝回理由。
- 全程不解析模型, 由 run_loop 把真实输出原样当 user 消息回喂。
"""
import hashlib
import os
import re
import shutil
import sys as _sys

try:
    from fslock import file_lock
except ImportError:  # 调用方只把 code-runloop 放进 sys.path 时，回退到仓库根找 fslock
    _sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..")))
    from fslock import file_lock
import difflib
import subprocess

DEFAULT_TIMEOUT = 60
OUT_MAX_LINES = 250      # 截断保尾: 最多保留的行数(前缀 [truncated N lines])
OUT_MAX_CHARS = 20000    # 字节帽
# python -c 内联载荷启发式关键词(规格 P0-5): 命中即拒, 堵最廉价的白名单绕过后门
_INLINE_DANGER_KEYWORDS = (
    'open(', 'os.remove', 'os.unlink', 'os.rename', 'os.replace', 'os.rmdir',
    'shutil.rmtree', 'shutil.move', 'shutil.copy', 'subprocess', 'os.system',
    'socket', 'urllib', 'requests', 'exec(', 'eval(',
)


def resolve_roots(*paths):
    """FS 白名单: 收集允许写入/读取的绝对根(realpath)。返回列表。"""
    roots = []
    seen = set()
    for p in paths:
        if not p:
            continue
        try:
            rp = os.path.realpath(os.path.abspath(p))
        except Exception:  # noqa  # fail-open: resolve_roots 里出错就跳过该条继续扫
            continue
        if rp not in seen:
            seen.add(rp)
            roots.append(rp)
    return roots


def _norm(p):
    """两侧统一归一：normcase(realpath(abspath(...)))。

    为什么必须归一：Windows 下 realpath 出来是反斜杠，而调用方（尤其 MCP 侧）常把根写成正斜杠，
    原实现拿原始根字符串直接比 → root='D:/x' 与 'D:\\x\\f.py' 永不相等，明明在根内也被判越界。
    归一不放宽判据：不在任何根下照样拒。
    """
    return os.path.normcase(os.path.realpath(os.path.abspath(str(p))))


def ensure_inside(path, roots):
    """返回规范化绝对路径; 若不在任一 root 下 → 抛 ValueError(越界拒绝)。"""
    if not roots:
        raise ValueError("未配置 FS 白名单根(root)")
    ap = _norm(path)
    for r in roots:
        if not r:
            continue
        rp = _norm(r)
        if ap == rp or ap.startswith(rp + os.sep):
            return ap
    raise ValueError(f"路径越界被拒(不在白名单 root 内): {path}\n  roots={roots}")


def truncate_tail(text, max_lines=OUT_MAX_LINES, max_chars=OUT_MAX_CHARS):
    """截断保尾: 保行数 + 字节帽, 前缀 [truncated ...]。"""
    if text is None:
        return ""
    lines = text.splitlines()
    dropped = 0
    if len(lines) > max_lines:
        dropped = len(lines) - max_lines
        lines = lines[-max_lines:]
    body = "\n".join(lines)
    if len(body) > max_chars:
        body = body[-max_chars:]
        dropped = max(dropped, 1)
    if dropped:
        body = f"[truncated {dropped} lines ...]\n" + body
    return body


_EXECUTOR = None


def set_executor(ex):
    """挂一个执行器（Executor 接口）。None = 用本机 subprocess。

    为什么要这层：P5 的隔离实现（WSL2/AppContainer）不改变工具调用签名，
    上层照旧 run(cmd)，换的是"在哪执行"。
    """
    global _EXECUTOR
    _EXECUTOR = ex


def get_executor():
    return _EXECUTOR


def run(cmd, cwd=None, timeout=DEFAULT_TIMEOUT, max_lines=OUT_MAX_LINES,
        max_chars=OUT_MAX_CHARS, env=None):
    """run(cmd, cwd, timeout): 真执行; 分列捕获; 截断保尾; exit_code/超时哨兵124。"""
    if not cmd or not str(cmd).strip():
        return {"status": "error", "reason": "cmd 为空", "exit_code": 1}
    import sys
    _root = os.path.dirname(os.path.dirname(os.path.dirname(
        os.path.dirname(os.path.abspath(__file__)))))
    if _root not in sys.path:
        sys.path.insert(0, _root)
    import approval_policy
    norm = re.sub(r'\s+', ' ', str(cmd)).strip().lower()
    norm = norm.replace('-r -f', '-rf').replace('-f -r', '-rf')
    if re.search(r'python(3)?(\.exe)?["\']?\s+-c', norm) and any(
            k in norm for k in _INLINE_DANGER_KEYWORDS):
        return {'status': 'denied', 'denied': True,
                'reason': 'python 内联代码可绕过路径白名单：请改用 write/edit 工具或写成脚本文件再运行',
                'exit_code': -1, 'stdout': '', 'stderr': '', 'output': '',
                'timeout': False, 'truncated': False}
    dec = approval_policy.check_command(norm, resource_type='command')
    if dec.get('decision') in ('deny', 'ask'):
        return {'status': 'denied', 'denied': True,
                'reason': dec.get('reason') or dec.get('decision'),
                'exit_code': -1, 'stdout': '', 'stderr': '', 'output': '',
                'timeout': False, 'truncated': False}
    _env_whitelist = {'PATH', 'HOME', 'USERPROFILE', 'SYSTEMROOT', 'TEMP', 'TMP',
                      'LANG', 'LC_ALL', 'PYTHONPATH', 'PYTHONIOENCODING',
                      'COMSPEC', 'PATHEXT'}
    _env_secret_marks = ('TOKEN', 'SECRET', 'KEY', 'PASSWORD', 'CREDENTIAL')
    full_env = {}
    for k, v in os.environ.items():
        if k not in _env_whitelist:
            continue
        if k.startswith('PROBE_'):
            continue
        ku = k.upper()
        if any(m in ku for m in _env_secret_marks):
            continue
        full_env[k] = v
    if env:
        full_env.update(env)
    timeout = int(timeout or DEFAULT_TIMEOUT)
    if _EXECUTOR is not None:
        try:
            r = _EXECUTOR.run(str(cmd), cwd=cwd, timeout=timeout, env=full_env)
            out = truncate_tail(r.get("stdout") or "", max_lines, max_chars)
            err = truncate_tail(r.get("stderr") or "", max_lines, max_chars)
            return {"status": "ok" if r.get("exit_code") == 0 else "error",
                    "exit_code": r.get("exit_code"), "stdout": out, "stderr": err,
                    "output": (out + ("\n" + err if err else "")).strip(),
                    "timeout": r.get("exit_code") == 124, "truncated": False,
                    "sandbox": r.get("sandbox")}
        except Exception as exc:  # fail-closed：执行器坏了就报错，不偷偷退回本机
            return {"status": "error", "reason": "执行器失败：%s" % exc, "exit_code": -1,
                    "stdout": "", "stderr": "", "output": "", "timeout": False, "truncated": False}
    p = None  # 超时路径不会给 p 赋值；先置空，避免后文 getattr(p,...) 抛 UnboundLocalError
    try:
        p = subprocess.run(str(cmd), shell=True, cwd=cwd, env=full_env,
                           capture_output=True, text=True,
                           timeout=timeout, errors="replace")
        code = p.returncode
        timed_out = False
    except subprocess.TimeoutExpired:
        code = 124          # 超时哨兵(与设计一致)
        timed_out = True
    except Exception as e:  # noqa
        return {"status": "error", "reason": f"{type(e).__name__}: {e}",
                "exit_code": -1, "output": "", "timeout": False, "truncated": False}
    stdout = truncate_tail(getattr(p, "stdout", ""), max_lines, max_chars)
    stderr = truncate_tail(getattr(p, "stderr", ""), max_lines, max_chars)
    combined = (stdout + ("\n" + stderr if stderr else "")).strip()
    return {"status": "ok", "exit_code": code, "stdout": stdout,
            "stderr": stderr, "output": combined,
            "timeout": timed_out,
            "truncated": len(stdout) != len(getattr(p, "stdout", ""))}


def read_file(path, a=None, b=None, roots=None):
    """read_file(path, a, b): 行范围读(1-indexed); 报错行自动附带上下文。"""
    try:
        ap = ensure_inside(path, roots) if roots else os.path.abspath(path)
    except ValueError as e:
        return {"status": "error", "reason": str(e)}
    if not os.path.isfile(ap):
        return {"status": "error", "reason": f"文件不存在: {path}"}
    try:
        with open(ap, encoding="utf-8", errors="replace") as f:
            lines = f.readlines()
    except OSError as e:
        return {"status": "error", "reason": f"读取失败: {type(e).__name__}: {e}"}
    total = len(lines)
    a = int(a) if a is not None else 1
    b = int(b) if b is not None else total
    a, b = max(1, a), min(total, b)
    if a > b:
        return {"status": "error", "reason": f"越界: a={a} > 文件总行数 {total}",
                "total_lines": total}
    chunk = []
    for i in range(a, b + 1):
        chunk.append(f"{i:>6}| {lines[i - 1].rstrip()}")
    head = f"# read_file {ap}  lines {a}-{b} / {total}"
    return {"status": "ok", "path": ap, "total_lines": total,
            "content": head + "\n" + "\n".join(chunk)}


def grep(pattern, path, roots=None):
    """grep(pattern, path): 正则定位符号/调用点, 返回带行号匹配(上限截断)。"""
    try:
        ap = ensure_inside(path, roots) if roots else os.path.abspath(path)
    except ValueError as e:
        return {"status": "error", "reason": str(e)}
    if os.path.isdir(ap):
        return {"status": "error", "reason": f"grep 需指向文件: {path} 是目录"}
    if not os.path.isfile(ap):
        return {"status": "error", "reason": f"文件不存在: {path}"}
    try:
        rx = re.compile(pattern)
    except re.error as e:
        return {"status": "error", "reason": f"非法正则: {type(e).__name__}: {e}"}
    matches = []
    try:
        with open(ap, encoding="utf-8", errors="replace") as f:
            for ln, line in enumerate(f, 1):
                if rx.search(line):
                    matches.append(f"{ln:>6}| {line.rstrip()}")
                    if len(matches) >= 200:
                        matches.append("... (截断, 已超 200 匹配)")
                        break
    except OSError as e:
        return {"status": "error", "reason": f"读取失败: {type(e).__name__}: {e}"}
    return {"status": "ok", "path": ap, "matches": matches, "count": len(matches)}


def _miss_hint(content, old_m):
    """old 匹配失败时给出可操作定位：第几行开始偏、文件原句、最接近的候选行。

    实测动机（2026-10-16 编辑型任务 0/2）：只回「找不到该 old」时，模型只能整篇重读，
    轮数全烧在「读全文→再试」上。给出偏离行号与原文后，模型可以直接改 old 串。
    """
    old_lines = [ln for ln in old_m.split("\n") if ln.strip()]
    if not old_lines:
        return ""
    anchor = old_lines[0].strip()
    file_lines = content.split("\n")
    exact = [i for i, ln in enumerate(file_lines) if ln.strip() == anchor]
    if exact:
        base = exact[0]
        for k, ln in enumerate(old_lines):
            j = base + k
            if j >= len(file_lines):
                return ("定位：old 首行在第 %d 行命中，但 old 比文件剩余部分长"
                        "（文件只到第 %d 行）。" % (base + 1, len(file_lines)))
            if file_lines[j].strip() != ln.strip():
                return ("定位：old 第 %d 行开始偏 —— 你给的 %r，文件第 %d 行实际是 %r。"
                        "请照文件原样改写 old。" % (k + 1, ln[:80], j + 1, file_lines[j][:80]))
        return "定位：old 首行在第 %d 行，逐行一致但整体未命中（多半是行尾/空白差异）。" % (base + 1)
    flat = [ln.strip() for ln in file_lines]
    cand = difflib.get_close_matches(anchor, flat, n=3, cutoff=0.5)
    if not cand:
        return "定位：old 首行与文件任何一行都不相似，可能改错了文件（先 read_file 确认目标）。"
    rows = []
    for c in cand:
        rows.append("第 %d 行 %r" % (flat.index(c) + 1, c[:70]))
    return "定位：old 首行在文件里找不到。最接近的几行：" + "；".join(rows) + "。请引用其中一行作起点。"


def _line_of(content, idx):
    return content.count("\n", 0, idx) + 1


def _apply_edit(path, old, new, dry_run):
    """search-replace 字面量唯一匹配; dry_run=True 内存模拟不落盘。

    行尾必须原样保留（newline="" 关掉换行翻译）：Windows 上默认文本模式读会把 CRLF 翻成 LF、
    写时又把 LF 翻成 os.linesep(CRLF) —— 于是一次小改就把整个文件的行尾换掉，git diff 变成
    "整文件重写"，没法审阅（实测：CodeAgent 改一次 security_scan.py，diff 454 增/391 删全是行尾噪音）。
    """
    with open(path, encoding="utf-8", errors="replace", newline="") as f:
        raw = f.read()
    # 统一到 \n 上做匹配（模型给的 old/new 常带 \r\n，而文件可能是 LF —— 直接字面量比会"找不到"），
    # 匹配完再按文件**原本的**行尾写回，保证行尾不变。
    nl = "\r\n" if "\r\n" in raw else "\n"
    content = raw.replace("\r\n", "\n")
    old_m = (old or "").replace("\r\n", "\n")
    new_m = (new or "").replace("\r\n", "\n")
    idxs = [m.start() for m in re.finditer(re.escape(old_m), content)]
    n = len(idxs)
    if n == 0:
        hint = _miss_hint(content, old_m)
        reason = f"0 blocks failed to match(找不到该 old 字面量): {old[:120]!r}"
        if hint:
            reason = reason + "\n" + hint
        return {"status": "error", "reason": reason}
    if n > 1:
        hit_lines = [_line_of(content, i) for i in idxs[:5]]
        return {"status": "error",
                "reason": (f"{n} blocks matched, 需唯一锚点; 请加更多上下文(引用上一行/缩进): {old[:120]!r}"
                           f"\n定位：命中行 {hit_lines}，从中挑一处补足上下文。")}
    new_content = content[:idxs[0]] + new_m + content[idxs[0] + len(old_m):]
    if nl == "\r\n":
        new_content = new_content.replace("\n", "\r\n")
    if not dry_run:
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write(new_content)
    before = content[idxs[0] - 0: idxs[0]]
    return {"status": "ok", "path": path, "replaced": 1, "dry_run": dry_run,
            "preview": (old[:60] + " → " + new[:60]).replace("\n", "\\n")}


def _as_bool(v, default=True):
    """布尔参数容错：模型常有把 dry_run 传成字符串 "false"/"False" 的（bool("false") 是 True → 该落盘的
    只做了 dry-run，改动静默没落盘，实测一次派活里连吞 3 处编辑）。
    ponytail: 只认这几个字面量，其它字符串一律用 default。"""
    if isinstance(v, str):
        s = v.strip().lower()
        if s in ("false", "0", "no", "n", "off", ""):
            return False
        if s in ("true", "1", "yes", "y", "on"):
            return True
        return default
    if v is None:
        return default
    return bool(v)


def _unescape_newlines(s):
    """把"整条里一个真换行都没有、却写了字面 \\n"的参数还原成真换行。

    实测（2026-09-21 派 G3 三次）：模型把 old 传成 '# 注释\\ndef f():\\n    x' 这种**字面反斜杠 n**
    → 字面量匹配必然失败，报"找不到该 old"，白烧轮次。只在"没有真换行"时才还原，
    避免动到本来含真换行的正常参数。
    ponytail: 只处理 \\n；\\t/\\" 这类没见模型写错过，先不猜。
    """
    if "\n" not in s and "\\n" in s:
        return s.replace("\\n", "\n")
    return s


def edit(path, old, new, roots=None, dry_run=False):
    """edit(path, old, new): 字面量唯一匹配替换，**默认直接落盘**；失败精确回显只重发失败块。

    为什么默认落盘（2026-09-21 改）：原来默认"先 dry-run 校验、再重发 dry_run=false 落盘"的两步设计，
    实测模型三次栽在这上面（把 dry_run 传成字符串 "false"、干脆不传 → 只干跑不落盘、看着改了其实没写，
    白烧到上限）。落盘安全性已由 roots 白名单 + 循环自己的 DoD 复跑兜住，不需要再多一道默认干跑。
    要预览（明确的干跑）才显式传 dry_run=true。
    """
    if not old:
        return {"status": "error", "reason": "edit 的 old(被替换字面量)不能为空"}
    try:
        ap = ensure_inside(path, roots) if roots else os.path.abspath(path)
    except ValueError as e:
        return {"status": "error", "reason": str(e)}
    if not os.path.isfile(ap):
        return {"status": "error", "reason": f"文件不存在: {path} (edit 需先 write 创建)"}
    dry_run = _as_bool(dry_run, default=False)
    old, new = _unescape_newlines(old), _unescape_newlines(new)
    r = _apply_edit(ap, old, new, dry_run=dry_run)
    if r["status"] == "ok" and not dry_run:
        r["msg"] = "已落盘替换 1 处"
    elif r["status"] == "ok" and dry_run:
        r["msg"] = "dry-run 唯一匹配通过(未落盘)"
    return r


def apply_edits(path, edits, roots=None):
    """定点替换：一串 old→new 一次性应用到同一个文件，**全成或全不成**（零模型调用）。

    为什么要有它（2026-09-21 用户拍板）：改一两行的活走 run_loop 要 5~6 轮云端调用，实测模型还把
    轮次全烧在读文件上（连派 4 次零改动）；而这种活调用方**本来就确切知道改什么**，不需要模型。
    这里只做三件事：预检（每条都能唯一匹配）→ 落盘 → 交调用方自己跑 DoD。复用 `_apply_edit`，
    所以行尾保留、字面 \\n 还原、唯一锚点三条纪律全继承。
    """
    if not path:
        return {"ok": False, "error": "缺少 path", "applied": []}
    p = os.path.abspath(str(path))
    if roots:
        # 注意 ensure_inside 的契约：**成功返回规范化路径、越界抛 ValueError**
        # （第一版把它当成"返回错误串"，结果每次都当越界拒掉 —— 是 verify_code_patch.py 抓出来的）
        try:
            p = ensure_inside(p, roots)
        except ValueError as e:
            return {"ok": False, "error": "路径越界被拒: %s" % e, "applied": []}
    if not os.path.exists(p):
        return {"ok": False, "error": "目标文件不存在: %s" % p, "applied": []}
    if not edits:
        return {"ok": False, "error": "缺少 edits（[{old,new},...] 或 [[old,new],...]）", "applied": []}

    items = []
    for i, e in enumerate(edits):
        if isinstance(e, (list, tuple)) and len(e) == 2:
            old, new = e
        elif isinstance(e, dict):
            old, new = e.get("old"), e.get("new")
        else:
            return {"ok": False, "error": "第 %d 条 edit 形状不对（要 {old,new} 或 [old,new]）" % i,
                    "applied": []}
        old, new = _unescape_newlines(old), _unescape_newlines(new or "")
        if not old:
            return {"ok": False, "error": "第 %d 条缺 old（必须给要替换掉的原文）" % i, "applied": []}
        items.append({"index": i, "old": old, "new": new})

    # 预检：每条都必须唯一匹配 —— 任一不匹配就一条也不落盘（不留改一半的文件）
    for it in items:
        r = _apply_edit(p, it["old"], it["new"], dry_run=True)
        if r.get("status") != "ok":
            return {"ok": False, "applied": [],
                    "error": "第 %d 条预检失败（未落盘）: %s" % (it["index"], r.get("reason"))}

    applied = []
    for it in items:
        r = _apply_edit(p, it["old"], it["new"], dry_run=False)
        applied.append({"index": it["index"], "ok": r.get("status") == "ok",
                        "reason": r.get("reason", ""), "preview": r.get("preview", "")})
    return {"ok": all(a["ok"] for a in applied), "path": p, "applied": applied,
            "count": len(applied)}


def _repo_root():
    """仓库根: 本文件位于 <root>/agents/code/code-runloop/tools.py → 上溯 4 层。"""
    return os.path.dirname(os.path.dirname(os.path.dirname(
        os.path.dirname(os.path.abspath(__file__)))))


def _snapshot_dir(run_id):
    return os.path.join(_repo_root(), ".codeagent", "snapshots", str(run_id))


def _snapshot_path(run_id, ap):
    """把绝对路径映射到快照目录下的相对仓库根路径。"""
    rel = os.path.relpath(ap, _repo_root())
    return os.path.join(_snapshot_dir(run_id), rel)


def write(path, content, roots=None, overwrite=True, run_id=None, expect_sha=None):
    overwrite = _as_bool(overwrite, default=True)
    """write(path, content): 整写(Add/Overwrite)。FS 白名单越界拒绝回理由。

    run_id 非空且目标已存在 → 落盘前把原文件快照到 .codeagent/snapshots/<run_id>/<rel>。
    写盘走原子写: 临时文件 + fsync + os.replace; 失败删临时文件、原文件不动。
    """
    try:
        ap = ensure_inside(path, roots) if roots else os.path.abspath(path)
    except ValueError as e:
        return {"status": "error", "reason": str(e)}
    d = os.path.dirname(ap)
    if os.path.isdir(ap):
        return {"status": "error", "reason": f"目标是目录，不能写入: {ap}"}
    exists = os.path.exists(ap)
    if exists and not overwrite:
        return {"status": "error", "reason": f"目标已存在且 overwrite=False: {ap}"}
    if expect_sha:
        cur = hashlib.sha256(open(ap, "rb").read()).hexdigest() if exists else ""
        if cur != str(expect_sha):
            return {"status": "error",
                    "reason": "文件已被他人修改（sha 不符），请重新读取后再写: %s" % ap,
                    "current_sha": cur}
    snapshot = None
    if exists and run_id:
        try:
            snapshot = _snapshot_path(run_id, ap)
            os.makedirs(os.path.dirname(snapshot), exist_ok=True)
            shutil.copy2(ap, snapshot)
        except OSError as e:
            return {"status": "error",
                    "reason": f"快照失败: {type(e).__name__}: {e}"}
    tmp = ap + ".tmp-" + str(os.getpid())
    try:
        os.makedirs(d, exist_ok=True)
    except OSError as e:
        return {"status": "error", "reason": f"建目录失败: {type(e).__name__}: {e}"}
    try:
        with file_lock(os.path.join(os.path.dirname(ap), ".codeagent-locks",
                                    hashlib.sha1(ap.encode("utf-8", "replace")).hexdigest() + ".lock")):
            with open(tmp, "w", encoding="utf-8", newline="\n") as f:
                f.write(content if content else "")
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, ap)
    except OSError as e:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except OSError:
            pass  # fail-open: 临时文件清理失败不掩盖原始写入错误
        return {"status": "error", "reason": f"写入失败: {type(e).__name__}: {e}"}
    return {"status": "ok", "path": ap, "size": len(content or ""),
            "snapshot": snapshot, "msg": "已写入"}


def restore(run_id, paths=None):
    """把 run_id 快照目录下的文件覆盖回仓库内原路径。

    paths 给定时只还原这些(相对仓库根或绝对)路径; 否则还原快照目录下全部文件。
    返回 {'restored': [...], 'missing': [...]}; 快照目录不存在 → 两个空列表, 不抛异常。
    """
    root = _repo_root()
    sdir = _snapshot_dir(run_id)
    restored, missing = [], []
    if not run_id or not os.path.isdir(sdir):
        return {"restored": restored, "missing": missing}
    wanted = None
    if paths:
        wanted = set()
        for p in paths:
            ap = p if os.path.isabs(str(p)) else os.path.join(root, str(p))
            wanted.add(os.path.normcase(os.path.normpath(ap)))
    for dirpath, _dirs, files in os.walk(sdir):
        for name in files:
            src = os.path.join(dirpath, name)
            rel = os.path.relpath(src, sdir)
            dst = os.path.join(root, rel)
            if wanted is not None and os.path.normcase(os.path.normpath(dst)) not in wanted:
                continue
            try:
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                shutil.copy2(src, dst)
                restored.append(rel.replace(os.sep, "/"))
            except OSError:
                missing.append(rel.replace(os.sep, "/"))
    if wanted is not None:
        got = set(os.path.normcase(os.path.normpath(os.path.join(root, r))) for r in restored)
        for w in wanted:
            if w not in got:
                missing.append(os.path.relpath(w, root).replace(os.sep, "/"))
    return {"restored": restored, "missing": missing}


def verify_cmd(cmd, cwd=None, timeout=120):
    """verify_cmd: 收尾 DoD 硬校验; ok == exit 0。失败真实输出由 run_loop 回喂重来。

    Windows 下 cmd.exe 无 pipefail, verify 命令若含尾管道(如 'pytest ... | tail')会吞掉
    主命令真实 exit → 假绿。故剥离最后一个 '| xxx' 段, 只执行校验主命令, 使 pytest 失败真实反映。
    """
    main = str(cmd).strip()
    if "|" in main:
        main = main.split("|")[0].strip()  # 剥离尾管道, 保留主校验命令
    r = run(main, cwd=cwd, timeout=timeout)
    ok = r["status"] == "ok" and r.get("exit_code") == 0 and not r.get("timeout")
    return {"status": "ok" if ok else "error", "ok": ok, "exit_code": r.get("exit_code"),
            "output": r.get("output", ""), "timeout": r.get("timeout", False)}


_SKIP_DIRS = {'.git', '__pycache__', 'node_modules', '_archive', 'releases'}


def grep_tree(pattern, directory, glob='*.py', limit=200):
    """grep_tree(pattern, directory, glob, limit): 目录级搜索, 跳过 .git 等目录, 带上限。"""
    import fnmatch
    if not os.path.isdir(directory):
        return {'status': 'error', 'reason': '目录不存在'}
    try:
        rx = re.compile(pattern)
    except re.error:
        rx = None
    matches = []
    truncated = False
    scanned = 0
    for dirpath, dirnames, filenames in os.walk(directory):
        dirnames[:] = [d for d in dirnames if d not in _SKIP_DIRS]
        for name in filenames:
            if not fnmatch.fnmatch(name, glob):
                continue
            scanned += 1
            full = os.path.join(dirpath, name)
            rel = os.path.relpath(full, directory).replace(os.sep, '/')
            try:
                with open(full, encoding='utf-8', errors='replace') as fh:
                    for ln, line in enumerate(fh, 1):
                        hit = rx.search(line) if rx is not None else (pattern in line)
                        if not hit:
                            continue
                        if len(matches) >= limit:
                            truncated = True
                            break
                        matches.append({'path': rel, 'line': ln, 'text': line.lstrip()[:200]})
            except OSError:  # fail-open: 单个文件读不了就跳过，不中断整仓搜索
                continue
            if truncated:
                break
        if truncated:
            break
    return {'matches': matches, 'truncated': truncated, 'scanned': scanned}


def find_files(pattern, directory, limit=500):
    """find_files(pattern, directory, limit): 按文件名 glob 遍历目录, 跳过 .git 等目录。"""
    import fnmatch
    if not os.path.isdir(directory):
        return {'status': 'error', 'reason': '目录不存在'}
    files = []
    truncated = False
    for dirpath, dirnames, filenames in os.walk(directory):
        dirnames[:] = [d for d in dirnames if d not in _SKIP_DIRS]
        for name in filenames:
            if not fnmatch.fnmatch(name, pattern):
                continue
            if len(files) >= limit:
                truncated = True
                break
            full = os.path.join(dirpath, name)
            files.append(os.path.relpath(full, directory).replace(os.sep, '/'))
        if truncated:
            break
    return {'files': files, 'truncated': truncated}


def outline(path):
    """outline(path): ast 解析, 返回顶层符号与类内方法(名字/种类/行范围/doc 首行)。"""
    import ast
    if not os.path.isfile(path):
        return {'status': 'error', 'reason': '文件不存在'}
    try:
        with open(path, encoding='utf-8', errors='replace') as fh:
            src = fh.read()
    except OSError as e:
        return {'status': 'error', 'reason': f'读取失败: {type(e).__name__}: {e}'}
    try:
        tree = ast.parse(src)
    except SyntaxError as e:
        return {'status': 'error', 'reason': f'语法错误: {e}'}
    symbols = []

    def _doc(node):
        d = ast.get_docstring(node)
        return d.strip().splitlines()[0] if d and d.strip() else None

    def _add(node, kind):
        symbols.append({'name': node.name, 'kind': kind,
                        'line': node.lineno,
                        'end_line': getattr(node, 'end_lineno', node.lineno),
                        'doc': _doc(node)})

    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            _add(node, 'class')
            for sub in node.body:
                if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    _add(sub, 'function')
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            _add(node, 'function')
    return {'symbols': symbols}


def _degraded(reason):
    return {'status': 'degraded', 'degraded': True, 'reason': reason}


def explore(query, project=None, timeout=60):
    """explore(query, project, timeout): 调 codegraph 查代码知识图; 不可用则 degraded 说清原因。"""
    exe = os.environ.get('CODEGRAPH_BIN') or shutil.which('codegraph')
    if not exe or not os.path.isfile(exe):
        return _degraded('未找到 codegraph 可执行文件（npm i -g @colbymchenry/codegraph 或设 CODEGRAPH_BIN）')
    proj = project or os.getcwd()
    if not os.path.isdir(os.path.join(proj, '.codegraph')):
        return _degraded('该仓库未建索引：先运行 codegraph init')
    try:
        proc = subprocess.run([exe, 'explore', query], cwd=proj, shell=False,
                              capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return _degraded(f'codegraph 超时（>{timeout}s）: {query}')
    except OSError as e:
        return _degraded(f'codegraph 启动失败: {type(e).__name__}: {e}')
    out = (proc.stdout or b'').decode('utf-8', 'replace')
    err = (proc.stderr or b'').decode('utf-8', 'replace')
    if proc.returncode != 0:
        return _degraded(f'codegraph 退出码 {proc.returncode}: {err[:300]}')
    return {'status': 'ok', 'output': out[:20000], 'query': query}
