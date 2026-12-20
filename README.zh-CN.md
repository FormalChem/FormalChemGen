# FormalChemGen

[English](README.md) | 简体中文

[![CI](https://github.com/FormalChem/FormalChemGen/actions/workflows/ci.yml/badge.svg)](https://github.com/FormalChem/FormalChemGen/actions/workflows/ci.yml)
[![Python](https://img.shields.io/badge/Python-3.11%2B-blue)](pyproject.toml)
[![Lean 4](https://img.shields.io/badge/Lean-4%20v4.36.0-purple)](docs/architecture_v2.0.md)
[![License](https://img.shields.io/badge/License-Apache--2.0-green)](LICENSE)

**FormalChemGen** 是面向机理化学体系的精确有理数计算引擎，覆盖集合隶属参数反演（set-membership parameter inversion）、考虑模型偏差传播的鲁棒操作窗口优化、可区分最优实验设计（OED）、离线交互式诊断报告，以及可选的 Lean 4（`v4.36.0`）形式化认证。引擎在反演前审计跨实验条件差异，并通过不可变 JSON 契约与 `FormalChemLab` 交互，两者之间没有运行时耦合。

## 为什么选择 FormalChemGen

- **精确有理数区间，而非浮点估计。** 参数以闭 `Fraction` 区间盒表示；SIVIA 二分、单调端点包络、Z3 `QF_LRA` 约束与 Lean 定理陈述共用同一套精确算术。
- **偏差传播贯穿全部决策。** 声明的输出端偏差界 `δ` 会被传播到安全约束检查、动力学失效对照、`uncoupled` 与同参数 `paired` 支配比较以及 OED 分离度计算中，且不随操作点调参。
- **诚实阻断证据不足的推荐。** 仅含文献数据或证据不完整的运行不会发布正式推荐操作点；引擎会给出有界的本地标定实验计划，并保持 `claim_scope = "partial_model_only"`，直到合格的本地湿实验重复/空白标定数据通过独立留出集验证。
- **可选的 Lean 4 内核证书。** 化学计量守恒与精确有理数不等式可在 Lean `v4.36.0` 中编译验证，仅使用标准三条公理，无 `sorry`，无 linter 警告。

`v2.0.0` 共 5 个无环分层、17 个模块（5,995 行），模块清单见 [docs/architecture_v2.0.md](docs/architecture_v2.0.md)。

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

安装需要 Python 3.11+；`pip install -e .` 同时安装 `z3-solver` 依赖。使用 `--skip-lean` 运行时不需要安装 Lean。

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
    CHEMLIB["FormalChem/chemlib (只读 Lean 4 库, 预编译 .olean)"]
    GEN["FormalChemGen (反演, 鲁棒优化, OED, 报告, Lean 证书)"]
    SIDECARS["不可变 JSON 契约 (system_ref@2, experiment_observation@2, discovery_feedback@2)"]
    LAB["FormalChemLab (实验协议编译器, 护栏, 运行时安全过滤器)"]
    CHEMLIB -->|"预编译 .olean 模块"| GEN
    GEN -->|"导出契约"| SIDECARS
    SIDECARS -->|"接收契约"| GEN
    SIDECARS -->|"导入契约"| LAB
    LAB -->|"导出契约"| SIDECARS
```

`chemlib` 仅以只读方式消费，不调用 `lake`。`FormalChemGen` 与 `FormalChemLab` 之间没有 Python 导入关系，所有交互均通过按内容寻址、按显式 schema 校验的 JSON 契约文件完成。

## 文档导航

| 目标 | 文档 |
| --- | --- |
| 学习零 Python 工作流（教程） | [docs/quickstart_custom_system.md](docs/quickstart_custom_system.md) |
| 研读端到端领域案例（示例） | [docs/worked_cases.md](docs/worked_cases.md) |
| 了解模块边界与契约（参考） | [docs/architecture_v2.0.md](docs/architecture_v2.0.md) |
| 浏览完整文档中心 | [docs/README.md](docs/README.md) |
| 查看已完成与规划中的能力 | [roadmap/README.md](roadmap/README.md) |
| 查阅治理与仓库归属边界 | [GOVERNANCE.md](GOVERNANCE.md) |
| 了解决策层级与贡献规范 | [DECISION_MAKING.md](DECISION_MAKING.md)、[CONTRIBUTING.md](CONTRIBUTING.md) |
| 查阅 AI 辅助验证政策与评审清单 | [AI-POLICY.md](AI-POLICY.md)、[review/rubrics/README.md](review/rubrics/README.md) |

## 可选：完整 Lean `v4.36.0` 认证与基准测试

完整认证需要预编译的 `chemlib` 检出目录，以及位于 `PATH` 中的 Lean `v4.36.0`。解析顺序为：`--formalchem-root`、`CHEMLIB_ROOT`、`FORMALCHEM_ROOT`、同级目录 `../chemlib`，或同级目录 `../FormalChem`。

```bash
export CHEMLIB_ROOT=/path/to/chemlib
formalchemgen doctor
formalchemgen run my_cell --out outputs/my_cell
```

去掉 `--skip-lean` 后，引擎会编译生成的 `<Prefix>Statement.lean` 与 `<Prefix>Proof.lean` 模块，使用 `Lean.Util.CollectAxioms` 审计公理，并在全部证据门槛通过后允许进入 `certified_recommendation` 路径。导出的 `FormalChemLab` 契约文件可用 `formalchemgen validate-lab-contract <path>` 校验。可运行以下确定性基准脚本：

```bash
python benchmarks/v2_usability_benchmark.py
python benchmarks/v2_core_benchmark.py
python benchmarks/v2_co2rr_benchmark.py
python benchmarks/v2_thermal_meoh_benchmark.py
```

`v2_usability_benchmark.py` 不依赖 Lean（附加 `--with-lean` 可同时认证全部三个起步模板）；其余三个脚本验证 Lean 证书，并在检测到 `FormalChemLab` Python 解释器时（`FORMALCHEMLAB_PYTHON`、`FORMALCHEMLAB_ROOT` 或同级 `../FormalChemLab/.venv/bin/python`）执行进程隔离的 `FormalChemLab` 往返校验（缺失时标注 `not_run`）。`demo-*` 命令的 `--live-openalex` 选项执行可选的在线文献查询；本仓库不内置其响应结果。

## 仓库结构

```text
formalchemgen/   核心包（5 个无环分层，17 个模块）
examples/        工作案例：Li-NRR、脉冲 CO2RR、热催化甲醇
benchmarks/      确定性验证套件（无 Lean 与 Lean 认证两类）
docs/            文档中心、指南、架构记录与报告截图
roadmap/         主题能力路线图
```

## 适用范围与许可

FormalChemGen 认证的是相对于已声明模型假设的逻辑一致性以及精确有理数定理陈述；Lean 证书并不形式化验证 Python 侧的 SIVIA 实现，仅含文献数据的输入也不能替代本地湿实验验证。本项目基于 [Apache License 2.0](LICENSE) 发布。
