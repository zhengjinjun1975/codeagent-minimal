#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""atom_spec.py — 原子契约校验器（基座扩展点的守门人，纯 stdlib，零依赖）。

一个目录要能被运行时当"原子"用，必须同时满足下面这些；少一条就不是契约内的原子，
而是"看起来像原子的普通脚本"——加载器/编排器会以各种方式静默失败。

  1  manifest.json 存在且是合法 JSON
  2  必备字段齐全：name / version / domain / description / entry / provides
     + permission / resource（P1-6：能力面声明与资源口径，对齐 Dify manifest.yaml /
     Agent Plugins 1.0.0——外部打包生态认这两个字段。值由 `manifest_caps.py` 从源码推导，
     `scripts/verify_manifest_caps.py` 守门，别手改）
  3  name == 目录名（否则 registry 键与加载路径对不上）
  4  provides 非空，能力名形如 `域.动作`
  5  inputs / outputs 是字符串列表
  6  entry 文件真实存在
  7  入口能导入；存在 AtomicAgent 子类；**类的 name / provides 与 manifest 完全一致**
     （漂移是这里最常见的坑：manifest 声明了但类里没注册 → 调用时才炸）
  8  load() 后状态为 ready，且每个 provides 都真的可调用
  9  depends_on 里每一项都能被本库某个原子 provides 覆盖

用法：
  python atom_spec.py check <原子目录>       # 校验一个
  python atom_spec.py check --all            # 校验全部原子（CI 门用）
  python atom_spec.py show <原子目录>        # 打印契约摘要（人看的）

