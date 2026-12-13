# 母体能力迁移开源储备清单（2026-12-13）

## 结论

母体 `code-agent-lab` 里有一层开源线 `codeagent-minimal` 真正缺的能力：工程侧的决策、度量与自证。这批能力大多不依赖母体的内部环境，可以逐条搬。

按可搬程度分三档：

- **第一批：可搬且值得搬** 7 项，依赖干净，改造量小，搬一个验一个（已完成 2 项，见下）。
- **第二批：可搬但要改造** 5 项，带路径、依赖或形态问题，得先剥干净。
- **第三批：明确不搬** 产品形态和内部件，别费劲。

这份文档只是储备，不代表迁移已经启动。具体哪天动、动哪几条，另行指令。

## 已完成（2026-12-13，本地改动，待推）

已从第一批划掉两项，落到开源仓并接好线，本地验证全绿，留待明后天推远端：

- **编辑型任务分流** → `edit_routing.py`。母体原版依赖 `engine_agent_impl.looks_edit_only`，开源线没有该模块，把判定常量与 `looks_edit_only()` 内置进来自包含；链步骤改写拆成模块级 `_reroute_step()` 过宪法门。接入点：`agent_runtime._chain_select()` 选中链后 fail-open 调用，命中时 selection 记 `edit_only_rerouted=True`。
- **审查范围决策** → `select_targets.py`。母体 `_decide` 8 参数、分支多，拆成 `_skip_before_stat` / `_skip_after_stat` / `_decide` 三个模块级函数，对外 `select()` 关键字不变；二进制探测的 `except` 补 `fail-open` 标记过静默吞错门。接入点：`review.light_review()` 全审前 fail-open 筛选，筛掉密钥/二进制/超大文件。
- 两项与母体逐项对拍一致（含 include/exclude/deleted/diff 组合、字符串步骤链、新建型任务不变），新增 7 条契约测试 `tests/test_select_and_edit_routing.py`。
- 验证：宪法门_changed rc=0（CI 同基线）、其余九门全绿、7 条新测试全过、接入行为实测通过。全量 pytest 本机被安全钩子拦，交 CI 验证。

## 边界口径

开源线的约束决定了什么能进来：

- 单体形态，运行时零第三方依赖。
- 数据不出厂，不碰真实客户工单与夹具。
- Apache-2.0，不引入来源不清的代码。
- 版本号两条线各自数（母体 0.36.0，开源 0.8.6），迁移能力时不要并轨。

**零第三方依赖是硬门，不是偏好。** `scripts/verify_runtime_deps.py` 扫运行时文件的顶层 import，白名单是标准库 + 本仓模块 + `config/runtime_deps.json` 里的额外允许集。想给 numpy 开例外也能做，但不建议为了两个小算法把口子撕开。

四条红线：碰到配置中心、三体桥接、本机模型门控、领域原子库的，不搬；指向 `D:/finetune`、`D:/sanyou-os` 的路径，不搬；真实工单夹具与母体实测数字，不搬；引擎拆成 13 个 `engine_*.py` 的结构性重构，不搬。

## 第一批：可搬且值得搬

这 7 项在母体里都是独立模块，纯标准库或已有注入口，开源仓目前都没有同名文件。

| 能力 | 母体源 | 开源落点 | 改造要点 | 验收 |
|---|---|---|---|---|
| 规则路由 | `rules_router.py` | 仓根 `rules_router.py` | `load_rules()` / `route()` / `report()`，按文件特征只给相关规则 | 同一路径命中与不命中各一例 |
| 变更台账 | `change_log.py` | 仓根 `change_log.py` | `append()` / `read()` / `tail()`；默认落自身目录，改成可传 path + 环境变量，写法参考 `reward_ledger.py` | append 后 read 比对，加一个并发写一例 |
| 一单两视图 | `runs_report.py` | 仓根 `runs_report.py` | `report()` / `explain()`；开源已有 `run_journal.py` 可作事件源，先确认事件 kind 与母体一致 | 拿一个真实 run_id 生成报告，断言两个视图字段齐 |
| 奖励登记 | `reward_ledger.py` | 仓根 `reward_ledger.py` | `key()` / `append()` / `read_all()` / `summary()`；已用 `CODEAGENT_REWARD_LEDGER` 环境变量，最接近原样搬 | append 两条不同极性，summary 数字对；过 `verify_runtime_deps.py` |
| 失败重放 | `replay.py` | 仓根 `replay.py` | `replay(tasks, times, llm_generate, gen_factory, out)` 是注入式，不碰本机模型，这是它能进开源的关键 | 假生成器跑两遍，一致性统计可复现 |
| 元改进度量 | `meta_stats.py` | 仓根 `meta_stats.py` | `compute()` / `snapshot()` / `trend()`；四个 `DEFAULT_*` 写死母体仓的绝对路径，必须改成参数或环境变量 | 传临时 jsonl 跑 compute/snapshot；全文搜确认无母体仓绝对路径残留 |
| BM25 检索 | `atoms/bm25_search.py` | 新建 `atoms/` 放 `bm25_search.py` | `tokenize()` + `BM25` 类，纯标准库，无领域痕迹 | 小语料排序正确；过 `verify_atoms_graph.py`，新建目录要确认是否需登记 |

