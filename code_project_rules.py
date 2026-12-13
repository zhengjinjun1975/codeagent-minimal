"""项目级规则解析：从 root 向上收集 AGENTS.md，拼成可注入系统提示的文本。"""
import os
import sys

MAX_CHARS_PER_FILE = 2000
TRUNC_MARK = "…[规则已截断]"
NO_ROOT_MARK = "未指定项目根"

_HEADER = "──── 项目规则（越近越优先）────"
_BEGIN = "<!-- AGENTS:BEGIN -->"
_END = "<!-- AGENTS:END -->"
_CONFLICT = "[项目规则冲突：CLAUDE.md 与 AGENTS.md 内容不同，请只保留一个真相源]"
_NO_ROOT = "[项目规则未加载：未指定项目根]"
_NO_FILE = "[项目规则未加载：该根下未找到 AGENTS.md]"

_CACHE = {}


def _extract(text):
    b = text.find(_BEGIN)
    e = text.find(_END)
    if b != -1 and e != -1 and e > b:
        return text[b + len(_BEGIN):e].strip()
    return text.strip()


def _read(path):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return f.read()
    except (OSError, UnicodeDecodeError):  # fail-open: 规则文件读不了就当这一级没有规则（结果会带上"未找到"标记）
        return None


def _levels(root, max_up=32):
    """从 root 向上收集规则文件的目录列表（由近及远），**有边界**。

    旧实现一路走到盘符根 —— 实测把临时目录当根时会越过项目边界，
    捡到 `C:/Users/<用户>/AGENTS.md` 并把无关的全局规则注入进来（真缺陷，已复现）。
    边界规则（确定性，不猜）：
      1. 向上遇到含 `.git` 的目录（仓库根）→ 含该级即止，不越界到兄弟/上级项目；
      2. 没有 `.git` 时一路上溯，但**用户家目录与盘符根本身永不作为来源**
         （实测缺陷：临时目录当根时会捡到 `C:/Users/<用户>/AGENTS.md`，把无关的全局规则注进任务提示）；
      3. max_up 兜底防病态深路径。
    """
    top = os.path.abspath(root)
    home = os.path.realpath(os.path.expanduser("~")).replace("\\", "/").rstrip("/").lower()
    out = []
    cur = top
    for _ in range(int(max_up)):
        key = os.path.realpath(cur).replace("\\", "/").rstrip("/").lower()
        if key == home or os.path.dirname(cur) == cur:
            # 用户家目录 / 盘符根**本身**永远不作为规则来源：实测缺陷是从临时目录当根时
            # 一路捡到 `C:/Users/<用户>/AGENTS.md`，把无关的全局规则注进了任务提示。
            break
        out.append(cur)
        if os.path.isdir(os.path.join(cur, ".git")):
            break          # 仓库根：含该级即止（不越界到兄弟/上级项目）
        cur = os.path.dirname(cur)
    return out or [top]


def _rule_part(d: str):
    """单目录的规则片段；没有可用规则返回空串。"""
    ovr = os.path.join(d, "AGENTS.override.md")
    base = os.path.join(d, "AGENTS.md")
    chosen = ovr if os.path.isfile(ovr) else (base if os.path.isfile(base) else None)
    if not chosen:
        return ""
    raw = _read(chosen)
    if raw is None:
        return ""
    body = _extract(raw)
    if not body:
        return ""
    part = "# 项目规则（%s）\n%s" % (os.path.abspath(chosen), body)
    if len(part) > MAX_CHARS_PER_FILE:
        part = part[:MAX_CHARS_PER_FILE] + TRUNC_MARK
    return part


def _has_conflict(d: str, base: str) -> bool:
    """CLAUDE.md 与 AGENTS.md 同在且内容不同 → 记一处冲突（软链不算）。"""
    claude = os.path.join(d, "CLAUDE.md")
    if not (os.path.isfile(claude) and not os.path.islink(claude) and os.path.isfile(base)):
        return False
    c, b = _read(claude), _read(base)
    return c is not None and b is not None and c != b


