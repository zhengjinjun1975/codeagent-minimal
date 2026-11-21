"""从长输出中抽取失败要点并前置。纯标准库、无副作用、确定性。"""

_PREFIXES = (
    "FAILED ", "ERROR ", "E   ", "AssertionError", "AttributeError",
    "TypeError", "NameError", "IndentationError", "SyntaxError", "Traceback",
)


def digest(text, max_items=8) -> str:
    if not isinstance(text, str):
        text = ""
    if max_items <= 0:
        return ""
    seen, items = set(), []
    for line in text.splitlines():
        line = line.strip()
        if not line or line in seen:
            continue
        if line.startswith(_PREFIXES):
            seen.add(line)
            items.append(line)
            if len(items) == max_items:
                break
    if not items:
        return ""
    return "失败要点(共 %d 条)：\n" % len(items) + "".join("- " + i + "\n" for i in items)


def with_digest(text, max_items=8) -> str:
    d = digest(text, max_items)
    if d:
        return d + "\n" + text
    return text


if __name__ == "__main__":
    fails = []

    def check(name, cond):
        if not cond:
            fails.append(name)

    txt1 = (
        "collected 3 items\n"
        "tests/test_x.py::test_a FAILED\n"
        "FAILED tests/test_x.py::test_a - AssertionError: 1 != 2\n"
        "some unrelated noise line\n"
        "E   assert 1 == 2\n"
        "1 failed\n"
    )
    d1 = digest(txt1)
    check("1a", "test_a" in d1)
    check("1b", "assert 1 == 2" in d1)
    check("1c", "unrelated noise" not in d1)

    txt2 = "FAILED a\nFAILED a\nFAILED a\nFAILED b\n"
    d2 = digest(txt2)
    check("2a", d2.count("- FAILED a") == 1)
    check("2b", d2.index("- FAILED a") < d2.index("- FAILED b"))

    txt3 = "".join("FAILED case_%d\n" % i for i in range(20))
    check("3", digest(txt3, max_items=3).count("\n- ") == 3)

    check("4a", digest("全部通过\n正常输出") == "")
    check("4b", with_digest("全部通过\n") == "全部通过\n")

    w = with_digest(txt1)
    check("5a", w.startswith("失败要点("))
    check("5b", txt1 in w)

    check("6a", digest(None) == "")
    check("6b", digest(txt1, max_items=0) == "")

    if fails:
        print("SELFCHECK FAIL:", ", ".join(fails))
        raise SystemExit(1)
    print("SELFCHECK PASS")