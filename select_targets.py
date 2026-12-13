"""审查范围决策：哪些文件进入本轮审查、哪些跳过、为什么。

纯函数、无模型、无 IO 副作用（只 stat 与读少量字节判二进制）。从母体
`code-agent-lab` 迁入开源线，保持判定口径一致；为过代码宪法门（参数≤5、
圈复杂度≤10、嵌套≤3），把母体的 `_decide` 拆成若干模块级辅助函数，行为不变。
"""
from __future__ import annotations

import fnmatch
import os

DEFAULT_EXT = {
    ".py", ".js", ".ts", ".jsx", ".tsx", ".go", ".java", ".md", ".sql",
    ".sh", ".yml", ".yaml", ".json", ".css", ".html",
}

SECRET_NAMES = ("id_rsa", "id_dsa")
SECRET_GLOBS = ("*.pem", "*.key", ".env", "*credentials*", "*secret*")

MAGICS = (b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff", b"%PDF-", b"\x1f\x8b")
SNIFF = 8000

DEFAULT_EXCLUDE = (
    "test_*.py", "*_test.py", "test_*.js", "*.test.js", "*.spec.js", "*_spec.rb",
    "*/tests/*", "*/test/*", "*/__pycache__/*", "*.generated.*", "*.min.js", "*.min.css",
    "*/dist/*", "*/build/*", "dist/*", "build/*",
)

# _decide 的参数按语义分两组，避免单函数参数超过 5：
#   _FilterCtx：调用方给的过滤条件（include/exclude/allow_ext/max_bytes/deleted）
#   _DiffCtx ：可选的增量大小约束（diff_bytes/max_diff_bytes）
# 对外 select() 仍保留母体全部关键字，用字典承载，参数数降到 4。


def _is_secret(path):
    base = os.path.basename(path).lower()
    if base in SECRET_NAMES:
        return True
    return any(fnmatch.fnmatch(base, g) for g in SECRET_GLOBS)


def _is_binary(path):
    try:
        with open(path, "rb") as fh:
            head = fh.read(SNIFF)
    except OSError:  # fail-open: 读不到就按非二进制处理，交给后续 ext 判定
        return False
    if b"\x00" in head:
        return True
    return any(head.startswith(m) for m in MAGICS)


def _match_any(path, patterns):
    base = os.path.basename(path)
    norm = path.replace(os.sep, "/")
    for pat in patterns:
        if (fnmatch.fnmatch(base, pat) or fnmatch.fnmatch(norm, pat)
                or fnmatch.fnmatch(path, pat)):
            return True
    return False


def _include_hit(path, patterns):
    return _match_any(path, patterns)


def _deleted_hit(path, deleted):
    if not deleted:
        return False
    base = os.path.basename(path)
    for d in deleted:
        if d == path or d == base or os.path.basename(d) == base:
            return True
    return False


def _default_excluded(path, include):
    if include and _include_hit(path, include):
        return False
    return _match_any(path, DEFAULT_EXCLUDE)


def _skip_before_stat(path, opts):
    """不需要 stat 就能判定的跳过原因，命中即返回，否则返回 None。"""
    if not os.path.exists(path):
        return "not_exist"
    if _deleted_hit(path, opts.get("deleted")):
        return "deleted"
    include = opts.get("include")
    exclude = opts.get("exclude")
    if include and not _include_hit(path, include):
        return "user_exclude"
    if exclude and _match_any(path, exclude):
        return "user_exclude"
    if _default_excluded(path, include):
        return "default_excluded"
    if _is_secret(path):
        return "secret_path"
    return None


def _skip_after_stat(path, opts):
    """需要文件大小/内容才能判定的跳过原因，命中即返回，否则返回 None。"""
    diff_bytes = opts.get("diff_bytes")
    max_diff_bytes = opts.get("max_diff_bytes")
    if isinstance(diff_bytes, dict) and max_diff_bytes is not None:
        if diff_bytes.get(path, 0) > max_diff_bytes:
            return "diff_too_large"
    try:
        size = os.path.getsize(path)
    except OSError:
        return "not_exist"
    if size > opts.get("max_bytes", 2_000_000):
        return "too_large"
    if _is_binary(path):
        return "binary"
    ext = os.path.splitext(path)[1].lower()
    allow = opts.get("_allow")
    if ext not in allow:
        return "ext_not_allowed"
    return None


def _decide(path, opts):
    why = _skip_before_stat(path, opts)
    if why:
        return "skipped", why
    why = _skip_after_stat(path, opts)
    if why:
        return "skipped", why
    return "included", "included"


def select(files, include=None, exclude=None, allow_ext=None, **opts):
    """筛选文件，返回 [{"path":.., "decision":.., "reason":..}]。

    母体的 max_bytes/deleted/diff_bytes/max_diff_bytes 经 **opts 传入，
    对外关键字调用方式不变；内部统一收进一个字典，避开参数数上限。
    """
    allow = set(allow_ext) if allow_ext is not None else set(DEFAULT_EXT)
    ctx = dict(opts)
    ctx.update(include=include, exclude=exclude,
               _allow={str(e).lower() for e in allow})
    rows = []
    for path in files:
        decision, reason = _decide(path, ctx)
        rows.append({"path": path, "decision": decision, "reason": reason})
    return rows


def coverage(rows):
    selected = [r["path"] for r in rows if r.get("decision") == "included"]
    skipped = [{"path": r["path"], "reason": r.get("reason")}
               for r in rows if r.get("decision") != "included"]
    return {
        "selected": selected,
        "skipped": skipped,
        "selected_n": len(selected),
        "skipped_n": len(skipped),
    }


if __name__ == "__main__":
    import tempfile
    d = tempfile.mkdtemp(prefix="sel-")
    good = os.path.join(d, "a.py")
    secret = os.path.join(d, "id_rsa")
    with open(good, "w", encoding="utf-8") as fh:
        fh.write("x = 1\n")
    with open(secret, "w", encoding="utf-8") as fh:
        fh.write("key\n")
    cov = coverage(select([good, secret]))
    if cov["selected"] != [good] or cov["skipped_n"] != 1:
        raise SystemExit("SELFCHECK FAIL: %r" % (cov,))
    print("SELFCHECK PASS")