**顺序建议**：先搬 `rules_router` 这类无状态纯函数（`edit_routing`、`select_targets` 已完成），再搬 `change_log`、`reward_ledger`、`meta_stats` 这类有台账状态的，最后碰 `atoms/`——它会牵动 atoms graph 门。

**上一轮说法更正**：先前把三个算法原子都说成"纯标准库"不准确。核实后只有 `bm25_search.py` 是纯标准库；`softmax.py` 和 `isolation_forest.py` 都 import numpy，已挪到第二批处理。

## 第二批：可搬但要改造

| 能力 | 母体源 | 要解决的问题 | 建议做法 |
|---|---|---|---|
| 跑分底座 | `bench/`（16 个 py + seeded） | 母体整套 289 个文件，带真实工单夹具和基线数字，不能整搬 | 只搬骨架：`loader` / `judge` / `gate` / `selftest` / `fixture_check` / `keycheck` / `report` / `run`，配一小组公开可跑的题集。夹具和实测数字留母体，报告按开源口径重写 |
| 清单批量执行 | `batch_queue.py` | 概念通用，但带母体路径 | 剥掉路径后搬"批量执行 + 逐单自证"这一层 |
| 三方契约一致门 | `scripts/verify_contract_threeway.py` | 脚本注释里留着老的 `D:/codeagent-minimal` 路径 | 与现有 `test_capability_contract.py` 不重复，后者只查三个遗留契约字段；这个门查 manifest / registry / 类属性三处 inputs 是否同一套。改掉路径口径后补进来 |
| 生命周期采集 | `hooks.py` | 文件头部自己写着"母体内部件，不进开源"，`DEFAULT_SAMPLER_DIRS` 指向本机 | 只取采集思路，自己按开源仓口径重写，不原样拷 |
| softmax / isolation forest | `atoms/softmax.py`、`atoms/isolation_forest.py` | 都依赖 numpy，破零第三方口径；`isolation_forest.py` 目前只有一个 demo 函数 | softmax 用标准库重写；isolation forest 先补出可复用 API，否则搬过去只是个演示，不值当 |

跑分底座是这一批里含金量最高的一块，也是工作量最大的一块。建议单独排期，不要和第一批混在一个批次里。

## 第三批：明确不搬

- 引擎拆成 13 个 `engine_*.py` 的结构性重构。开源线刻意保留单体引擎，这是产品形态选择。
- `config_center.py`、三体桥接原子、perf-gate 的 attach 机制、`laya_dispatch.py`。
- 所有指向 `D:/finetune`、`D:/sanyou-os` 的路径、调度层和真实工单夹具。
- `reward_ledger` 之外更上层的调度与奖励体系。
- 母体版本号体系。两条线各自计数，混了就乱。

## 启动顺序与验收

按性价比排三批，不要一口气全搬：

1. 第一批纯函数与无状态模块，一条一验。
2. 第一批有状态台账模块，验完补门。
3. 第二批的跑分底座单独排期，其余按依赖顺序插空。

每搬完一批，跑一遍 CI 同款检查：

```
python -m pytest tests/ -v
python scripts/verify_runtime_deps.py
python scripts/verify_no_secrets.py
python scripts/constitution_gate_changed.py
python scripts/verify_atoms_graph.py
python scripts/export_contracts.py --check
python scripts/verify_silent_except_policy.py
```

动到 `atoms/` 时补跑 `python scripts/verify_atoms_graph.py --check-drift`。全部搬完再按 CI 完整清单过一遍，包括 `verify_download_ready.py`、`verify_evals.py` / `run_evals.py`、`verify_audit_nonempty.py`。

两条容易踩的坑：一是台账类模块默认路径指向母体，上线前必须改成参数或环境变量，否则搬过去也跑不起来；二是只搬代码不补门，能力进来了却没人验，等于没搬。