退出码：有 error → 1；只有 warning → 0（风格问题不挡门）。
"""
import argparse
import glob
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import agent_loader                                        # noqa: E402
from atomic_base import AtomicAgent                        # noqa: E402
from capability_scope import FACETS                        # noqa: E402  复用权限词表，不另造

REQUIRED_FIELDS = ("name", "version", "domain", "description", "entry", "provides",
                   "permission", "resource")
_SEMVER = re.compile(r"^\d+\.\d+\.\d+$")
_CAP = re.compile(r"^[a-z][a-z0-9_-]*\.[a-z][a-z0-9_.-]*$")


def _res(name, errors, warnings):
    return {"ok": not errors, "name": name, "errors": list(errors), "warnings": list(warnings)}


def _load_manifest(agent_dir, name):
    """目录存在、manifest.json 在、JSON 可解析；任一不过返回 (None, 早期结果)。"""
    if not os.path.isdir(agent_dir):
        return None, _res(name, ["目录不存在: %s" % agent_dir], [])
    mp = os.path.join(agent_dir, "manifest.json")
    if not os.path.isfile(mp):
        return None, _res(name, ["缺 manifest.json"], [])
    try:
        with open(mp, encoding="utf-8") as f:
            m = json.load(f)
    except Exception as e:
        return None, _res(name, ["manifest.json 不是合法 JSON: %s: %s" % (type(e).__name__, e)], [])
    return m, None


def _check_required_fields(m, errors):
    """必备字段全齐？缺任一就返回 True（调用方直接返回）。"""
    for k in REQUIRED_FIELDS:
        if not m.get(k):
            errors.append("manifest 缺必备字段: %s" % k)
    return bool(errors)


def _check_name_version(m, name, errors, warnings):
    """name 必须等于目录名；version 形态只告警。"""
    if m["name"] != name:
        errors.append("manifest.name=%r 与目录名 %r 不一致（registry 键会对不上）"
                      % (m["name"], name))
    if not _SEMVER.match(str(m.get("version", ""))):
        warnings.append("version=%r 不是 x.y.z 形态" % m.get("version"))


def _check_provides(m, errors, warnings):
    """provides 非空列表 + 能力名『域.动作』形态。"""
    if not isinstance(m["provides"], list) or not m["provides"]:
        errors.append("provides 必须是非空列表")
    else:
        for cap in m["provides"]:
            if not isinstance(cap, str) or not _CAP.match(cap):
                warnings.append("能力名 %r 不是『域.动作』形态" % cap)


def _check_io_lists(m, errors):
    """inputs/outputs 必须是字符串列表。"""
    for k in ("inputs", "outputs"):
        v = m.get(k, [])
        if not isinstance(v, list) or any(not isinstance(x, str) for x in v):
            errors.append("%s 必须是字符串列表" % k)


def _check_permission_resource(m, errors):
    """P1-6：permission / resource 的形状与取值口径（两段各自小函数）。"""
    _check_permission(m, errors)
    _check_resource(m, errors)


def _check_permission(m, errors):
    """permission 必须是对象；needs 是词表内字符串列表；network 与 needs 里有没有 net 一致。"""
    perm = m.get("permission")
    if isinstance(perm, dict):
        needs = perm.get("needs")
        if not isinstance(needs, list) or any(not isinstance(x, str) for x in needs):
            errors.append("permission.needs 必须是字符串列表")
        elif not set(needs) <= set(FACETS):
            errors.append("permission.needs 有词表外的面 %r（词表见 capability_scope.FACETS）"
                          % sorted(set(needs) - set(FACETS)))
        if bool(perm.get("network")) != ("net" in (needs or [])):
            errors.append("permission.network 必须等于 needs 里有没有 net")
    else:
        errors.append("permission 必须是对象（含 needs / network）")


def _check_resource(m, errors):
    """resource 必须是对象；model_calls / timeout_sec / memory_mb 各自在区间内。"""
    res = m.get("resource")
    if isinstance(res, dict):
        for k, lo, hi in (("model_calls", 0, 1), ("timeout_sec", 1, 3600), ("memory_mb", 16, 65536)):
            v = res.get(k)
            if not isinstance(v, int) or not (lo <= v <= hi):
                errors.append("resource.%s 必须是 %d..%d 的整数（现值 %r）" % (k, lo, hi, v))
    else:
        errors.append("resource 必须是对象（含 model_calls / timeout_sec / memory_mb）")


def _check_entry_file(agent_dir, m, errors):
    """entry 文件真实存在？缺就返回 True（调用方直接返回）。"""
    if not os.path.isfile(os.path.join(agent_dir, str(m["entry"]))):
        errors.append("entry 文件不存在: %s" % m["entry"])
        return True
    return False


def _import_entry(agent_dir, m, errors):
    """导入入口模块；失败返回 None（调用方直接返回）。"""
    try:
        return agent_loader.import_entry(agent_dir, m)
    except Exception as e:
        errors.append("导入入口失败: %s: %s" % (type(e).__name__, e))
        return None


def _check_class(module, m, errors, warnings):
    """入口类的解析 + 与 manifest 的一致性（两段各自小函数）。"""
    cls = _resolve_class(module, m, errors)
    if cls is not None:
        _check_class_consistency(cls, m, errors, warnings)


def _resolve_class(module, m, errors):
    """按 manifest.agent_class 取类；没声明就扫模块里唯一的 AtomicAgent 子类。"""
    if m.get("agent_class"):
        cls = getattr(module, m["agent_class"], None)
        if cls is None:
            errors.append("agent_class=%r 在入口模块里不存在" % m["agent_class"])
        return cls
    for attr in dir(module):
        obj = getattr(module, attr)
        if (isinstance(obj, type) and getattr(obj, "__module__", None) == module.__name__
                and issubclass(obj, AtomicAgent) and obj is not AtomicAgent):
            return obj
    errors.append("入口未导出 AtomicAgent 子类，且 manifest 没有 agent_class 声明")
    return None


def _check_class_consistency(cls, m, errors, warnings):
    """类的 name / provides / domain 与 manifest 的一致性。"""
    if not (isinstance(cls, type) and issubclass(cls, AtomicAgent)):
        errors.append("入口里的 %s 不是 AtomicAgent 子类" % getattr(cls, "__name__", cls))
        return
    if cls.name != m["name"]:
        errors.append("类属性 name=%r 与 manifest.name=%r 不一致" % (cls.name, m["name"]))
    declared = set(cls.provides or [])
    manifest_caps = set(m["provides"])
    if manifest_caps - declared:
        errors.append("manifest 声明了但类没声明: %s" % sorted(manifest_caps - declared))
    if declared - manifest_caps:
        errors.append("类声明了但 manifest 没声明: %s" % sorted(declared - manifest_caps))
    if cls.domain != m.get("domain"):
        warnings.append("类 domain=%r 与 manifest domain=%r 不一致" % (cls.domain, m.get("domain")))


def _check_loaded(agent_dir, errors):
    """load 后状态 ready + 每个 provides 真可调用。"""
    # 加载到 ready + 能力真挂上（坏原子必须给出可读报错，不能把校验器自己弄崩）
    r = agent_loader.load_agent(agent_dir)
    if not r.get("ok"):
        errors.append("加载失败: %s" % r.get("error"))
    else:
        try:
            agent = r["data"]["agent"]
            caps = agent.capabilities()
            unregistered = [c for c, v in caps.items()
                            if v.get("declared") and not v.get("callable")]
            if unregistered:
                errors.append("声明了但没注册（load 后不可调用）: %s" % unregistered)
            if agent.status != "ready":
                errors.append("加载后状态不是 ready: %s" % agent.status)
        except Exception as e:
            errors.append("自省失败（provides/能力表结构坏）: %s: %s" % (type(e).__name__, e))


def _check_depends(m, provided_index, errors):
    """depends_on 每一项都要被本库某原子 provides 覆盖。"""
    for dep in (m.get("depends_on") or []):
        if provided_index is not None and dep not in provided_index:
            errors.append("depends_on=%r 在本库没有原子提供" % dep)


def validate(agent_dir, provided_index=None):
    """校验单个原子目录 → {ok, name, errors, warnings}。不抛异常。"""
    errors, warnings = [], []
    name = os.path.basename(os.path.normpath(agent_dir))
    m, early = _load_manifest(agent_dir, name)
    if early is not None:
        return early
    if _check_required_fields(m, errors):
        return _res(name, errors, warnings)
    _check_name_version(m, name, errors, warnings)
    _check_provides(m, errors, warnings)
    _check_io_lists(m, errors)
    _check_permission_resource(m, errors)
    if _check_entry_file(agent_dir, m, errors):
        return _res(name, errors, warnings)
    module = _import_entry(agent_dir, m, errors)
    if module is None:
        return _res(name, errors, warnings)
    _check_class(module, m, errors, warnings)
    _check_loaded(agent_dir, errors)
    _check_depends(m, provided_index, errors)
    return _res(name, errors, warnings)




def all_atom_dirs(root):
    """仓库里所有原子目录（agents/<域>/<名>/manifest.json）。"""
    pat = os.path.join(root, "agents", "*", "*", "manifest.json")
    return sorted(os.path.dirname(p) for p in glob.glob(pat))


def provided_index_of(dirs):
    idx = {}
    for d in dirs:
        try:
            with open(os.path.join(d, "manifest.json"), encoding="utf-8") as f:
                m = json.load(f)
        except Exception:  # fail-open: provided_index_of 里出错就跳过该条继续扫
            continue
        for cap in (m.get("provides") or []):
            idx[cap] = m.get("name")
    return idx


def validate_all(root):
    dirs = all_atom_dirs(root)
    idx = provided_index_of(dirs)
    return [validate(d, idx) for d in dirs]


def _print_report(results, verbose=True):
    bad = [r for r in results if not r["ok"]]
    warn = [r for r in results if r["ok"] and r["warnings"]]
    for r in bad:
        print("✗ %-28s %s" % (r["name"], "; ".join(r["errors"])))
    if verbose:
        for r in warn:
            print("! %-28s %s" % (r["name"], "; ".join(r["warnings"])))
    print("\n契约校验：%d 个原子，%d 通过，%d 失败，%d 有告警"
          % (len(results), len(results) - len(bad), len(bad), len(warn)))
    return 1 if bad else 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="原子契约校验器（基座扩展点守门人）")
    ap.add_argument("action", choices=["check", "show"])
    ap.add_argument("path", nargs="?", help="原子目录；配合 --all 可省略")
    ap.add_argument("--all", action="store_true", help="校验仓库内全部原子")
    ap.add_argument("--quiet", action="store_true", help="不打印告警明细")
    ns = ap.parse_args(argv)

    if ns.all:
        results = validate_all(HERE)
        return _print_report(results, verbose=not ns.quiet)

    if not ns.path:
        ap.error("check 需要给原子目录，或用 --all")
    d = os.path.abspath(ns.path)
    if ns.action == "show":
        idx = provided_index_of(all_atom_dirs(HERE))
        r = validate(d, idx)
        with open(os.path.join(d, "manifest.json"), encoding="utf-8") as f:
            m = json.load(f)
        print(json.dumps({"manifest": m, "校验": r}, ensure_ascii=False, indent=2))
        return 0 if r["ok"] else 1
    return _print_report([validate(d, provided_index_of(all_atom_dirs(HERE)))],
                         verbose=not ns.quiet)


if __name__ == "__main__":
    sys.exit(main())
