# FormalChemGen

**FormalChemGen** is the companion multi-domain compositional discovery, structured mutation, Lean 4 certificate verification, sandboxed proof-repair, exact rational & Krawczyk interval propagation, and `FormalChemLab` `@1` contract-bridge engine built on top of [**FormalChem / ChemPaperLib**](https://github.com/FormalChem/FormalChem).

> **Status (`v0.4.1` — NH3 Thermal & Electrochemical Synthesis, Krawczyk Rational Enclosures & Governance Facade):** Extends FormalChemGen to **five verified chemical domains**—**HER electrocatalysis** (`her_surface`), **4-step OER electrocatalysis** (`oer_surface`), **catalytic reactor chains** (`catalytic_reactor`), **thermal NH3 synthesis** (`nh3_thermal`), and **electrochemical NH3 synthesis** (`nh3_electro`)—exporting **7 locked Lean `v4.36.0` certificate theorems per family (35 total)** importing **15 prebuilt `ChemPaperLib` modules** read-only (with 3 additional modules reserved in the NH3 whitelist); adds pure-`Fraction` Frumkin, Peng–Robinson fugacity, and 2D Krawczyk surface coverage solvers (`krawczyk_interval.py`), audited NH3 falsification & competing-mechanism OED campaigns, optional Tier B Lean rational disjointness witnesses (`verify_disjointness_lean_witness`), and open governance/roadmap/adversarial-review documentation; and preserves full backward compatibility with all `v0.1`–`v0.3` digests, demos, and benchmarks.

---

## Architecture & Layering Boundary

FormalChemGen maintains a strict zero-overlap separation across the FormalChem ecosystem (pinned to Lean `v4.36.0`; see [GOVERNANCE.md](GOVERNANCE.md) and [DECISION_MAKING.md](DECISION_MAKING.md)):

- **`FormalChem` (`v0.4` `ChemPaperLib` → planned `v0.5` `@FormalChem/chemlib`: `Chemlib` + `ChemlibAlpha`, Pure Lean 4 Foundation):** Owns reusable, kernel-verified chemical foundations—7D SI dimensional algebra (`Foundations.Units`), exact element/site/charge stoichiometry (`Foundations.Stoichiometry`), surface coverage simplices (`SurfaceAndCatalysis.Simplex`), Langmuir/Frumkin/Mars–van Krevelen isotherms (`SurfaceAndCatalysis.{LangmuirIsotherm, FowlerGuggenheim, MarsVanKrevelen}`), Arrhenius kinetics (`Kinetics.ArrheniusLaw`), Butler–Volmer and Nernst electrochemistry (`Electrochemistry.{ButlerVolmer, NernstEquation}`), PFR/$N$-CSTR/Semenov reactor theory (`ChemicalEngineering.Reactors`), and Petri-net / open-network / wiring-diagram composition (`Composition.{PetriNet, PlaceInvariants, TInvariants, OpenNetworks, WiringDiagrams}`)—with zero Python, SMT, or numerical solver dependencies.
- **`FormalChemGen` (`v0.4.1`, Python Discovery, Certification & Interval Engine):** Consumes prebuilt `FormalChem` `.olean` artifacts strictly read-only (never invoking `lake` or writing into `FormalChem`) to compose, mutate, screen, certify, repair proofs for, visualize, simulate, bound with exact rational & Krawczyk intervals, and rank candidate chemical mechanisms.
- **`FormalChemLab` (Experimental Data, Falsification & Safety Companion):** Interoperates strictly via immutable `@1` JSON sidecar contracts (`mechanism_ref@1`, `parameter_interval@1`, `observable_observation@1`, `model_discrepancy_cert@1`, `discrimination_task@1`, `discrimination_result@1`) verified by canonical SHA-256 digests with zero runtime import coupling.

```text
MechanismGraph (frozen dataclasses, exact Fraction params, multiscale metadata; 5 families)
   │
   ├── 1. Z3 QF_LRA Structural & Domain Screen (formalchemgen/screen.py)
   │      • 7D SI port typing, unique node constraint_id, carrier & driver validation
   │      • Exact integer E·S = 0 (elements, disjoint site pools, charge) & surface simplex
   │      • Exact Fraction & calibrated_params bounds, OER Wegscheider balance & QF_LRA
   │
   ├── 2. Lean v4.36.0 35-Theorem Dual-File Certificate & Audit (certificate.py, cert_multidomain.py, cert_nh3.py)
   │      • 7 locked theorems per family (35 total) importing 15 prebuilt ChemPaperLib modules
   │      • Surface-projected PetriNet / PlaceInvariants / TInvariants (H0_surface_projection_reservoir)
   │      • OER OpenNetworks.compose; Reactor WiringDiagrams; NH3 full-species main-cycle & dual-site
   │        LinearIndependent invariants; optional Tier B rational disjointness Lean witness
   │      • Provenance, graph/spec SHA-256 lock, canonical regeneration, isolated `lean` build,
   │        Expr.const type binding, no axiom/opaque decls & exhaustive CollectAxioms audit
   │
   ├── 3. Sandboxed Proof-Repair Loop (formalchemgen/repair.py)
   │      • Pluggable RepairStrategy over locked statement & manifest bytes
   │      • Atomic proof replacement, symlink/tamper rejection & DiagnosticProofRepairer reference
   │
   ├── 4. Exact Rational, Krawczyk & Discrepancy Engine (intervals.py, krawczyk_interval.py, uncertainty.py)
   │      • Pure stdlib Fraction outward-rounded arithmetic & certified exp/log/sqrt (zero float override)
   │      • Explicit parameter_box_width (δ = 0) vs. discrepancy_width_increment (linear / log δ)
   │      • HER bisection; OER Wegscheider elimination; Reactor rational e⁻¹ margin;
   │        NH3 Frumkin, Peng–Robinson cubic fugacity & 2D Krawczyk unique-root enclosures
   │
   ├── 5. Deterministic String Diagrams & SciPy Validation (diagram.py, simulate.py, sim_multidomain.py)
   │      • Canonical JSON + Graphviz DOT + zero-external-dependency pure-Python SVG
   │      • HER 2D Radau, OER 4D Radau + King–Altman, Reactor simplex/Semenov/quad/N-CSTR, NH3 reference checks
   │
   ├── 6. Automated Compositional Discovery & Pareto Ranking (formalchemgen/discover.py)
   │      • SHA-256 deduplication → Z3 pruning → Lean certification (optional cert_dir) → SciPy scoring
   │      • Deterministic lexicographic ordering, exact Pareto front & diagram export
   │
   └── 7. FormalChemLab @1 Bridge & Read-Only Falsification Overlay (formalchemgen/lab_bridge.py)
          • Bidirectional @1 contract & bundle validator (verbatim input_digests on external records)
          • Competing-mechanism OED export (discrimination_task@1 + Gen-produced ensemble sidecar)
          • Read-only EmpiricalDiscoveryOverlay (hard_bound vs. coverage; certificates untouched)
```

See [docs/architecture_v0.3.md](docs/architecture_v0.3.md), [docs/architecture_v0.2.md](docs/architecture_v0.2.md), and [docs/architecture_v0.1.md](docs/architecture_v0.1.md) for historical architecture specifications, and [roadmap/](roadmap/README.md) for active `v0.5` migration and extension tracks.

---

## Supported Chemical Domains (`v0.4.1`)

FormalChemGen `v0.4.1` models five chemical mechanism families over a unified `MechanismGraph` contract, each exporting **7 locked Lean `v4.36.0` theorems (35 total)**:

| Family | Module(s) | Chemical Scope | Reused `ChemPaperLib` Foundations (15 Imported Modules) | `FormalChemGen` Certificate Proofs (7 per Family) |
| --- | --- | --- | --- | --- |
| **`her_surface`** | `her_models.py`, `certificate.py`, `simulate.py` | Reversible Volmer–Heyrovsky–Tafel HER microkinetics (5 species, 3 steps); `Addition`, `Substitution`, `Crossover` | `Units`, `Stoichiometry`, `Simplex`, `ButlerVolmer`, `Composition.{PetriNet, PlaceInvariants, TInvariants}` | $E S = 0$, 7D dims, BV positivity/ratio, inward simplex, quadratic steady-state uniqueness, `her_surface_site_conservation`, `her_surface_cycle_realizable` (dynamic Z3 `surface_cycle_vectors`; rejects zero-cycle donor graphs like `LangmuirTafel`) |
| **`oer_surface`** | `oer_models.py`, `cert_multidomain.py`, `sim_multidomain.py` | 4-step reversible PCET OER cycle (8 species, 4 steps) with Nernst–Arrhenius–BV coupling & Wegscheider balance | `Units`, `Stoichiometry`, `Simplex`, `ButlerVolmer`, `NernstEquation`, `ArrheniusLaw`, `Composition.{PetriNet, PlaceInvariants, TInvariants, OpenNetworks}` | $4\times 8$ $E S = 0$, 7D bridge dims, Nernst–Arrhenius–BV, 4D King–Altman `ClosedSimplex (Fin 4)` uniqueness, equilibrium zero flux, `oer_surface_site_conservation`, `oer_open_network_composition_and_cycle` (parallel conjunction of `OpenNetworks.compose` stoichiometry recovery and `CyclicallyRealizable ![1, 1, 1, 1]`) |
| **`catalytic_reactor`** | `reactor_models.py`, `cert_multidomain.py`, `sim_multidomain.py` | 4-node reactor train: Arrhenius surface kinetics → competitive Langmuir adsorption (A/I) → PFR vs. $N$-CSTR sizing → Semenov thermal safety | `Units`, `Stoichiometry`, `ArrheniusLaw`, `LangmuirIsotherm`, `Reactors`, `Composition.{PetriNet, PlaceInvariants, TInvariants, WiringDiagrams}` | $4\times 6$ $E S = 0$, 7D bridge dims, boundary-extended Arrhenius+Langmuir, `reactorKEff` PFR/$N$-CSTR ordering, 4-regime Semenov, `reactor_surface_site_conservation_and_cycle` (active `![1, 0, 1]` loop), `reactor_wiring_reachability` (fixed `sizingInterface` under `WiringDiagrams.eval_substitute`) |
| **`nh3_thermal`** | `nh3_thermal_models.py`, `cert_nh3.py`, `krawczyk_interval.py`, `sim_multidomain.py` | 8 thermal NH3 synthesis mechanisms (dissociative, H-assisted, distal/alternating associative, MvK direct/distal/pre-reduced transient, electride cage) + `NH3_ParallelCleavage`; Frumkin & Peng–Robinson non-ideal gas | `Units`, `Stoichiometry`, `Simplex`, `ArrheniusLaw`, `FowlerGuggenheim`, `MarsVanKrevelen`, `Composition.{PetriNet, PlaceInvariants, TInvariants}` (16-module NH3 whitelist guard) | `nh3_thermal_element_site_balanced`, `nh3_thermal_port_dimensions_consistent`, `nh3_thermal_arrhenius_fugacity_pos`, `nh3_thermal_frumkin_monotone_and_simplex`, `nh3_thermal_surface_site_conservation` (single or `LinearIndependent` dual site pools), `nh3_thermal_ammonia_main_cycle_realizable` (full-species `N2 + 3 H2 -> 2 NH3`), `nh3_thermal_mechanism_structural_law` |
| **`nh3_electro`** | `nh3_electro_models.py`, `cert_nh3.py`, `krawczyk_interval.py`, `sim_multidomain.py` | 4 electrochemical NH3 mechanisms (aqueous CHE dissociative/associative, Li-SEI bulk metal & underpotential alloy) + `NH3_LiSEI_LiHCompeting` | `Units`, `Stoichiometry`, `Simplex`, `ButlerVolmer`, `NernstEquation`, `Composition.{PetriNet, PlaceInvariants, TInvariants}` (16-module NH3 whitelist guard) | `nh3_electro_element_charge_balanced`, `nh3_electro_port_dimensions_consistent`, `nh3_electro_nernst_bv_pos`, `nh3_electro_simplex_and_fe_range`, `nh3_electro_surface_site_conservation` (single or `LinearIndependent` dual site pools), `nh3_electro_ammonia_main_cycle_realizable` (full-species `N2 + 6 H+ + 6 e- -> 2 NH3` with 6e⁻ accounting), `nh3_electro_mechanism_structural_law` |

### Backward-Compatible `v0.1` HER Worked Example

All `v0.1` HER composition operators remain intact: starting from **`VolmerHeyrovsky`** and **`LangmuirTafel`**, pure port-checked graph operators derive **`VHT`** (`Addition`), **`VH_Asymmetric`** (`Substitution`, $\alpha_V = 7/20$), and **`VT`** (`Crossover`), verified end-to-end by `examples/her_composition/run_her_mvp.py`.

---

## NH3 Synthesis, Krawczyk Interval Enclosures & Audited OED (`v0.4.1`)

- **Pure-`Fraction` Krawczyk & Peng–Robinson Solvers (`krawczyk_interval.py`):**
  - `solve_frumkin` certifies monotone Frumkin adsorption coverage ($\theta_H$) and reaction-order partitions with bounded bit, leaf, depth, and wall-clock budgets (`Budget`).
  - `solve_pr_cubic` and `peng_robinson` certify a unique physical compressibility root ($z = Z - B > 0$), fugacity coefficients $\phi_i$, and cross-elasticities $\partial \ln \phi_i / \partial \ln P_q$ for N2/H2/NH3 mixtures, returning `inconclusive_multiphase` (with empty observables) whenever multiphase or singular roots cannot be ruled out.
  - `solve_surface` partitions the closed $(\theta_H, \theta_N)$ square and applies interval Krawczyk contraction ($K(X) \subset \operatorname{int}(X)$, $\rho < 1$, nonsingular preconditioner $Y$) plus Neumann-series elasticity enclosures, refusing any partial output whenever uniqueness or budget certification fails.
- **Thermal & Electrochemical NH3 Families (`nh3_thermal_models.py`, `nh3_electro_models.py`, `cert_nh3.py`):**
  - Enforces disjoint multi-pool site conservation (`site_pools`) across `single_metal`, `metal_lattice_mvk`, `metal_cage_electride`, `aqueous_che`, `aqueous_dissociative`, `bulk_sei`, and `alloy_sei` layouts, plus NIST Shomate `equilibrium_kp` synthesis-regime guards ($Q / K_p < 1$) and full-species ammonia main-cycle Lean certificates.
  - Provides optional Tier B conditional Lean witnesses (`verify_disjointness_lean_witness`) that kernel-check rational endpoint separation (`B_rational_disjointness_witness`, standard axioms only) while explicitly recording Tier A `python_interval` `cover`/`enclose` external premises.
- **Audited Falsification Matrix & Competing-Mechanism OED (`examples/nh3_falsification/`):**
  - Replays 16 audited literature-excerpt observations across 10 source groups into immutable `@1` records, discrepancy certificates, a falsification scorecard (`certificates_untouched=True`, `checker_backend="python_interval"`, `proof_status="not_run"`), a qualitative 300 atm Peng–Robinson trend check, and 3 competing-mechanism OED bundles (`ru_frumkin_vs_h_assisted`, `mvk_high_precision_gamma`, `mvk_prereduced_transient_nier`).

---

## Multiscale Assumptions, Exact Rational Intervals & `FormalChemLab` Bridge

- **Multiscale Node Metadata & Structural Fingerprinting (`schema.py`):** Every `MechanismNode` declares its `scale_layer` (`electronic_dft`, `elementary_surface`, `microkinetic_network`, or `reactor_continuum`), named `derived_constraints` (`AssumedConstraint`, `H0_*`–`H7_*`), and `calibrated_params` (`CalibratedParameterSpec`). Nominal built-in parameters are labeled `basis="assumed"`. `structural_sha256(graph)` strips operating conditions (`OPERATING_CONDITION_PARAMS`) and continuous kinetic parameter values so topology-equivalent variants share a structural identity.
- **Pure-`Fraction` Interval Arithmetic & Model Discrepancy $\delta$ (`intervals.py`, `uncertainty.py`):** `RatInterval`, `exp_rat_bounds`, `log_rat_bounds`, and `predict_interval` operate strictly in Python `fractions.Fraction` with zero floating-point overrides, decomposing total uncertainty into `parameter_box_width` ($\delta = 0$) and `discrepancy_width_increment` (`linear` or strictly positive `log` space; `observable_residual` or `vector_field_bound`), enforcing OER Wegscheider manifold closure and exact rational $e^{-1}$ Semenov bounds.
- **`FormalChemLab` `@1` Bidirectional Bridge & Read-Only Falsification Overlay (`lab_bridge.py`):** Validates all six core `@1` schemas (`mechanism_ref@1`, `parameter_interval@1`, `observable_observation@1`, `model_discrepancy_cert@1`, `discrimination_task@1`, `discrimination_result@1`), exports the `FormalChemGen`-produced `formalchemgen.competing_mechanism_ensemble@1` sidecar, and builds immutable `EmpiricalDiscoveryOverlay` records (`certificates_untouched=True`) separating `falsified_hard_bound`, `inconsistent_at_coverage`, `claimed_falsified_unverified`, `consistent`, and `not_evaluated`.
- **Automated Discovery & Sandboxed Proof Repair (`discover.py`, `repair.py`):** `run_discovery` and `run_nh3_discovery` execute SHA-256 deduplication, Z3 pruning, optional Lean certification, SciPy scoring, exact Pareto ranking, and SVG/DOT/JSON diagram export. `run_proof_repair_loop` locks statement and manifest bytes in memory and rejects tampering with `STATUS_REPAIR_TAMPER_REJECTED`. The bundled `DiagnosticProofRepairer` is an offline deterministic oracle reference strategy—not a general theorem prover or LLM prover.

---

## Quick Start

### Prerequisites

- **Python** `>= 3.11`
- A local, prebuilt checkout of [**FormalChem/FormalChem**](https://github.com/FormalChem/FormalChem) on Lean `v4.36.0` compiled via `lake build ChemPaperLib` (with `.lake/build/lib/lean/ChemPaperLib.olean` and prebuilt modules for `Composition`, `Electrochemistry`, `Foundations`, `Kinetics`, `SurfaceAndCatalysis`, `ChemicalEngineering`, `OrganicAndInorganic`, and `Thermodynamics`)
- The Lean `v4.36.0` executable available via `elan` (or pointed to explicitly via `LEAN_BIN`)

### Installation

```bash
git clone https://github.com/FormalChem/FormalChemGen.git
cd FormalChemGen
python -m venv .venv
source .venv/bin/activate
pip install -e .
```

### Run the `v0.4.1` NH3 Synthesis Benchmarks & Falsification/OED Replay

Point `FORMALCHEM_ROOT` to your prebuilt `FormalChem` checkout:

```bash
export FORMALCHEM_ROOT=/path/to/FormalChem

# 1. 11-group NH3 core check: v0.3 digest compatibility, 8 thermal + 4 electro graphs,
#    mutations, Frumkin, Peng-Robinson, multiphase, budgets, 2D Krawczyk & OED checks
python benchmarks/v04_nh3_core_check.py

# 2. 15-group end-to-end NH3 benchmark: 7-theorem Lean v4.36.0 certificates,
#    cycle fault rejection, 16 audited observations, read-only falsification feedback,
#    Tier B rational disjointness Lean witness, OED designs & byte-identical export replay
python benchmarks/v04_nh3_synthesis_benchmark.py

# 3. Rebuild the NH3 falsification evidence matrix, scorecard, Tier B witness & OED bundles
#    CLI flags: --output-dir <DIR>, --no-witness
python examples/nh3_falsification/run_nh3_falsification.py --output-dir ./nh3_out
python examples/nh3_falsification/run_nh3_falsification.py --output-dir ./nh3_out --no-witness
```

### Run the Preserved `v0.3`, `v0.2`, and `v0.1` Demos & Benchmarks

```bash
# v0.3 Composition certificates, rational intervals & FormalChemLab @1 bridge demo
# CLI flags: --formalchem-root <PATH>, --output-dir <DIR>, --skip-certificates, --json
python examples/v03_lab_bridge/run_v03_demo.py

# v0.3 14-case deterministic Composition, interval & lab-bridge benchmark
# CLI flags: --formalchem-root <PATH>, --json
python benchmarks/v03_composition_lab_benchmark.py

# v0.2 multi-domain discovery, Pareto front, string diagrams & OER proof-repair demo
# CLI flags: --output-dir <DIR>, --formalchem-root <PATH>, --skip-certificates, --json
python examples/multidomain_discovery/run_v02_discovery.py

# v0.2 12-case multi-domain verification & proof-repair benchmark
# CLI flags: --formalchem-root <PATH>, --json
python benchmarks/v02_multidomain_benchmark.py

# v0.1 4-case HER composition, screening, certification, diagrams & ODE validation demo
# CLI flags: --output-dir <DIR>, --formalchem-root <PATH>, --json
python examples/her_composition/run_her_mvp.py

# v0.1 6-case Z3 / typed-port screening benchmark (CLI flags: --json)
python benchmarks/connection_screen.py

# v0.1 16-case HER fault-injection & proof-rewrite benchmark
# CLI flags: --formalchem-root <PATH>, --json
python benchmarks/mutation_benchmark.py
```

---

## Governance, Roadmaps & Adversarial Review

FormalChemGen operates under an open research governance facade with explicit decision tiers and short-circuit adversarial review checklists:

- **[GOVERNANCE.md](GOVERNANCE.md):** Three-repository zero-overlap boundary (`FormalChem` ↔ `FormalChemGen` ↔ `FormalChemLab`), equal-track public PR workflow, module stability tiers, and semantic versioning / breaking-contract migration rules.
- **[DECISION_MAKING.md](DECISION_MAKING.md):** Tiered approval rules (routine fixes, RFCs, and no-silent-edit hard-boundary changes) integrated directly with [AI-POLICY.md](AI-POLICY.md).
- **[roadmap/](roadmap/README.md):** Thematic roadmaps covering [`Chemlib` `v0.5` dual-root migration](roadmap/chemlib-v05-migration.md), [monoidal diagram rewriting & sparse Farkas proofs](roadmap/monoidal-diagram-rewriting.md), and [multiscale `FormalChemLab` OED integration](roadmap/multiscale-oed-bridge.md).
- **[review/rubrics/](review/rubrics/README.md):** Short-circuit multi-angle adversarial review checklists covering [certificate soundness](review/rubrics/01-certificate-soundness.md), [physical/kinetic fidelity](review/rubrics/02-physical-kinetic-fidelity.md), [exact intervals & discrepancy](review/rubrics/03-interval-and-discrepancy.md), and [public hygiene & reproducibility](review/rubrics/04-public-hygiene-and-reproducibility.md).
- **[CONTRIBUTING.md](CONTRIBUTING.md):** Contributor scope, PR checklist, and rubric entry points.

---

## Verification Boundaries & Trust Model

- **Surface-Projection Assumption (`H0_surface_projection_reservoir`):** Surface-projected `PetriNet` theorems treat non-surface species (gas, aqueous, electron) as external constant-chemical-potential reservoirs; full-species element, site, and charge conservation is proved separately by Theorem 1 (`ElementBalanced`), and NH3 families additionally prove full-species `N2 -> 2 NH3` main-cycle stoichiometry on `fullNet`.
- **OER Theorem 7 (`oer_open_network_composition_and_cycle`) Scope:** Stated explicitly as a **parallel conjunction** of `OpenNetworks.compose` stoichiometry recovery and `TInvariants.CyclicallyRealizable oerSurfaceNet ![1, 1, 1, 1]`. No formal equivalence between `OpenNetworks.Network` and `PetriNet.Net` is claimed.
- **CatalyticReactor Theorem 7 (`reactor_wiring_reachability`) Scope:** Proves only port-reachability preservation across `WiringDiagrams.eval_substitute` for the fixed `sizingInterface` (`k_eff → {tau_pfr, tau_ncstr}`). It does not replace dimensional consistency (Theorem 2) or Semenov thermal safety (Theorem 5).
- **Tier A Python Interval Checker $\neq$ Lean Kernel Proof:** In `export_model_discrepancy_cert`, `checker_backend="python_interval"` defaults to `proof_status="not_run"` and is **forbidden** from claiming `proof_status="verified"` without a Lean checker backend and an existing `.lean` certificate file. Optional Tier B Lean witnesses (`verify_disjointness_lean_witness`) certify rational endpoint separation conditioned on explicit Tier A `python_interval` `cover`/`enclose` premises.
- **Statistical Coverage $\neq$ Hard-Bound Falsification:** Disjointness against statistical coverage intervals (`expanded_uncertainty` / `standard_uncertainty`) is classified as `inconsistent_at_coverage` and is **never** promoted to `falsified_hard_bound`. Only independently re-verified disjointness against a `hard_bound` observation produces `falsified_hard_bound`, and unbacked external claims are isolated as `claimed_falsified_unverified`.
- **Z3 Screen Is Necessary, Not Sufficient:** `linear_relaxation_feasible` checks port typing, exact conservation, exact parameter/calibration bounds, OER Wegscheider balance, and linear `QF_LRA` feasibility—not global nonlinear kinetic validity.
- **Lean Trusted Computing Base & Proof $\neq$ Empirical Truth:** Certificate auditing trusts the pinned Lean `v4.36.0` kernel and prebuilt `FormalChem` baseline recorded in `certificate_manifest.json`. In accordance with [AI-POLICY.md](AI-POLICY.md), Lean proofs establish logical consistency with declared assumptions, whereas empirical consistency is tracked strictly in read-only `EmpiricalDiscoveryOverlay` records without modifying Lean certificates.

---

## Repository Layout

```text
FormalChemGen/
├── README.md
├── LICENSE                                  # Apache-2.0
├── GOVERNANCE.md                            # Ecosystem boundaries, equal-track review & stability tiers
├── DECISION_MAKING.md                       # Tiered approvals & AI-POLICY enforcement
├── AI-POLICY.md                             # Immutable statement & verifier integrity policy
├── CONTRIBUTING.md                          # Contributor workflow & rubric entry points
├── CITATION.cff                             # v0.4.1 citation metadata
├── pyproject.toml                           # Python >=3.11 package metadata (v0.4.1)
├── formalchemgen/
│   ├── __init__.py                          # v0.4.1 top-level schema & lazy PEP 562 exports
│   ├── schema.py                            # Frozen contracts, multiscale metadata, structural_sha256, 35-theorem map
│   ├── her_models.py                        # HER species, baseline spec, VolmerHeyrovsky & LangmuirTafel
│   ├── oer_models.py                        # 4-step OER PCET cycle parent & Wegscheider-preserving variants
│   ├── reactor_models.py                    # 4-node catalytic reactor chain parent & parameter variants
│   ├── nh3_thermal_models.py                # 8 thermal NH3 synthesis models, NIST Shomate Kp & PR/Krawczyk eval
│   ├── nh3_electro_models.py                # 4 aqueous CHE & Li-SEI NH3 models + LiH competing branch
│   ├── screen.py                            # Port typing, E·S = 0, site pools, OER Wegscheider & Z3 QF_LRA
│   ├── mutate.py                            # Pure Addition, Substitution & Crossover graph operators
│   ├── certificate.py                       # Lean v4.36.0 HER generator, surface_cycle_vectors & auditor
│   ├── cert_multidomain.py                  # 7-theorem OER & catalytic reactor Lean statements/proofs
│   ├── cert_nh3.py                          # 7-theorem NH3 thermal/electro certificates & Tier B Lean witness
│   ├── repair.py                            # Sandboxed proof-repair loop & DiagnosticProofRepairer reference
│   ├── intervals.py                         # Pure-Fraction RatInterval & outward-rounded rational exp/log
│   ├── krawczyk_interval.py                 # Pure-Fraction Frumkin, Peng-Robinson & 2D Krawczyk enclosures
│   ├── uncertainty.py                       # Multi-domain exact interval + δ propagation & nominal cross-check
│   ├── lab_bridge.py                        # FormalChemLab @1 bridge, OED ensemble sidecar & falsification overlay
│   ├── diagram.py                           # Deterministic JSON, Graphviz DOT & pure-Python native SVG
│   ├── simulate.py                          # Multi-domain simulation dispatcher, HER 2D Radau & sweeps
│   ├── sim_multidomain.py                   # OER 4D Radau, reactor & NH3 numerical reference validation
│   └── discover.py                          # Multi-domain & NH3 discovery, optional cert_dir & Pareto ranking
├── benchmarks/
│   ├── connection_screen.py                 # v0.1 6-case port & Z3 linear-domain screening benchmark
│   ├── mutation_benchmark.py                # v0.1 16-case HER fault-injection & proof-rewrite benchmark
│   ├── v02_multidomain_benchmark.py         # v0.2 12-case OER, reactor & sandboxed proof-repair benchmark
│   ├── v03_composition_lab_benchmark.py     # v0.3 14-case Composition, interval & FormalChemLab bridge benchmark
│   ├── v04_nh3_core_check.py                # v0.4.1 11-group NH3 graph, Krawczyk, PR & compatibility check
│   └── v04_nh3_synthesis_benchmark.py       # v0.4.1 15-group NH3 Lean certificate, evidence & OED benchmark
├── examples/
│   ├── her_composition/run_her_mvp.py       # v0.1 4-case end-to-end HER compositional verification demo
│   ├── multidomain_discovery/run_v02_discovery.py  # v0.2 discovery, Pareto & proof-repair demo
│   ├── v03_lab_bridge/run_v03_demo.py       # v0.3 Composition, rational interval & FormalChemLab bridge demo
│   └── nh3_falsification/run_nh3_falsification.py  # v0.4.1 NH3 falsification matrix, Tier B witness & OED replay
├── roadmap/
│   ├── README.md                            # Thematic roadmap index, status legend & proposal process
│   ├── chemlib-v05-migration.md             # 15+3 module inventory, 6 provenance refs & v0.5 dual-root protocol
│   ├── monoidal-diagram-rewriting.md        # Monoidal convex-subgraph rewriting & sparse Farkas certificates
│   └── multiscale-oed-bridge.md             # FormalChemLab Modules 2-5 integration & new mechanism families
├── review/
│   └── rubrics/
│       ├── README.md                        # Short-circuit multi-angle adversarial review protocol
│       ├── 01-certificate-soundness.md      # Zero sorry/native_decide, standard axioms, hash lock & Alpha pinning
│       ├── 02-physical-kinetic-fidelity.md  # Conservation, 7D dims, Wegscheider & honest proxy boundaries
│       ├── 03-interval-and-discrepancy.md   # Pure-Fraction, Krawczyk, δ widths & epistemic verdict boundaries
│       └── 04-public-hygiene-and-reproducibility.md  # Canonical determinism, hygiene & read-only FormalChem
└── docs/
    ├── architecture_v0.1.md                 # v0.1 HER architecture & security specification
    ├── architecture_v0.2.md                 # v0.2 multi-domain architecture, API & benchmark specification
    └── architecture_v0.3.md                 # v0.3 Composition certificates, intervals & Lab bridge specification
```

---

## Attribution & Comparison with FormalGen

FormalChemGen is directly inspired by the compositional formalization, mutation, and tamper-resistant verification paradigm introduced by [**lamm-mit/FormalGen**](https://github.com/lamm-mit/FormalGen) (*Marom & Buehler, arXiv:2611.41809*, Apache-2.0), adapted and extended for multi-domain chemistry, electrocatalysis, ammonia synthesis, reaction engineering, and empirical experimental-design workflows on top of `FormalChem`:

| Aspect | lamm-mit/FormalGen (Reference) | FormalChemGen (`v0.4.1`) |
| --- | --- | --- |
| **Domain Foundation** | General physics/mechanics formalization and compositional model discovery | Five chemical families (`her_surface`, `oer_surface`, `catalytic_reactor`, `nh3_thermal`, `nh3_electro`) built read-only on 15 imported `FormalChem / ChemPaperLib` modules (plus 3 NH3-reserved modules) |
| **Pre-Proof Screening & Metadata** | Typed interface composition & constraint screening | Exact 7D SI port typing, integer $E S = 0$ and disjoint site-pool conservation, OER Wegscheider balance, multiscale node assumptions, calibrated-bound admissibility, `structural_sha256`, and Z3 `QF_LRA` feasibility |
| **Certificate & Repair** | Locked statement / editable proof separation with axiom checks | Dual-file Lean `v4.36.0` certificates (35 theorems: 7 per family) with canonical statement regeneration, graph/spec SHA-256 locks, isolated `lean` compilation, kernel `Expr.const` binding, exhaustive `CollectAxioms` audit, optional Tier B rational disjointness witnesses, and tamper-checked sandboxed proof-repair loop |
| **Uncertainty, Lab Bridge & Simulation** | Compositional wiring visualization and numerical evaluation | Pure-`Fraction` outward-rounded interval, Frumkin, Peng–Robinson & 2D Krawczyk + $\delta$ propagation, `FormalChemLab` `@1` contract bridge, competing-mechanism OED sidecar, read-only `EmpiricalDiscoveryOverlay` falsification feedback, pure-Python native SVG/DOT/JSON diagrams, and multi-domain SciPy validation |

---

## Related Repositories & Documentation

- **Core Lean 4 Chemistry Foundation:** [FormalChem/FormalChem](https://github.com/FormalChem/FormalChem) (`ChemPaperLib` → `@FormalChem/chemlib`)
- **Governance & Decision Making:** [GOVERNANCE.md](GOVERNANCE.md), [DECISION_MAKING.md](DECISION_MAKING.md), [AI-POLICY.md](AI-POLICY.md), [CONTRIBUTING.md](CONTRIBUTING.md)
- **Thematic Roadmaps:** [roadmap/README.md](roadmap/README.md)
- **Adversarial Review Rubrics:** [review/rubrics/README.md](review/rubrics/README.md)
- **Historical Architecture Specifications:** [docs/architecture_v0.3.md](docs/architecture_v0.3.md), [docs/architecture_v0.2.md](docs/architecture_v0.2.md), [docs/architecture_v0.1.md](docs/architecture_v0.1.md)
- **Inspiration & Reference (Apache-2.0):** [lamm-mit/FormalGen](https://github.com/lamm-mit/FormalGen) (`arXiv:2611.41809`)

## License

Released under the **Apache License 2.0** (see [LICENSE](LICENSE)).