def _collect(root):
    parts = []
    conflict = False
    for d in reversed(_levels(root)):  # 由远及近
        part = _rule_part(d)
        if part:
            parts.append(part)
        conflict = conflict or _has_conflict(d, os.path.join(d, "AGENTS.md"))
    if not parts:
        return _NO_FILE
    text = _HEADER + "\n\n" + "\n\n".join(parts)
    if conflict:
        text += "\n\n" + _CONFLICT
    return text


def for_root(root, use_cache=True) -> str:
    if not root or not os.path.isdir(root):
        key = "<none>"
        if use_cache and key in _CACHE:
            return _CACHE[key]
        result = _NO_ROOT
        if use_cache:
            _CACHE[key] = result
        return result
    key = os.path.normcase(os.path.realpath(root))
    if use_cache and key in _CACHE:
        return _CACHE[key]
    result = _collect(root)
    if use_cache:
        _CACHE[key] = result
    return result


def reset_cache() -> None:
    _CACHE.clear()


if __name__ == "__main__":
    import tempfile

    failures = []

    def check(name, cond):
        if not cond:
            failures.append(name)

    # 1 空目录
    d1 = tempfile.mkdtemp()
    r1 = for_root(d1)
    check("1-空目录含未加载", "项目规则未加载" in r1)

    # 2 仅标记
    d2 = tempfile.mkdtemp()
    with open(os.path.join(d2, "AGENTS.md"), "w", encoding="utf-8") as f:
        f.write(_BEGIN + "\nMARK_ONLY\n" + _END)
    r2 = for_root(d2)
    check("2-含MARK_ONLY", "MARK_ONLY" in r2)
    check("2-不含未指定根", "未指定项目根" not in r2)

    # 3 父子两层
    d3 = tempfile.mkdtemp()
    os.mkdir(os.path.join(d3, ".git"))  # 边界标记：有 .git 才会把父级一并收进来，故须造出仓库根才能验"远在前"
    child = os.path.join(d3, "sub")
    os.mkdir(child)
    with open(os.path.join(d3, "AGENTS.md"), "w", encoding="utf-8") as f:
        f.write("MARK_FAR")
    with open(os.path.join(child, "AGENTS.md"), "w", encoding="utf-8") as f:
        f.write("MARK_NEAR")
    r3 = for_root(child)
    check("3-远在前", r3.find("MARK_FAR") != -1 and r3.find("MARK_FAR") < r3.find("MARK_NEAR"))

    # 4 override 优先
    d4 = tempfile.mkdtemp()
    with open(os.path.join(d4, "AGENTS.override.md"), "w", encoding="utf-8") as f:
        f.write("MARK_OVR")
    with open(os.path.join(d4, "AGENTS.md"), "w", encoding="utf-8") as f:
        f.write("MARK_BASE")
    r4 = for_root(d4)
    check("4-含OVR", "MARK_OVR" in r4)
    check("4-不含BASE", "MARK_BASE" not in r4)

    # 5 截断
    d5 = tempfile.mkdtemp()
    with open(os.path.join(d5, "AGENTS.md"), "w", encoding="utf-8") as f:
        f.write("A" * 3000)
    r5 = for_root(d5)
    check("5-含截断标记", TRUNC_MARK in r5)
    body5 = r5.split("\n", 2)[-1]
    check("5-长度受控", len(body5) <= MAX_CHARS_PER_FILE + len(TRUNC_MARK) + 5)

    # 6 冲突
    d6 = tempfile.mkdtemp()
    with open(os.path.join(d6, "AGENTS.md"), "w", encoding="utf-8") as f:
        f.write("AAA")
    with open(os.path.join(d6, "CLAUDE.md"), "w", encoding="utf-8") as f:
        f.write("BBB")
    r6 = for_root(d6)
    check("6-含冲突", "项目规则冲突" in r6)

    # 7 幂等 + reset
    d7 = tempfile.mkdtemp()
    with open(os.path.join(d7, "AGENTS.md"), "w", encoding="utf-8") as f:
        f.write("MARK_IDEM")
    a = for_root(d7)
    b = for_root(d7)
    check("7-幂等", a == b)
    reset_cache()
    check("7-reset清空", len(_CACHE) == 0)

    if failures:
        print("SELFCHECK FAIL:", ", ".join(failures))
        sys.exit(1)
    print("SELFCHECK PASS")