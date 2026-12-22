# FormalChemGen

[English](README.md) | 简体中文

[![CI](https://github.com/FormalChem/FormalChemGen/actions/workflows/ci.yml/badge.svg)](https://github.com/FormalChem/FormalChemGen/actions/workflows/ci.yml)
[![Python](https://img.shields.io/badge/Python-3.11%2B-blue)](pyproject.toml)
[![Lean 4](https://img.shields.io/badge/Lean-4%20v4.36.0-purple)](docs/architecture_v3.0.md)
[![License](https://img.shields.io/badge/License-Apache--2.0-green)](LICENSE)

**FormalChemGen** 是面向机理化学体系的精确有理数计算与形式化机理发现引擎，覆盖集合隶属参数反演（set-membership parameter inversion）、考虑模型偏差传播的鲁棒操作窗口优化、多机理可区分最优实验设计（OED）、三条互补机理生成路线、L1–L4 多级形式化验证、离线交互式诊断报告，以及可选的 Lean 4（`v4.36.0`）形式化认证。引擎在反演前审计跨实验条件差异，并通过 `@2` 不可变 JSON 契约与 `FormalChemLab` 交互，两者之间保持零 Python 导入耦合。

## 为什么选择 FormalChemGen

- **精确有理数区间，而非浮点估计。** 参数以闭 `Fraction` 区间盒表示；SIVIA 二分、单调端点包络、Z3 `QF_LRA` 约束与 Lean 定理陈述共用同一套精确算术。
- **偏差传播贯穿全部决策。** 声明的输出端偏差界 `δ` 会被传播到安全约束检查、动力学失效对照、`uncoupled` 与同参数 `paired` 支配比较以及 OED 分离度计算中，且不随操作点调参。
- **三条互补机理生成路线与 L1–L4 多级形式化验证（`v3.0.0`）。** 集成模板网络生成、类型化图重写与离线引导式修复三条互补路线，经由 L1 物理/化学守恒与热力学检查、L2 Z3 `QF_LRA` 领域模型卡检查、L3 仿真/SIVIA 与证据资格门控、L4 单线程 Lean 4 定理审计的正交状态机逐级筛选候选机理。
- **诚实阻断证据不足的推荐与自动派发。** 仅含文献数据或证据不完整的运行不会发布正式推荐操作点；`lab_measured = 0` 下结构上永不输出 `verified_wet_lab` 或 `certified_recommendation`，多机理 Maximin OED 亦硬锁定人工审批（`advisory_only=true`、`can_auto_dispatch=false`、`requires_human_approval=true`）。
- **可选的 Lean 4 双库内核证书。** 化学计量守恒、首反应正配平与精确有理数不等式可在 Lean `v4.36.0` 中单线程（`-j1`）编译验证，只读扫描双预编译 `.olean` 库 `chemlib`（215 模块）与 `FormalChem`（362 模块），共计 577 个模块（排除 25 个孤立 `.olean`，0 命名冲突，不调用 `lake build`），仅使用标准三条公理（`Classical.choice`、`Quot.sound`、`propext`），无 `sorry`，无 linter 警告。

`v3.0.0` 在保留 `v2.0.0`（5 个无环分层、17 个模块、6,279 行）100% 向后兼容的基础上，新增 `formalchemgen/v3/`（40 个模块、5,725 行；整个 `formalchemgen/` 共 57 个模块、12,004 行），零新增第三方依赖（Python 3.11+，`z3-solver>=5.0`）。模块清单与契约定义见 [docs/architecture_v3.0.md](docs/architecture_v3.0.md) 与 [docs/architecture_v2.0.md](docs/architecture_v2.0.md)。

## 界面预览

![FormalChemGen 离线诊断报告](docs/assets/report_overview.png)

`formalchemgen demo-meoh2025 --skip-lean` 生成的离线诊断报告：包含裁决横幅、下一步实验台行动计划，以及传播偏差界后的 `STY_MeOH` SVG 区间图。

## 60 秒快速上手（无需编写 Python 代码，也无需安装 Lean）

```bash
git clone https://github.com/FormalChem/FormalChemGen.git
cd FormalChemGen
pip install -e .

formalchemgen init-project my_cell --template electrochem
formalchemgen run my_cell --skip-lean --out outputs/my_cell
```

安装需要 Python 3.11+；`pip install -e .` 同时安装 `z3-solver>=5.0` 依赖（`v3.0.0` 无额外第三方依赖）。使用 `--skip-lean` 运行时不需要安装 Lean。

- `init-project` 基于三个内置模板之一生成 `model.json`、`observations.csv` 与 `run_config.json`：`minimal`、`electrochem`、`thermal_meoh`。
- `run` 默认在终端打印简洁可读的摘要，支持 `--json` 输出规范化的机器可读结果，并在输出目录写入 `report.html` 与 `report.md`。
- 用任意浏览器离线打开 `outputs/my_cell/report.html`：报告完全自包含、不发起任何网络请求，包含 SVG 区间图、可筛选的操作窗口浏览器以及实验台行动计划。使用 `--skip-lean` 时不会在缺少 Lean 证书的情况下发布正式推荐。

| 模板 | 体系 | 覆盖内容 |
| --- | --- | --- |
| `minimal` | 催化异构化 A → B | 单参数对、单一观测量、三行模拟数据；用于检查工具链 |
| `electrochem` | 连续流 CO₂ 还原制 CO | 电压/选择性耦合权衡、线性进料约束、`4.5 V` 安全上限、派生速率观测量 |
| `thermal_meoh` | 固定床 CO₂ 制甲醇（`CMA 400`） | 完整 Table 3 观测、偏差界、外部参比上限、紧凑候选点列表 |

反演可行的运行会写出全部 JSON 产物（`audit.json`、`inversion.json`、`optimization.json`、`holdout.json`、`decision.json` 等）以及 `report.html` 与 `report.md`；若在反演阶段提前终止（`indeterminate` 或 `falsified`），则写出 `audit.json`、`inversion.json` 及两份报告。

关于字段规范、公式语法、CSV 列定义以及切换到完整 Lean 认证的步骤，见 [docs/quickstart_custom_system.md](docs/quickstart_custom_system.md)。

## 一次运行的流程

1. **条件审计** — 比较观测记录间的 `conditions_meta`，拒绝混合训练工况，标记共享批次相关性与混杂外部参比，并区分同结构基线与跨结构外部上限。
2. **精确有理数反演** — 运行带不动点收缩的精确 `Fraction` SIVIA，得到 `inner` 与 `boundary` 参数盒，并给出严格三态裁决（`feasible`、`indeterminate` 或 `falsified`）。
3. **样本外留出验证** — 在外层参数覆盖加上与反演相同的偏差界上检查留出观测；一致性仅作为必要条件。
4. **证据分级** — 将运行归入 `literature_only`、`needs_local_calibration`、`local_validation_failed` 或 `recommendation_candidate`；正式推荐被阻断时给出有界的本地标定计划。
5. **偏差传播优化与 OED** — 在 Z3 `QF_LRA` 约束与非线性安全界限下筛选外层覆盖，并将 `δ` 纳入支配判断（`uncoupled` 或同参数 `paired`）、动力学失效对照以及最大区分度 OED 分离度。
6. **报告与可选认证** — 生成离线交互式报告；配置 Lean `v4.36.0` 后，进一步编译并审计化学计量与有理数定理证书。

## `v3.0.0` 机理发现、L1–L4 验证与多机理 OED

`v3.0.0` 在不破坏任何 `v2.0.0` 接口与命令的前提下，将引擎扩展至假设机理生成、多级形式化验证与多机理辨识实验设计，详细架构见 [docs/architecture_v3.0.md](docs/architecture_v3.0.md)。

### 三条互补机理生成路线

- **路线 A（`TemplateNetworkProposer`）** — 基于化学模板与守恒规则从零生成候选反应网络，适用于无种子场景下的系统性探索。
- **路线 B（`TypedGraphRewriteProposer`）** — 基于类型化反应图重写规则探索结构变体与拓展路径。
- **路线 C（`GuidedEditProposer`）** — 配备离线确定性 `RuleGuidedRepairClient`，对给定的 `seed_candidate` 执行定向诊断与局部修复（无种子输入时不生成候选）。

### L1–L4 多级形式化验证与正交状态机

- **L1（物理与化学基本律）** — 校核元素与电荷守恒、量纲一致性、热力学上限、细致平衡与单调性约束。
- **L2（领域模型卡约束）** — 使用 Z3 `QF_LRA` 校验候选机理是否落入领域模型卡声明的适用域并避开排除项。
- **L3（仿真/SIVIA 与证据资格门控）** — 执行仿真或集合隶属反演并由正交状态机核算证据等级；在 `lab_measured = 0` 下，结构上永不输出 `verified_wet_lab` 或 `certified_recommendation`。
- **L4（Lean 4 定理证明与公理审计）** — 以单线程（`-j1`）在 Lean `v4.36.0` 下编译并审计候选机理的整网化学计量守恒与首反应正配平定理，仅允许标准三公理（`Classical.choice`、`Quot.sound`、`propext`），只读检索 `chemlib`（215 模块）+ `FormalChem`（362 模块）= 577 模块双预编译 `.olean` 索引。

### 多机理 Maximin OED 与版本化 Schema

- **多机理 Maximin OED** — 面向多组竞争机理计算最坏情况下的最大最小（Maximin）区分实验点，输出强制锁定 `advisory_only=true`、`can_auto_dispatch=false`、`requires_human_approval=true`，所有方案须经人工审批。
- **`schemas/v3/` 版本化契约** — 提供 5 套显式版本化的 JSON Schema：`hypothesis_candidate@1`、`domain_model_card@1`、`simulation_oracle_request@1`、`simulation_oracle_response@1`、`verification_verdict@1`，并随附与 `FormalChemLab` 逐字节一致的黄金测试向量 `canonical_vectors.json`。

### CLI 命令增量

`v3.0.0` 完整保留全部 7 个 v2 命令（`init-project`、`run`、`doctor`、`validate-lab-contract`、`demo-nature2024`、`demo-co2rr2021`、`demo-meoh2025`），同时扩展 `doctor` 并新增 3 个 v3 命令：

| 命令 | 变化 | 用途 |
| --- | --- | --- |
| `formalchemgen doctor` | 增补字段 | 在原有环境检查基础上新增 `dual_library` 字段，报告 `chemlib` + `FormalChem` 双预编译 `.olean` 库状态 |
| `formalchemgen v3-verify` | 新增 | 对候选机理执行 L1–L4 多级形式化验证与正交状态机裁决 |
| `formalchemgen v3-discover` | 新增 | 在给定预算下运行路线 A / B / C 机理生成与验证流水线 |
| `formalchemgen v3-oed` | 新增 | 计算多机理 Maximin 区分实验设计建议（硬锁定人工审批） |

## 内置工作案例

| 案例 | 领域 | 关键机理 / 安全特征 | 命令 |
| --- | --- | --- | --- |
| Li-NRR，Li 等，*Nature* 2024 | 电化学（锂介导氮气还原） | 锂沉积/氮化化学计量、水响应反演、`4.5 V` 硬件上限、硬件安全的标定计划 | `formalchemgen demo-nature2024 --skip-lean --summary --out outputs/nature2024` |
| 脉冲 CO₂RR，Xu 等，*ACS Energy Lett.* 2021 | 电化学（脉冲 CO₂RR 膜电极） | 非单调火山型选择性、`8.03 M` K₂CO₃ 溶解度上限、原生同参数 `paired` 支配 | `formalchemgen demo-co2rr2021 --skip-lean --summary --out outputs/co2rr2021` |
| 固定床热催化甲醇，*ACS Omega*（`CMA 400`） | 热催化（固定床 CO₂ 加氢） | 电中性气相化学计量、`4×` GHSV 留出集、`573 K` 铜烧结床层温度上限 | `formalchemgen demo-meoh2025 --skip-lean --summary --out outputs/meoh2025` |

完整数值结果、DOI、留出集区间、拒绝计数、Lean 定理数量以及 `FormalChemLab` 往返细节见 [docs/worked_cases.md](docs/worked_cases.md)。

## 在 FormalChem 生态中的位置

```mermaid
flowchart LR
    LIBS["只读 Lean 4 双库 (chemlib 215 + FormalChem 362 = 577 预编译 .olean 模块)"]
    GEN["FormalChemGen (v2 反演/优化/OED/报告 + v3 机理发现/L1–L4 验证/Maximin OED)"]
    SIDECARS["不可变 JSON 契约 (system_ref@2, discrepancy_cert@2, experiment_observation@2, falsification_oed@2, discovery_feedback@2)"]
    LAB["FormalChemLab (实验协议编译器, 护栏, 运行时安全过滤器)"]
    LIBS -->|"只读扫描 .olean（无 lake build）"| GEN
    GEN -->|"导出契约"| SIDECARS
    SIDECARS -->|"接收契约"| GEN
    SIDECARS -->|"导入契约"| LAB
    LAB -->|"导出契约"| SIDECARS
```

`chemlib` 与 `FormalChem` 双预编译 `.olean` 库均仅以只读方式扫描与消费，不调用 `lake build`。`FormalChemGen` 与 `FormalChemLab` 之间没有 Python 导入耦合，所有跨仓交互均通过按内容寻址、按显式 schema 校验的 `@2` 不可变 JSON 契约文件与进程隔离 CLI 完成。

## 文档导航

| 目标 | 文档 |
| --- | --- |
| 了解 `v3.0.0` 架构、L1–L4 验证与契约（主参考） | [docs/architecture_v3.0.md](docs/architecture_v3.0.md) |
| 学习零 Python 工作流（教程） | [docs/quickstart_custom_system.md](docs/quickstart_custom_system.md) |
| 研读端到端领域案例（示例） | [docs/worked_cases.md](docs/worked_cases.md) |
| 了解 `v2.0.0` 核心分层与模块边界（参考） | [docs/architecture_v2.0.md](docs/architecture_v2.0.md) |
| 浏览完整文档中心 | [docs/README.md](docs/README.md) |
| 查看已完成与规划中的能力 | [roadmap/README.md](roadmap/README.md) |
| 查阅治理与仓库归属边界 | [GOVERNANCE.md](GOVERNANCE.md) |
| 了解决策层级与贡献规范 | [DECISION_MAKING.md](DECISION_MAKING.md)、[CONTRIBUTING.md](CONTRIBUTING.md) |
| 查阅 AI 辅助验证政策与评审清单 | [AI-POLICY.md](AI-POLICY.md)、[review/rubrics/README.md](review/rubrics/README.md) |

## 可选：完整 Lean `v4.36.0` 认证与基准测试

完整认证需要预编译的 `chemlib` 检出目录（进行 `v3.0.0` 双库检查另需预编译的 `FormalChem`），以及位于 `PATH` 中的 Lean `v4.36.0`。解析顺序为：`--formalchem-root`、`CHEMLIB_ROOT`、`FORMALCHEM_ROOT`、同级目录 `../chemlib`，或同级目录 `../FormalChem`。

```bash
export CHEMLIB_ROOT=/path/to/chemlib
formalchemgen doctor
formalchemgen run my_cell --out outputs/my_cell
```

去掉 `--skip-lean` 后，引擎会编译生成的 `<Prefix>Statement.lean` 与 `<Prefix>Proof.lean` 模块，使用 `Lean.Util.CollectAxioms` 审计公理，并在全部证据门槛通过后允许进入 `certified_recommendation` 路径。导出的 `FormalChemLab` 契约文件可用 `formalchemgen validate-lab-contract <path>` 校验。

可运行以下 v2 确定性基准脚本：

```bash
python benchmarks/v2_usability_benchmark.py
python benchmarks/v2_core_benchmark.py
python benchmarks/v2_co2rr_benchmark.py
python benchmarks/v2_thermal_meoh_benchmark.py
```

`v2_usability_benchmark.py` 不依赖 Lean（附加 `--with-lean` 可同时认证全部三个起步模板）；其余三个脚本验证 Lean 证书，并在检测到 `FormalChemLab` Python 解释器时（`FORMALCHEMLAB_PYTHON`、`FORMALCHEMLAB_ROOT` 或同级 `../FormalChemLab/.venv/bin/python`）执行进程隔离的 `FormalChemLab` 往返校验（缺失时标注 `not_run`）。`demo-*` 命令的 `--live-openalex` 选项执行可选的在线文献查询；本仓库不内置其响应结果。

### `v3.0.0` 已核实基准与双仓端到端实测

`benchmarks/v3_bench/` 下的全部基准与联调均在离线确定性环境下实测完成（全程 `lab_measured = 0`，未调用在线 LLM API，未执行真实湿实验）：

| 基准项 | 测试范围与预算 | 已核实结果 |
| --- | --- | --- |
| 冻结留出集校验（L1+L2） | 60 例（30 合法 + 30 扰动，5 类 × 3 档） | `FAR = 0% (0/30)`，`FRR = 0% (0/30)`，`30/30` 扰动全拦截，与独立参考校验器 `0/60` 分歧 |
| A/B/C 同预算对照（无种子） | `max_candidates=64, max_rounds=3`，三任务（`her` / `co2rr_pulsed` / `thermal_meoh`） | 主裁决 **`select A`**：路线 A 命中 `3/3`、`4/4`、`4/4`；路线 B 命中 `2/3`、`1/4`、`2/4`；路线 C 无种子下为 `0` |
| A/B/C 同预算对照（公开探针） | 允许路线 C 编辑公开探针，三任务同预算 | 裁决 **`static_routing`**：`her -> A`、`co2rr_pulsed -> C`、`thermal_meoh -> C` |
| 定向种子修复专项 | `hallubench_repair`（4 个生成名额） | 路线 C 直接修复 `4/4` 例（路线 A/B 无种子修复接口） |
| 多机理 Maximin OED | 6 个标准测试场景 | `6/6` 场景与独立参考完全一致（三机理 `greedy D = 0` vs `maximin D = 3/2`；CO₂RR `2473/52250`；MeOH `402364/13457375`） |
| Lean `v4.36.0` `-j1` 审计 | 留出集分层抽样 + 各路线首个通过候选 | 留出集抽样 `5/6` 通过（守恒扰动按预期编译失败）；各路线首个通过候选 `12/12` 通过；仅标准三公理（范围限定为整网化学计量守恒与首反应正配平） |

双公开基准零耦合 6 阶段端到端联调（`benchmarks/v3_bench/run_bilateral_e2e.py`）通过子进程调用 `FormalChemLab` CLI 执行，实测摘要如下：

| 联调基准体系 | 耦合与契约一致性 | 统计/硬界区分与安全门控 | 确定性与证据边界 |
| --- | --- | --- | --- |
| 脉冲 CO₂RR（`electrochem_cell`）与固定床甲醇（`reactor_thermal`） | 6 阶段全通；0 跨仓 Python 导入；双仓 `canonical_vectors.json` 黄金向量逐字节一致 | 生产默认拒收合成夹具；统计区间仅报 `inconsistent_at_coverage`，硬界触发 `falsified_hard_bound` 与反馈消费 | 8,574 字节输出双跑逐字节一致；`lab_measured = 0`，`private_custody_verified = false` |

## 仓库结构

```text
formalchemgen/         核心包（共 57 个模块：v2 5 个无环分层 17 模块 + v3/ 40 模块）
schemas/v3/            v3 五套版本化 JSON Schema 与跨仓黄金测试向量 canonical_vectors.json
examples/              工作案例：Li-NRR、脉冲 CO2RR、热催化甲醇
benchmarks/            确定性验证套件（v2 无 Lean/Lean 认证脚本，以及 v3_bench/ 与双仓端到端联调）
docs/                  文档中心、指南、v2/v3 架构记录与报告截图
roadmap/               主题能力路线图
```

## 适用范围与许可

- **形式化验证范围**：FormalChemGen 认证的是相对于已声明模型假设的逻辑一致性以及精确有理数定理陈述；v3 的 L4 Lean `v4.36.0` 证明范围限定为整网化学计量守恒与首反应正配平（仅使用标准三公理），不对 Python 侧 SIVIA 或数值仿真实现做形式化验证。
- **离线与湿实验边界**：本仓库内置数据与 v3 全部基准均在 `lab_measured = 0` 的离线确定性环境下运行（路线 C 使用离线确定性 `RuleGuidedRepairClient`，未调用在线 LLM API，未执行真实湿实验）。仅含文献或仿真数据的输入不能替代本地湿实验验证，系统在 `lab_measured = 0` 下结构上永不输出 `verified_wet_lab` 或 `certified_recommendation`，联调产物明确标注 `private_custody_verified = false` 且生产默认拒收合成夹具。
- **人工审批边界**：多机理 Maximin OED 输出硬锁定 `advisory_only=true`、`can_auto_dispatch=false`、`requires_human_approval=true`，不向实验硬件自动下发执行指令。

本项目基于 [Apache License 2.0](LICENSE) 发布。
