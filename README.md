# FormalChemGen

**FormalChemGen** is an exact rational engine for **Set-Membership Parameter Inversion**, **Z3-Constrained Robust Operating-Window Optimization**, **Discriminating Optimal Experimental Design (OED)**, and **Lean 4 (`v4.36.0`) Mathematical Certification** of mechanistic chemical systems. It is built on [**FormalChem/chemlib**](https://github.com/FormalChem/chemlib) (consumed strictly read-only) and interoperates with **`FormalChemLab`** exclusively through immutable, content-addressed JSON contracts.

> **Status (`v2.0.0` — Set-Membership Inference, Robust Optimization & Discriminating OED):** `v2.0.0` is a major architectural shift from the `v1.x` catalog-grafting / evolutionary discovery line (the complete `v1.2.0` codebase remains preserved on `main` history and tags). Rather than recombining partial rate-law fragments across papers, `FormalChemGen v2.0.0` takes a complete mechanistic system model (cathode, anode, electrolyte, stoichiometry, hardware bounds, and wide physical parameter priors), inverts real experimental measurements via exact rational SIVIA with monotone/HC4 contraction, certifies worst-case strictly dominating operating windows and guaranteed failure controls, designs maximally discriminating OED experiments, compiles machine-checked Lean `v4.36.0` certificates (`CollectAxioms` standard 3 axioms, zero `sorry`, zero linter warnings), and reconciles protocols against `FormalChemLab`. The core package spans **5 acyclic layers and 14 modules (2,167 lines)**.

---

## Core Capabilities (`v2.0.0`)

- **Complete Single-System Mechanistic Models (`model.py`):** Exact `Fraction` and `RatInterval` declarations of species, reactions, wide parameter priors, operating variables, linear hardware/barrier constraints, nonlinear safety bounds (`SafetySpec`), and observables. Supports exact **monotone-endpoint interval enclosure** (eliminating interval dependency overestimation whenever partial-derivative signs are known) alongside optional inclusion-preserving HC4 contractors.
- **Z3 `QF_LRA` Hard-Constraint Screening (`constraints.py`):** Exact rational checking of operating bounds, linear hardware/transmembrane barriers, and linear outer relaxations over parameter boxes, returning subset-minimal `unsat_core` witnesses. Enforces strict soundness division: Z3 `unsat` is a sound pruning certificate, while Z3 `sat` never certifies nonlinear feasibility without subsequent interval verification across the entire outer parameter cover.
- **Exact Set-Membership Inversion & Strict 3-State Falsification (`inversion.py`):** Breadth-first exact rational SIVIA (`invert_parameters`) with fixed-point contraction, constant output-side model discrepancy (`discrepancy_delta`), and explicit out-of-sample holdout validation (`validate_out_of_sample`). Reports exact three-state semantics:
  - `feasible` (`inner` non-empty),
  - `indeterminate` (`inner` empty, `boundary` non-empty within budget),
  - `falsified` (only when both `inner` and `boundary` are empty, explicitly identifying the falsified triple `(model_structure, discrepancy_delta, prior_box)`).
- **Robust Operating-Window Optimization, Failure Controls & OED (`optimize.py`):** Evaluates candidate operating points over the entire outer cover (`inner ∪ boundary`), certifying:
  1. **Strictly dominating candidates** whose worst-case objective strictly exceeds the baseline's best-case objective (`J_worst(u) > J_best(u_baseline)`) while satisfying Z3 linear bounds and all nonlinear `SafetySpec` bounds on every leaf box;
  2. **Guaranteed kinetic failure controls** (hardware-admissible operating points whose upper bound falls strictly below a failure threshold across the entire outer cover) alongside **hardware/safety-rejected controls**;
  3. **Maximally discriminating OED points** (`design_discriminating_experiment`) that maximize exact certified interval separation `gap(Y_A(u), Y_B(u))` across jointly admissible conditions for two competing mechanistic hypotheses.
- **Lean `v4.36.0` Rational Certification (`cert.py`, `lean_backend.py`):** Synthesizes separated `Statement.lean` and `Proof.lean` modules plus a SHA-256-locked `certificate_manifest.json`, compiles against read-only prebuilt `chemlib` `.olean` artifacts, verifies `Chemlib.Foundations.Stoichiometry.ElementBalanced` alongside exact rational theorems for hardware bounds, robust dominance, failure controls, and OED separation, audits every local declaration with `Lean.Util.CollectAxioms` (allowing only `propext`, `Classical.choice`, `Quot.sound`), and enforces zero warnings under `-Dweak.linter.mathlibStandardSet=true`.
- **Zero-Coupling `FormalChemLab` JSON Contracts (`lab_bridge.py`):** Exports and validates the full 16-key `system_ref@2` sidecar (with `material_ids`, `compartments`, multi-term `barrier_requirements`, `assumption_discharge`, and `claim_scope`), `parameter_interval@1`, `observable_observation@1`, `model_discrepancy_cert@1`, `discrimination_task@1`, `discrimination_result@1`, and ingests `FormalChemLab`'s `discovery_feedback@2` including `incompatibility_evidence` keyed by `pair_id`.

---

## Architecture & Ecosystem Layering

FormalChemGen maintains a strict zero-overlap separation across the FormalChem ecosystem (pinned to Lean `v4.36.0`; see [docs/architecture_v2.0.md](docs/architecture_v2.0.md), [GOVERNANCE.md](GOVERNANCE.md), and [DECISION_MAKING.md](DECISION_MAKING.md)):

- **[`FormalChem/chemlib`](https://github.com/FormalChem/chemlib) (Lean 4 Core Mathematical Chemistry Library):** Owns reusable Lean 4 formalizations (`Foundations.Stoichiometry`, `Foundations.Units`, and 16 chemical subdomains) with zero Python or SMT dependencies. Consumed strictly **read-only** via prebuilt `.olean` files without invoking `lake`.
- **[`FormalChem/FormalChem`](https://github.com/FormalChem/FormalChem) (Paper Formalizations):** Hosts paper-specific Lean 4 proofs built on `chemlib`.
- **`FormalChemGen` (`v2.0.0`, this repository):** Exact rational set-membership inversion, Z3/interval robust optimization, discriminating OED, and Lean `v4.36.0` certification.
- **`FormalChemLab` (Experimental Data, Protocol Safety & Counter-Evidence Companion):** Interoperates strictly through immutable content-addressed JSON sidecars (`system_ref@2`, `discovery_feedback@2`, `model_discrepancy_cert@1`, `discrimination_task@1`, etc.) with zero runtime import coupling.

```text
Layer 4 — Workflow Facade & CLI
  workflow.py · cli.py · __main__.py · __init__.py
       │
Layer 3 — Lean 4 Certification & FormalChemLab JSON Bridge
  cert.py · lab_bridge.py
       │
Layer 2 — Set-Membership Inversion, Robust Optimization & OED
  inversion.py · optimize.py
       │
Layer 1 — Mechanistic Model & Z3 QF_LRA Hard Constraints
  model.py · constraints.py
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

### 2. Verify the Environment

```bash
formalchemgen doctor
```

Prints a JSON record confirming the Lean `v4.36.0` toolchain, core `Chemlib.olean` SHA-256 digest, and `Foundations.Stoichiometry.olean` SHA-256 digest.

### 3. Run the Deterministic Core Benchmark

```bash
python benchmarks/v2_core_benchmark.py
```

Verifies exact monotone enclosure vs naive interval overestimation, SIVIA + HC4 contraction and soundness, strict three-state falsification (`feasible` / `indeterminate` / `falsified`), Z3 minimal `unsat_core` + nonlinear `SafetySpec` interval rejection, robust dominance, kinetic and hardware failure controls, OED separation, real Lean `v4.36.0` compilation with 3-axiom audit and tamper rejection, and process-isolated `FormalChemLab` JSON round-trip (when a sibling `FormalChemLab/.venv/bin/python` or `FORMALCHEMLAB_PYTHON` is present).

### 4. Run the *Nature* 2024 Li-NRR End-to-End Case

```bash
# Offline deterministic mode (uses bundled synthetic fixture for pair counter-evidence):
formalchemgen demo-nature2024 --out outputs/nature2024-v2

# Live OpenAlex mode (queries api.openalex.org via FormalChemLab's pair_evidence.py):
formalchemgen demo-nature2024 --live-openalex --out outputs/nature2024-v2

# Validate any exported Lab contract file:
formalchemgen validate-lab-contract outputs/nature2024-v2/system_ref.json
```

---

## Worked Case: Li et al., *Nature* 2024 Continuous-Flow Li-NRR

[`examples/nature2024_li_nrr_v2/run_case.py`](examples/nature2024_li_nrr_v2/run_case.py) models the complete `1 M LiBF4 / DG + 25 cm² 316 SSC GDE (30 µm pores) + PtAu/SSC HOR` continuous-flow reactor from Li, S. et al., *"Long-term continuous ammonia electrosynthesis"*, *Nature* 629, 92–97 (2024) ([`10.1038/s41586-024-07276-5`](https://doi.org/10.1038/s41586-024-07276-5)):

- **Exact Stoichiometry (Lean-certified):** Five balanced elementary reactions (`Li+ + e- -> Li`, `6 Li + N2 -> 2 Li3N`, `Li3N + 3 EtOH -> NH3 + 3 LiOEt`, `H2 -> 2 H+ + 2 e-`, `LiOEt + H+ -> Li+ + EtOH`) verified with `Chemlib.Foundations.Stoichiometry.ElementBalanced`.
- **Set-Membership Inversion (`2,048` leaves):** Starting from wide 4D parameter priors (`theta_conv ∈ [1, 20]`, `theta_her ∈ [1/50, 2]`, `theta_w ∈ [0, 12]`, `theta_V0 ∈ [2.6, 3.8] V`) and constant output-side discrepancy (`FE: ±0.03`, `V_cell: ±0.25 V`), SIVIA + HC4 contraction prunes **99.8376%** of the prior box (`192` inner boxes, `1,856` boundary boxes).
- **Out-of-Sample Holdout Validation (Necessary-Only Falsification Checks):**
  Holdout `consistent` checks are necessary-only (meaning an observation is not falsified by the outer cover, not a positive proof of model validity):
  - `300 h` steady-state FE (`63–65%` observed) intersects the predicted outer interval (`52.57%–76.91%`, not falsified).
  - High-current `-60 mA/cm²` cell voltage (`4.2–4.4 V` observed) intersects the predicted outer interval (`4.237–5.437 V`, not falsified).
  - High-current `-60 mA/cm²` FE (`58–66%` observed) is **inconsistent (falsified under the bare-SSC model)**: an analytical upper bound derived from the two short-term training points yields a maximum FE ceiling of **56.37%** (including the `±0.03` discrepancy bound), strictly below the `58%` lower bound. Consistent with this regime mismatch, Li et al. (*Nature* 2024, Methods, *"Electrochemical experiments in a continuous-flow reactor"*) report that the `-60 mA/cm²` run replaced bare `316 SSC` with high-surface-area structured `Cu/SSC` (`1–3 µm` particles) inside a `1 mm` central electrolyte chamber—outside the fixed-cathode assumption of the bare-SSC model.
- **Robust Operating-Window Optimization & Failure Controls:**
  - Model-only robust search certifies **6** strictly dominating pulse windows over the short-term `-6 mA/cm²` baseline (`baseline_best = 2.0275 nmol·s⁻¹·cm⁻²`), led by `L_gap = 1 mm, j_on = 30 mA/cm², t_on = 2 s, t_rest = 32 s, c_EtOH = 86 mM` (`r_NH3_worst = 3.4842 nmol·s⁻¹·cm⁻²`, `FE_worst = 57.15%`, `V_cell_hi = 4.490 V ≤ 4.5 V`).
  - Even with full worst-case `FE` and `V_cell` discrepancy intervals folded in, `L_gap = 1 mm, j_on = 18 mA/cm², t_on = 2 s, t_rest = 32 s, c_EtOH = 86 mM` still strictly dominates (`r_NH3_worst = 2.1104 > baseline_best = 2.1064 nmol·s⁻¹·cm⁻²`, `FE_worst = 57.69%`, `V_cell_hi = 4.460 V ≤ 4.5 V`).
  - Outputs **3** hardware-admissible kinetic failure controls (`FE_hi < 40%`) and **15** hardware/safety-rejected controls (Z3 `unsat_core` for `|p_gas - p_liq| > 1/25 bar` and `c_H2O > 16.1 mM`, plus interval `V_cell > 4.5 V` rejections).
- **Discriminating OED & Lean `v4.36.0` Certification:** Identifies an admissible high-ethanol pulse point (`L_gap = 1 mm, j_on = 30 mA/cm², t_on = 1 s, t_rest = 20 s, c_EtOH = 172 mM`) separating the HER-dominated and clearance-limited parameter hypotheses by an exact **8.626 percentage-point** FE gap. All **5** theorems compile in Lean `v4.36.0` with `0` linter warnings and only `[Classical.choice, Quot.sound, propext]`.
- **`FormalChemLab` Reconciliation & Counter-Evidence Bridge:** Reconciles the `LiBF4/DG/PtAu_HOR/SSC` system reference against `FormalChemLab`'s protocol compiler (recording `claim_scope = "partial_model_only"` honestly while model assumptions remain open) and exercises a counterfactual `LiNTf2` salt substitution over process-isolated JSON interchange. In default offline mode, `run_case.py` uses a bundled synthetic fixture (`doi: 10.0000/simulated-benchmark`, `promote_falsified=True`) to verify deterministic `discovery_feedback@2` blocking (`has_blocking_falsification = true`, `falsified_pairs = ["LiNTf2::PtAu_HOR"]`). Passing `--live-openalex` queries `api.openalex.org` live via `FormalChemLab`'s `pair_evidence.py` (`promote_falsified=False` by default, emitting `evidence_gap` on hits or `not_checked` when unmatched, never auto-promoting to `falsified_at_conditions`) to search for scholarly counter-evidence on `LiNTf2::PtAu_HOR` (live network responses are not bundled in this repository and depend on OpenAlex availability).

> **Scope Notice:** In the bundled *Nature* 2024 example, the phenomenological water exponent (`WATER_POWER = 12`) was chosen after checking the 300 h data point, and several brackets/conditions are explicitly marked `assumed` in `assumption_discharge`. Consequently, the exported `system_ref@2` carries `claim_scope = "partial_model_only"` rather than `candidate_for_lab_protocol_review`. Lean certifies the stoichiometric balance and exact rational theorem statements emitted by Python, not the Python SIVIA implementation itself.

---

## Governance, Review & Historical Releases

- Architecture specification: [docs/architecture_v2.0.md](docs/architecture_v2.0.md) (historical specs preserved in `docs/architecture_v0.{1,2,3}.md`, `v1.0.md`, `v1.1.md`)
- Governance & module stability tiers: [GOVERNANCE.md](GOVERNANCE.md)
- Decision controls & AI policy: [DECISION_MAKING.md](DECISION_MAKING.md), [AI-POLICY.md](AI-POLICY.md)
- Review rubrics: [review/rubrics/README.md](review/rubrics/README.md)
- License: Apache-2.0 ([LICENSE](LICENSE))
