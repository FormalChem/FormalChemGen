# FormalChemGen

**FormalChemGen** is an exact rational engine for **Set-Membership Parameter Inversion**, **Z3-Constrained Robust Operating-Window Optimization**, **Discriminating Optimal Experimental Design (OED)**, and **Lean 4 (`v4.36.0`) Mathematical Certification** of mechanistic chemical systems. It is built on [**FormalChem/chemlib**](https://github.com/FormalChem/chemlib) (consumed strictly read-only) and interoperates with **`FormalChemLab`** exclusively through immutable, content-addressed JSON contracts.

> **Status (`v2.0.0` — Set-Membership Inference, Condition Auditing, Discrepancy-Propagated Robust Optimization & Lab Calibration Bridge):** `v2.0.0` is a major architectural shift from the `v1.x` catalog-grafting / evolutionary discovery line (the complete `v1.2.0` codebase remains preserved on `main` history). Rather than recombining partial rate-law fragments across papers, `FormalChemGen v2.0.0` audits cross-experiment condition differences before inversion, inverts experimental intervals via exact rational SIVIA with monotone/HC4 contraction, propagates model discrepancy $\delta$ directly into safety bounds, robust dominance, and OED separation, blocks formal recommendations until local replicate/blank-verified data pass independent holdout validation, compiles machine-checked Lean `v4.36.0` certificates (`CollectAxioms` standard 3 axioms, zero `sorry`, zero linter warnings), and exchanges immutable JSON contracts (`system_ref@2`, `experiment_observation@2`, `discovery_feedback@2`, etc.) with `FormalChemLab`. The core package spans **5 acyclic layers and 17 modules (5,943 lines)**, including a zero-Python declarative JSON/CSV workflow (`io_spec.py`), fast `--skip-lean` exploratory mode, and offline interactive HTML/Markdown diagnostic reports (`report.py`).

---

## Core Capabilities (`v2.0.0`)

- **Complete Single-System Mechanistic Models (`model.py`):** Exact `Fraction` and `RatInterval` declarations of species, reactions, wide parameter priors, operating variables, linear hardware/barrier constraints, nonlinear safety bounds (`SafetySpec`), and observables (with optional `discrepancy_propagation` hooks for derived quantities). Supports exact **monotone-endpoint interval enclosure** (eliminating interval dependency overestimation whenever partial-derivative signs are known) alongside optional inclusion-preserving HC4 contractors, plus batch/provenance metadata (`batch_id`, `evidence_tier`, `evidence_strength`, `blank_verified`, `duration_s`, `conditions_meta`) on `Observation`.
- **Condition Comparability Audit & Calibration Planning (`audit.py`):** Compares `conditions_meta` across observations prior to inversion, rejecting mixed inversion whenever an unmodeled condition varies or includes `"unknown"`, flagging shared-batch correlated observations and confounded multi-factor external references, separating in-regime baselines from cross-structure external ceilings, and generating a bounded local calibration plan (`propose_local_calibration_plan`) when formal recommendations are blocked.
- **Z3 `QF_LRA` Hard-Constraint Screening (`constraints.py`):** Exact rational checking of operating bounds, linear hardware/transmembrane barriers, and linear outer relaxations over parameter boxes, returning subset-minimal `unsat_core` witnesses. Enforces strict soundness division: Z3 `unsat` is a sound pruning certificate, while Z3 `sat` never certifies nonlinear feasibility without subsequent interval verification across the entire outer parameter cover.
- **Exact Set-Membership Inversion & Strict 3-State Falsification (`inversion.py`):** Breadth-first exact rational SIVIA (`invert_parameters`) with fixed-point contraction, constant output-side model discrepancy (`discrepancy_delta`), and explicit out-of-sample holdout validation (`validate_out_of_sample`). Reports exact three-state semantics:
  - `feasible` (`inner` non-empty),
  - `indeterminate` (`inner` empty, `boundary` non-empty within budget),
  - `falsified` (only when both `inner` and `boundary` are empty, explicitly identifying the falsified triple `(model_structure, discrepancy_delta, prior_box)`).
- **Discrepancy-Propagated Robust Optimization, Paired Dominance, Failure Controls & OED (`optimize.py`):** Evaluates candidate operating points over the entire outer cover (`inner ∪ boundary`) **with `discrepancy_delta` folded into every safety check, dominance comparison, failure control, and OED separation**:
  1. **Strictly dominating candidates** in either `"uncoupled"` mode (`J_worst(u) > J_best(u_baseline)`) or native `"paired"` mode (`evaluate_paired_gain`, exact-rational branch-and-bound over shared parameter boxes $\theta \in \Theta_\text{outer}$ with independent worst-case discrepancies $\delta_u, \delta_0 \in \Delta$, proving $\hat{y}(\theta, u, \delta_u) - \hat{y}(\theta, u_0, \delta_0) > 0$) while satisfying Z3 linear bounds and all nonlinear `SafetySpec` bounds on every leaf box;
  2. **Guaranteed kinetic failure controls** (hardware-admissible operating points whose discrepancy-adjusted upper bound falls strictly below a failure threshold across the entire outer cover) alongside **hardware/safety-rejected controls**;
  3. **External reference comparisons** contrasting candidates separately against same-structure baselines and cross-structure/long-term external literature ceilings;
  4. **Maximally discriminating OED points** (`design_discriminating_experiment`) that maximize exact discrepancy-adjusted interval separation `gap(Y_A(u), Y_B(u))` across jointly admissible conditions—explicitly returning `discriminating = False` and `recommended_point = None` when no condition separates hypotheses beyond discrepancy.
- **Four-Stage Evidence Qualification (`workflow.py`):** Classifies each run into `literature_only`, `needs_local_calibration`, `local_validation_failed`, or `recommendation_candidate`. Only `recommendation_candidate` (requiring local `wet_lab_local` + `replicate_measured` + `blank_verified` calibration data, an independent holdout pass, and zero unresolved model gaps) releases a formal `recommended_operating_point`; all earlier stages emit `recommended_operating_point = None`, `diagnostic_candidates`, and `next_calibration_experiments`.
- **Lean `v4.36.0` Rational Certification (`cert.py`, `lean_backend.py`):** Synthesizes separated `Statement.lean` and `Proof.lean` modules plus a SHA-256-locked `certificate_manifest.json`, compiles against read-only prebuilt `chemlib` `.olean` artifacts, verifies `Chemlib.Foundations.Stoichiometry.ElementBalanced` alongside exact rational theorems for hardware bounds, uncoupled (`robust_dominance_certified`) or paired (`paired_dominance_certified`) dominance, failure controls, and (when `oed.discriminating`) OED separation, audits every local declaration with `Lean.Util.CollectAxioms` (allowing only `propext`, `Classical.choice`, `Quot.sound`), and enforces zero warnings under `-Dweak.linter.mathlibStandardSet=true`.
- **Zero-Coupling `FormalChemLab` JSON Contracts (`lab_bridge.py`):** Exports, imports, and validates the full 16-key `system_ref@2` sidecar, `experiment_observation@2` (bidirectional local-calibration interchange), `discovery_feedback@2` (including `incompatibility_evidence` keyed by `pair_id`), `parameter_interval@1`, `observable_observation@1`, `model_discrepancy_cert@1`, `discrimination_task@1`, and `discrimination_result@1`.
- **Declarative JSON/CSV Onboarding, Fast `--skip-lean` Mode & Interactive Reports (`io_spec.py`, `report.py`, `cli.py`):** Lets researchers scaffold (`formalchemgen init-project`), edit `model.json` + `observations.csv` + `run_config.json`, and run (`formalchemgen run <dir> --skip-lean`) in seconds with zero Python code or local Lean installation required. Numeric formula literals are tokenized directly to exact `Fraction` (never binary `float`), derived observables propagate `discrepancy_delta` recursively, `--skip-lean` strictly enforces `claim_scope = "partial_model_only"` / `blocked_pending_lean_certification` (never releasing a formal recommendation without Lean), and every CLI run emits a self-contained offline interactive `report.html` (CSP-hardened, filterable/sortable operating-window explorer, SVG interval chart, prior-vs-posterior parameter bars, bench action plan) plus `report.md`. See [docs/quickstart_custom_system.md](docs/quickstart_custom_system.md).

---

## Architecture & Ecosystem Layering

FormalChemGen maintains a strict zero-overlap separation across the FormalChem ecosystem (pinned to Lean `v4.36.0`; see [docs/architecture_v2.0.md](docs/architecture_v2.0.md), [GOVERNANCE.md](GOVERNANCE.md), and [DECISION_MAKING.md](DECISION_MAKING.md)):

- **[`FormalChem/chemlib`](https://github.com/FormalChem/chemlib) (Lean 4 Core Mathematical Chemistry Library):** Owns reusable Lean 4 formalizations (`Foundations.Stoichiometry`, `Foundations.Units`, and 16 chemical subdomains) with zero Python or SMT dependencies. Consumed strictly **read-only** via prebuilt `.olean` files without invoking `lake`.
- **[`FormalChem/FormalChem`](https://github.com/FormalChem/FormalChem) (Paper Formalizations):** Hosts paper-specific Lean 4 proofs built on `chemlib`.
- **`FormalChemGen` (`v2.0.0`, this repository):** Condition auditing, exact rational set-membership inversion, Z3/interval discrepancy-propagated robust optimization, discriminating OED, and Lean `v4.36.0` certification.
- **`FormalChemLab` (Experimental Data, Protocol Safety & Counter-Evidence Companion):** Interoperates strictly through immutable content-addressed JSON sidecars (`system_ref@2`, `experiment_observation@2`, `discovery_feedback@2`, `model_discrepancy_cert@1`, `discrimination_task@1`, etc.) with zero runtime import coupling.

```text
Layer 4 — Workflow Facade, Declarative I/O, Interactive Reports & CLI
  workflow.py · io_spec.py · report.py · cli.py · __main__.py · __init__.py
       │
Layer 3 — Lean 4 Certification & FormalChemLab JSON Bridge
  cert.py · lab_bridge.py
       │
Layer 2 — Set-Membership Inversion, Robust Optimization & OED
  inversion.py · optimize.py
       │
Layer 1 — Mechanistic Model, Condition Audit & Z3 QF_LRA Hard Constraints
  model.py · audit.py · constraints.py
       │
Layer 0 — Exact Foundations & Read-Only Library Discovery
  canonical.py · units.py · intervals.py · lean_backend.py
```

Every internal import flows non-upward across these five layers (downward or acyclic within a layer); the module dependency graph is strictly acyclic.

---

## Quick Start

### 1. Install

```bash
git clone https://github.com/FormalChem/FormalChemGen.git
cd FormalChemGen
python -m venv .venv
source .venv/bin/activate
pip install -e .
```

Point the engine at a prebuilt `chemlib` checkout with Lean `v4.36.0` on `PATH` (resolution order: `--formalchem-root`, `CHEMLIB_ROOT`, `FORMALCHEM_ROOT`, or an adjacent sibling `../chemlib`):

```bash
export CHEMLIB_ROOT=/path/to/chemlib
```

### 2. Try Your Own System in 5 Minutes (Zero Python & No Lean Required)

```bash
# Scaffold a starter project ("minimal" or "thermal_meoh"):
formalchemgen init-project my_catalyst --template thermal_meoh

# Run fast exploratory diagnosis + generate interactive report.html & report.md:
formalchemgen run my_catalyst --skip-lean --out outputs/my_catalyst
# Open outputs/my_catalyst/report.html in any browser (100% offline, zero CDN)
```

For full schema rules, formula syntax, CSV columns, and moving from `--skip-lean` to full Lean `v4.36.0` certification, see [docs/quickstart_custom_system.md](docs/quickstart_custom_system.md).

### 3. Verify the Lean Environment (For Formal Certification)

```bash
formalchemgen doctor
```

Prints a JSON record confirming the Lean `v4.36.0` toolchain, core `Chemlib.olean` SHA-256 digest, and `Foundations.Stoichiometry.olean` SHA-256 digest.

### 4. Run the Deterministic Benchmarks

```bash
# Lean-free usability, formula compiler, CSV/JSON & report verification (< 5s):
python benchmarks/v2_usability_benchmark.py

# Full Lean v4.36.0 + FormalChemLab verification suites:
python benchmarks/v2_core_benchmark.py
python benchmarks/v2_co2rr_benchmark.py
python benchmarks/v2_thermal_meoh_benchmark.py
```

Verifies exact token-level formula compilation, recursive discrepancy propagation, `--skip-lean` trust boundaries, deterministic XSS-escaped interactive HTML/Markdown reports, exact monotone enclosure vs naive interval overestimation, SIVIA + HC4 contraction and soundness, strict three-state falsification (`feasible` / `indeterminate` / `falsified`), Z3 minimal `unsat_core` + discrepancy-propagated nonlinear `SafetySpec` rejection, zero-gap OED rejection, all four evidence qualification stages, unmodeled varying-condition rejection, real Lean `v4.36.0` compilation with 3-axiom audit and tamper rejection, and process-isolated `FormalChemLab` JSON round-trip (`system_ref@2`, `experiment_observation@2`, dynamic candidate protocol reconciliation, and `discovery_feedback@2`) when a sibling `FormalChemLab/.venv/bin/python` or `FORMALCHEMLAB_PYTHON` is present.

### 5. Run the End-to-End Domain Cases (Li-NRR, CO₂RR & Thermal CO₂-to-Methanol)

Every `demo-*` command writes `report.html` and `report.md` into `--out`, accepts `--skip-lean` (fast exploration without Lean), and accepts `--summary` (concise human-readable terminal summary instead of default JSON):

```bash
# Case 1 — Li-NRR (Li et al., Nature 2024):
formalchemgen demo-nature2024 --out outputs/nature2024-v2 --summary
formalchemgen demo-nature2024 --live-openalex --out outputs/nature2024-v2

# Case 2 — CO2RR pulsed anti-salt-precipitation MEA (Xu et al., ACS Energy Lett. 2021):
formalchemgen demo-co2rr2021 --out outputs/co2rr2021 --summary
formalchemgen demo-co2rr2021 --live-openalex --out outputs/co2rr2021

# Case 3 — Non-electrochemical fixed-bed thermal CO2 hydrogenation to methanol (ACS Omega, CMA 400):
formalchemgen demo-meoh2025 --skip-lean --summary --out outputs/meoh2025
formalchemgen demo-meoh2025 --live-openalex --out outputs/meoh2025

# Validate any exported Lab contract file:
formalchemgen validate-lab-contract outputs/nature2024-v2/system_ref.json
```

---

## Worked Case: Li et al., *Nature* 2024 Continuous-Flow Li-NRR

[`examples/nature2024_li_nrr_v2/run_case.py`](examples/nature2024_li_nrr_v2/run_case.py) models the short-term bare-SSC continuous-flow reactor (`1 M LiBF4 / DG + 25 cm² 316 SSC GDE (30 µm pores) + PtAu/SSC HOR`) from Li, S. et al., *"Long-term continuous ammonia electrosynthesis"*, *Nature* 629, 92–97 (2024) ([`10.1038/s41586-024-07276-5`](https://doi.org/10.1038/s41586-024-07276-5)):

- **Exact Stoichiometry (Lean-certified):** Five balanced elementary reactions (`Li+ + e- -> Li`, `6 Li + N2 -> 2 Li3N`, `Li3N + 3 EtOH -> NH3 + 3 LiOEt`, `H2 -> 2 H+ + 2 e-`, `LiOEt + H+ -> Li+ + EtOH`) verified with `Chemlib.Foundations.Stoichiometry.ElementBalanced`.
- **Clean Regime Separation & Set-Membership Inversion (`4,096` leaves):** Using an a priori water exponent (`WATER_POWER = 6`, with zero model-selection leakage from the 300 h dataset), wide 4D priors (`theta_conv ∈ [1, 20]`, `theta_her ∈ [1/50, 2]`, `theta_w ∈ [0, 12]`, `theta_V0 ∈ [2.6, 3.8] V`), and constant output-side discrepancy (`FE: ±0.03`, `V_cell: ±0.25 V`), SIVIA + HC4 contraction prunes **99.5492%** of the prior box (`240` inner boxes, `3,856` boundary boxes, `theta_w ∈ [2.3486, 11.1330]`). Both the `300 h` steady-state run (`9.72 nmol·s⁻¹·cm⁻²`, dynamic late-stage duty cycle `≈ 0.91`) and the `-60 mA/cm²` `Cu/SSC` run (`14.0–15.1 nmol·s⁻¹·cm⁻²`, 29 min, 6 simultaneous changes) are audited and isolated as `external_references` rather than mixed into the static bare-SSC fit.
- **Evidence-Stage Blocking & Local Calibration Plan:** Because training inputs are literature-only (`evidence_stage = "literature_only"`), `run_v2_pipeline` blocks formal recommendations (`recommendation_status = "blocked_pending_local_validation"`, `recommended_operating_point = None`, `claim_scope = "partial_model_only"`) and emits **3** local bench calibration experiments:
  1. A hardware-safe `2 mm` single-factor baseline variant (`6 mA/cm², 60 s / 413 s, 43 mM EtOH`) with calibration check and blank control (the original `4 mm` baseline reaches `4.60 V > 4.5 V` once `δ_V = +0.25 V` is propagated);
  2. A hardware-safe kinetic failure control (`18 mA/cm², 1 mm, 2 s / 1 s, 43 mM EtOH`);
  3. A discrepancy-aware discriminating OED point (`6 mA/cm², 1 mm, 2 s / 32 s, 86 mM EtOH`, exact FE separation **1.353 percentage points** after propagating `±0.03` FE discrepancy).
- **Discrepancy-Propagated Diagnostic Window & Honest Ceiling Comparison:** With `discrepancy_delta` enforced inside `optimize.py`, exactly **1** candidate (`18 mA/cm², 1 mm, 2 s / 32 s, 86 mM EtOH`) strictly dominates the historical bare-SSC short-term baseline (`r_NH3_worst = 2.1133 > baseline_best = 2.1101 nmol·s⁻¹·cm⁻²`, `FE_worst = 57.77%`, `V_cell ∈ [3.260, 4.460] V ≤ 4.5 V`), while **28** grid points are rejected by Z3 or `V_cell + δ_V > 4.5 V` (including `30 mA/cm²`, which reaches `4.74 V`). `external_comparisons` explicitly reports that this bare-SSC diagnostic point beats the same-structure short-term baseline (`beats_reference = true`) but falls below both the `300 h` steady-state reference (`9.72 nmol·s⁻¹·cm⁻²`, `beats_reference = false`) and the cross-structure `Cu/SSC -60 mA/cm²` external ceiling (`14.0–15.1 nmol·s⁻¹·cm⁻²`, `beats_reference = false`, where the bare-SSC model proves an analytical FE ceiling of `57.94% < 58%` observed—consistent with Li et al., *Nature* 2024 Methods reporting a switch from bare `316 SSC` to `1–3 µm` `Cu/SSC` in a `1 mm` central electrolyte chamber).
- **Lean `v4.36.0` Certification & `FormalChemLab` Round-Trip:** All **5** theorems compile in Lean `v4.36.0` with `0` linter warnings and only `[Classical.choice, Quot.sound, propext]`. Across process-isolated JSON interchange with `FormalChemLab`, the 3 simulated calibration records (`provenance_tier = "simulated_benchmark"`) validate against `experiment_observation@2` and round-trip losslessly; `reconcile_system_ref_with_protocol` checks a dynamically compiled protocol matching the `18 mA/cm²` diagnostic candidate (`current_density_A_cm2 = 9/500`, `t_on = 2 s`, `V_cell = [701/215, 959/215] V`); and the counterfactual `LiNTf2::PtAu_HOR` check verifies deterministic blocking in offline mode (`doi: 10.0000/simulated-benchmark`, `promote_falsified=True`) or queries `api.openalex.org` live under `--live-openalex` (`promote_falsified=False`, emitting `evidence_gap` on hits or `not_checked` when unmatched; live responses are not bundled in this repository).

> **Scope Notice:** In the bundled *Nature* 2024 example, literature inputs remain `assumed` brackets and the calibration round-trip uses `simulated_benchmark` records rather than wet-lab measurements; consequently `recommendation_status` remains `blocked_pending_local_validation` and `claim_scope` remains `partial_model_only`. Lean certifies the stoichiometric balance and exact rational theorem statements emitted by Python, not the Python SIVIA implementation itself.

---

## Second Worked Case: Xu et al., *ACS Energy Lett.* 2021 Pulsed CO₂RR MEA

[`examples/xu2021_co2rr_v2/run_case.py`](examples/xu2021_co2rr_v2/run_case.py) (`benchmarks/v2_co2rr_benchmark.py`) tests domain generality across a non-monotone volcano selectivity curve and salt-precipitation safety wall using Xu, Y. et al., *"Self-Cleaning CO₂ Reduction Systems: Unsteady Electrochemical Forcing Enables Stability"*, *ACS Energy Lett.* 6, 809–815 (2021) ([`10.1021/acsenergylett.0c02401`](https://doi.org/10.1021/acsenergylett.0c02401), `Cu-PTFE + 0.1 M KHCO3 + Sustainion 37 AEM + IrO2/Ti`), alongside external ceilings from Huang et al., *Science* 2021 ([`10.1126/science.abg6582`](https://doi.org/10.1126/science.abg6582)) and She et al., *Nature Energy* 2024 ([`10.1038/s41560-023-01415-4`](https://doi.org/10.1038/s41560-023-01415-4)):

- **Exact CO₂RR Stoichiometry (Lean-certified):** Five balanced reactions (`2 CO2 + 8 H2O + 12 e- -> C2H4 + 12 OH-`, `CO2 + H2O + 2 e- -> CO + 2 OH-`, `2 H2O + 2 e- -> H2 + 2 OH-`, `CO2 + 2 OH- -> CO3_2- + H2O`, `4 OH- -> O2 + 2 H2O + 4 e-`) compiled with `Chemlib.Foundations.Stoichiometry.ElementBalanced` (`5/5` theorems, standard 3 axioms, `0` linter warnings, tamper rejected).
- **Non-Monotone Volcano Inversion & 3 Held-Out Same-Electrode Literature Rows (`4,096` leaves):** Inverting Table S2 replicate spreads at `3.40 V`, `3.80 V`, and `4.20 V` (full-cell voltage magnitudes) plus the `60 s / 30 s` COMSOL carbonate anchor prunes **99.2714%** of the 4D prior (`696` inner boxes, `3,400` boundary boxes). All three held-out same-electrode literature rows pass necessary-only consistency checks (`3.6 V` FE predicted `22.96%–46.98%` vs `37.1 ± 3.7%`; `4.0 V` FE predicted `27.34%–54.52%` vs `43.0 ± 7.2%`; `60 s / 20 s` peak carbonate predicted `3.4–6.8 M` vs `~6.0 M`).
- **Uncoupled vs. Native Same-θ Paired Dominance & Failure Controls:** Because Table S2 replicate spread (`±5.5%` at `3.80 V`) is wider than the single-regime duty gain, uncoupled interval comparison yields `0` winners on `j_C2H4_avg`, while native `dominance_mode = "paired"` (`evaluate_paired_gain`, shared $\theta$, independent worst-case $\delta$, `paired_refinement_budget = 2048`) proves a strict positive partial-current gain of **`[0.1338, 22.3504] mA/cm²`** (`[301/2250, 100577/4500] mA/cm²`, certified in Lean as `paired_dominance_certified`) at `3.8 V, 70 s / 20 s` under the `8.03 M` K₂CO₃ solubility wall (`[4.05, 7.85] M ≤ 8.03 M`, whereas `90 s / 25 s` breaches at `8.06 M`), alongside **18** kinetic selectivity failures, **68** salt-precipitation violations, **1** Z3 transmembrane pressure violation, and an OED separation of **4.933 percentage points** (`4.2 V, 30 s / 15 s`). Mixing `Ag_carbon` into `Cu_PTFE` is flagged by `audit_experiment_conditions` and rejected by `run_v2_pipeline`, and swapping the anolyte feed from `KHCO3` to `NaHCO3`—lowering the precipitating carbonate solubility ceiling from `K₂CO₃` (`8.03 M`) to `Na₂CO₃` (`2.90 M`, Table S1)—rejects the `60 s / 30 s` baseline.
- **External Ceilings & `FormalChemLab` Dual-Potential Pulse Round-Trip:** Stays honestly blocked at `evidence_stage = "literature_only"` / `claim_scope = "partial_model_only"` with `beats_reference = false` against Huang 2021 (`372 mA/cm²`) and She 2024 (`129 mA/cm²`; separate 6-cell stack `>1,000 h`). Round-trips 3 `simulated_benchmark` `experiment_observation@2` records, compiles a native potentiostatic `pulsed_chronoamperometry` protocol (`3.8 V / 70 s` + `2.0 V / 20 s`, `cycles = 1`, `horizon_s = 90 s`, `cell_voltage_V` envelope `[2.0, 3.8] V`, `current_density_A_cm2` as measured telemetry; returning explicit `not_run` if an older sibling `FormalChemLab` lacks the primitive), and checks counterfactual `Cu_PTFE::KOH` via offline synthetic fixture or optional `--live-openalex` (not bundled in this repository).

---

## Third Worked Case: Fixed-Bed Thermal Catalytic CO₂ Hydrogenation to Methanol (`CMA 400`)

[`examples/cma2025_thermal_meoh_v2/run_case.py`](examples/cma2025_thermal_meoh_v2/run_case.py) (`benchmarks/v2_thermal_meoh_benchmark.py`) validates complete non-electrochemical generality over fixed-bed thermocatalysis using factual Table 3 data for `CuMn/Al2O3` calcined at `400 °C` (`CMA 400`, `85 bar`, `H2/CO2 = 3.43`, *ACS Omega* [`10.1021/acsomega.5c11195`](https://doi.org/10.1021/acsomega.5c11195), `PMC12902845`), alongside gravimetric external references from `CMA 600` (same Table 3) and Wang et al., *Science Advances* 2017 ([`10.1126/sciadv.1701290`](https://doi.org/10.1126/sciadv.1701290), `13% ZnO-ZrO2` solid solution):

- **Neutral Gas-Phase Stoichiometry (Lean-certified):** Three charge-neutral reactions (`CO2 + 3 H2 -> CH3OH + H2O`, `CO2 + H2 -> CO + H2O`, `CO2 + 4 H2 -> CH4 + 2 H2O`) verified via `Chemlib.Foundations.Stoichiometry.ElementBalanced` (`5/5` theorems, standard 3 axioms, `0` linter warnings, tamper rejected).
- **Converged 4D SIVIA & 4× Space-Velocity Holdout:** Inverting the 4 `GHSV = 28,000 cm³/(g_cat·h)` training measurements (`275 °C` and `300 °C`, `X_CO2` and `S_MeOH`) converges (`31` inner boxes, `473` boundary boxes, **99.9882%** prior pruned). Both held-out `GHSV = 7,000 cm³/(g_cat·h)` (`4×` longer residence time) measurements pass necessary-only consistency checks (`X_CO2` predicted `21.50%–27.46%` vs `23.98%`; `S_MeOH` predicted `34.85%–43.78%` vs `40.22%`).
- **Thermal-Runaway Safety Wall, Dominance & Counterfactuals:** Propagating `X_CO2`, `S_MeOH`, and `±4 K` bed-temperature discrepancies directly into both `STY_MeOH` and `T_bed_peak` (`<= 573 K` Cu-sintering limit), the `543 K (270 °C), 90 bar, 35,000 cm³/(g_cat·h)` diagnostic point strictly dominates the `548 K, 85 bar, 7,000 cm³/(g_cat·h)` baseline even in uncoupled mode (`STY_MeOH >= 0.2585 > 0.2488 g/(g_cat·h)`, `S_MeOH >= 22.02%`, `T_bed_peak <= 569.01 K <= 573 K`, while leafwise no-split paired evaluation yields `7` dominating points and full paired mode with refinement yields `8`), alongside **2** hardware-safe kinetic selectivity failures (`S_MeOH < 20%`), **3** Z3 hardware/thermal-drive barrier rejections, **8** Cu-sintering temperature rejections, an OED separation of **3.618 percentage points** (`528 K, 85 bar, 14,000 cm³/(g_cat·h)`), and `audit_experiment_conditions` rejection of mixing `CMA 600` (`calcination_temp_C = 600`) into `CMA 400`.
- **External Ceilings & `FormalChemLab` Fixed-Bed `reactor_thermal` Round-Trip:** Stays honestly blocked at `evidence_stage = "literature_only"` / `claim_scope = "partial_model_only"` with `beats_reference = false` against `CMA 600` (`0.370 g/(g_cat·h)`) and Wang 2017 `ZnO-ZrO2` (`0.676–0.738 g/(g_cat·h)`, >500 h). Round-trips 3 `simulated_benchmark` `experiment_observation@2` records, compiles a native `@2` `reactor_thermal.compile_fixed_bed_protocol` (`catalyst_reduction -> pressurize_reactor -> fixed_bed_catalysis -> depressurize_and_cool`, `catalyst_material_ids = ["CuMn_Al2O3"]`, symmetric `max_thermal_drive_K = 20 K`; returning explicit `not_run` on older sibling `FormalChemLab`), and checks sulfur-poisoning counterfactual `CuMn_Al2O3::SO2` via offline synthetic fixture or optional `--live-openalex`.

---

## Governance, Review & Historical Releases

- Custom-system onboarding guide: [docs/quickstart_custom_system.md](docs/quickstart_custom_system.md)
- Architecture specification: [docs/architecture_v2.0.md](docs/architecture_v2.0.md) (historical specs preserved in `docs/architecture_v0.{1,2,3}.md`, `v1.0.md`, `v1.1.md`)
- Governance & module stability tiers: [GOVERNANCE.md](GOVERNANCE.md)
- Decision controls & AI policy: [DECISION_MAKING.md](DECISION_MAKING.md), [AI-POLICY.md](AI-POLICY.md)
- Review rubrics: [review/rubrics/README.md](review/rubrics/README.md)
- License: Apache-2.0 ([LICENSE](LICENSE))
