#!/usr/bin/env python3
"""test_select_and_edit_routing.py — 从母体迁入的两项能力的契约测试。

1. select_targets：审查范围决策，密钥/二进制/超大/排除项被跳过，coverage 数字对。
2. edit_routing：编辑型任务分流，写类步骤改走 runloop；新建型任务原样返回。
"""
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(HERE)
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

import select_targets
import edit_routing


# ═══ 1. select_targets ═══

def test_select_skips_secret_and_binary():
    d = tempfile.mkdtemp(prefix="st-test-")
    good = os.path.join(d, "a.py")
    secret = os.path.join(d, "id_rsa")
    pem = os.path.join(d, "server.pem")
    binary = os.path.join(d, "img.png")
    open(good, "w", encoding="utf-8").write("x = 1\n")
    open(secret, "w", encoding="utf-8").write("PRIVATE KEY")
    open(pem, "w", encoding="utf-8").write("-----BEGIN")
    open(binary, "wb").write(b"\x89PNG\r\n\x1a\nxxx")

    rows = select_targets.select([good, secret, pem, binary])
    reasons = {os.path.basename(r["path"]): r["reason"] for r in rows}
    assert reasons["a.py"] == "included"
    assert reasons["id_rsa"] == "secret_path"
    assert reasons["server.pem"] == "secret_path"
    assert reasons["img.png"] == "binary"


def test_select_coverage_numbers():
    d = tempfile.mkdtemp(prefix="st-cov-")
    files = []
    for i in range(3):
        p = os.path.join(d, "f%d.py" % i)
        open(p, "w", encoding="utf-8").write("x = %d\n" % i)
        files.append(p)
    secret = os.path.join(d, ".env")
    open(secret, "w", encoding="utf-8").write("KEY=x")
    files.append(secret)

    cov = select_targets.coverage(select_targets.select(files))
    assert cov["selected_n"] == 3
    assert cov["skipped_n"] == 1
    assert len(cov["selected"]) == 3
    assert cov["skipped"][0]["reason"] == "secret_path"


def test_select_include_exclude_and_size():
    d = tempfile.mkdtemp(prefix="st-flt-")
    py = os.path.join(d, "keep.py")
    big = os.path.join(d, "big.py")
    txt = os.path.join(d, "note.txt")
    open(py, "w", encoding="utf-8").write("x=1\n")
    open(big, "w", encoding="utf-8").write("x" * 3000)
    open(txt, "w", encoding="utf-8").write("note")

    rows = select_targets.select([py, big, txt], include=["*.py"], max_bytes=2000)
    reasons = {os.path.basename(r["path"]): r["reason"] for r in rows}
    assert reasons["keep.py"] == "included"
    assert reasons["big.py"] == "too_large"
    assert reasons["note.txt"] == "user_exclude"


# ═══ 2. edit_routing ═══

def test_edit_only_reroutes_write_steps():
    chain = [{"capability": "code.implement", "inputs": {"task": "$task"}},
             "test.run"]
    out = edit_routing.apply_edit_only_routing(chain, "只改 store.py 里的 save 函数")
    assert out[0]["capability"] == "code.runloop"
    assert out[1] == "test.run"
    # 不改入参
    assert chain[0]["capability"] == "code.implement"


def test_new_task_keeps_chain():
    chain = [{"capability": "code.implement"}, "test.run"]
    out = edit_routing.apply_edit_only_routing(chain, "写一个新的解析器")
    assert out is chain


def test_edit_only_string_steps():
    chain = ["code.write", "code.implement", "code.plan"]
    out = edit_routing.apply_edit_only_routing(chain, "最小 diff 修一下")
    assert out == ["code.runloop", "code.runloop", "code.plan"]


def test_looks_edit_only_guard():
    assert edit_routing.looks_edit_only("只修改 a.py")
    assert edit_routing.looks_edit_only("不要新建文件，改现有的")
    assert not edit_routing.looks_edit_only("新建一个模块")
    assert not edit_routing.looks_edit_only("重新实现一个")
