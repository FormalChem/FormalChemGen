# FormalChemGen

**FormalChemGen** is the companion multi-domain compositional discovery, structured mutation, Lean 4 certificate verification, sandboxed proof-repair, exact rational interval propagation, and `FormalChemLab` `@1` contract-bridge engine built on top of [**FormalChem / ChemPaperLib**](https://github.com/FormalChem/FormalChem).

> **Status (`v0.3.0` — `ChemPaperLib.Composition` Certificates, Exact Rational Intervals & `FormalChemLab` `@1` Bridge):** Upgrades all three chemical domains—**HER electrocatalysis** (`her_surface`), **4-step OER electrocatalysis** (`oer_surface`), and **catalytic reactor chains** (`catalytic_reactor`)—from 5 to **7 Lean `v4.36.0` certificate theorems per family (21 total)** importing 5 prebuilt `ChemPaperLib.Composition` modules read-only; adds explicit multiscale node assumptions and topology-only `structural_sha256` fingerprinting; introduces pure-`Fraction` outward-rounded interval arithmetic with model discrepancy $\delta$ propagation; adds a bidirectional `FormalChemLab` `@1` contract bridge with competing-mechanism OED sidecars and read-only contrapositive falsification overlays; and preserves backward compatibility with all `v0.1` and `v0.2` examples and benchmarks.

---

## Architecture & Layering Boundary

FormalChemGen maintains a strict zero-overlap separation across the FormalChem ecosystem (pinned to Lean `v4.36.0`):

- **`FormalChem / ChemPaperLib` (Pure Lean 4 Foundation):** Owns reusable, kernel-verified chemical foundations—7D SI dimensional algebra (`Foundations.Units`), exact element/site/charge stoichiometry (`Foundations.Stoichiometry`), surface coverage simplices (`SurfaceAndCatalysis.Simplex`), competitive Langmuir isotherms (`SurfaceAndCatalysis.LangmuirIsotherm`), Arrhenius kinetics (`Kinetics.ArrheniusLaw`), Butler–Volmer and Nernst electrochemistry (`Electrochemistry.{ButlerVolmer, NernstEquation}`), PFR/$N$-CSTR/Semenov reactor theory (`ChemicalEngineering.Reactors`), and Petri-net / open-network / wiring-diagram composition (`Composition.{PetriNet, PlaceInvariants, TInvariants, OpenNetworks, WiringDiagrams}`)—with zero Python, SMT, or numerical solver dependencies.
- **`FormalChemGen` (`v0.3.0`, Python Discovery, Certification & Interval Engine):** Consumes prebuilt `ChemPaperLib` `.olean` artifacts strictly read-only (never invoking `lake` or writing into `FormalChem`) to compose, mutate, screen, certify, repair proofs for, visualize, simulate, bound with exact rational intervals, and rank candidate chemical mechanisms.
- **`FormalChemLab` (Experimental Data & Uncertainty Companion):** Interoperates strictly via immutable `@1` JSON sidecar contracts (`mechanism_ref@1`, `parameter_interval@1`, `observable_observation@1`, `model_discrepancy_cert@1`, `discrimination_task@1`, `discrimination_result@1`) verified by canonical SHA-256 digests with zero runtime import coupling.

```text
MechanismGraph (frozen dataclasses, exact Fraction params, multiscale metadata; 3 families)
   │
   ├── 1. Z3 QF_LRA Structural & Domain Screen (formalchemgen/screen.py)
   │      • 7D SI port typing, unique node constraint_id, carrier & driver validation
   │      • Exact integer E·S = 0 (elements, sites, charge), OER 4e⁻ balance & surface simplex
   │      • Exact Fraction & calibrated_params bounds, OER Wegscheider cycle balance & QF_LRA
   │
   ├── 2. Lean v4.36.0 21-Theorem Dual-File Certificate & Audit (certificate.py, cert_multidomain.py)
   │      • 7 locked theorems per family (21 total) importing 13 prebuilt ChemPaperLib modules
   │      • Surface-projected PetriNet / PlaceInvariants / TInvariants (H0_surface_projection_reservoir)
   │      • OER OpenNetworks.compose + cycle conjunction; Reactor WiringDiagrams port reachability
   │      • Provenance, graph/spec SHA-256 lock, canonical regeneration, isolated `lean` build,
   │        Expr.const type binding, no axiom/opaque decls & exhaustive CollectAxioms audit
   │
   ├── 3. Sandboxed Proof-Repair Loop (formalchemgen/repair.py)
   │      • Pluggable RepairStrategy over locked statement & manifest bytes
   │      • Atomic proof replacement, symlink/tamper rejection & DiagnosticProofRepairer reference
   │
   ├── 4. Exact Rational Interval & Discrepancy Engine (intervals.py, uncertainty.py)
   │      • Pure stdlib Fraction outward-rounded arithmetic & certified exp/log (zero float override)
   │      • Explicit parameter_box_width (δ = 0) vs. discrepancy_width_increment (linear / log δ)
   │      • HER 60-step Fraction bisection; OER Wegscheider elimination; Reactor rational e⁻¹ margin
   │
   ├── 5. Deterministic String Diagrams & SciPy Validation (diagram.py, simulate.py, sim_multidomain.py)
   │      • Canonical JSON + Graphviz DOT + zero-external-dependency pure-Python SVG
   │      • HER 2D Radau, OER 4D Radau + King–Altman, Reactor simplex/Semenov/quad/N-CSTR Radau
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

See [docs/architecture_v0.3.md](docs/architecture_v0.3.md) for the complete `v0.3.0` specification, composition-certificate attribution, multiscale schema, exact rational interval equations, and `FormalChemLab` `@1` bridge contract. Earlier specifications remain available at [docs/architecture_v0.2.md](docs/architecture_v0.2.md) and [docs/architecture_v0.1.md](docs/architecture_v0.1.md).

---

## Supported Chemical Domains (`v0.3.0`)

FormalChemGen `v0.3.0` models three chemical mechanism families over a unified `MechanismGraph` contract, each exporting **7 locked Lean `v4.36.0` theorems (21 total)**:

| Family | Module(s) | Chemical Scope | Reused `ChemPaperLib` Foundations (13 Modules) | `FormalChemGen` Certificate Proofs (7 per Family) |
| --- | --- | --- | --- | --- |
| **`her_surface`** | `her_models.py`, `certificate.py`, `simulate.py` | Reversible Volmer–Heyrovsky–Tafel HER microkinetics (5 species, 3 steps); `Addition`, `Substitution`, `Crossover` | `Units`, `Stoichiometry`, `Simplex`, `ButlerVolmer`, `Composition.{PetriNet, PlaceInvariants, TInvariants}` | 5 `v0.1` theorems ($E S = 0$, 7D dims, BV positivity/ratio, inward simplex, quadratic steady-state uniqueness) + **`her_surface_site_conservation`** + **`her_surface_cycle_realizable`** (dynamic Z3 `surface_cycle_vectors`; rejects zero-cycle donor graphs like `LangmuirTafel`) |
| **`oer_surface`** | `oer_models.py`, `cert_multidomain.py`, `sim_multidomain.py` | 4-step reversible PCET OER cycle (8 species, 4 steps) with Nernst–Arrhenius–BV coupling & Wegscheider balance | `Units`, `Stoichiometry`, `Simplex`, `ButlerVolmer`, `NernstEquation`, `ArrheniusLaw`, `Composition.{PetriNet, PlaceInvariants, TInvariants, OpenNetworks}` | 5 `v0.2` theorems ($4\times 8$ $E S = 0$, 7D bridge dims, Nernst–Arrhenius–BV, 4D King–Altman `ClosedSimplex (Fin 4)` uniqueness, equilibrium zero flux) + **`oer_surface_site_conservation`** + **`oer_open_network_composition_and_cycle`** (parallel conjunction of `OpenNetworks.compose` stoichiometry recovery and `CyclicallyRealizable ![1, 1, 1, 1]`) |
| **`catalytic_reactor`** | `reactor_models.py`, `cert_multidomain.py`, `sim_multidomain.py` | 4-node reactor train: Arrhenius surface kinetics → competitive Langmuir adsorption (A/I) → PFR vs. $N$-CSTR sizing → Semenov thermal safety | `Units`, `Stoichiometry`, `ArrheniusLaw`, `LangmuirIsotherm`, `Reactors`, `Composition.{PetriNet, PlaceInvariants, TInvariants, WiringDiagrams}` | 5 `v0.2` theorems ($4\times 6$ $E S = 0$, 7D bridge dims, boundary-extended Arrhenius+Langmuir, `reactorKEff` PFR/$N$-CSTR ordering, 4-regime Semenov) + **`reactor_surface_site_conservation_and_cycle`** (site conservation + active `![1, 0, 1]` loop) + **`reactor_wiring_reachability`** (fixed `sizingInterface` `k_eff → {tau_pfr, tau_ncstr}` reachability under `WiringDiagrams.eval_substitute`) |

### Backward-Compatible `v0.1` HER Worked Example

All `v0.1` HER composition operators remain intact: starting from **`VolmerHeyrovsky`** and **`LangmuirTafel`**, pure port-checked graph operators derive **`VHT`** (`Addition`), **`VH_Asymmetric`** (`Substitution`, $\alpha_V = 7/20$), and **`VT`** (`Crossover`), verified end-to-end by `examples/her_composition/run_her_mvp.py`.

---

## Multiscale Assumptions, Exact Rational Intervals & `FormalChemLab` Bridge (`v0.3.0`)

### Multiscale Node Metadata & Structural Fingerprinting (`schema.py`)

- Every `MechanismNode` declares its `scale_layer` (`electronic_dft`, `elementary_surface`, `microkinetic_network`, or `reactor_continuum`), named `derived_constraints` (`AssumedConstraint`, e.g., `H0_surface_projection_reservoir` through `H4_lumped_semenov_proxy`), and `calibrated_params` (`CalibratedParameterSpec`). All nominal example parameters in the built-in model factories are honestly labeled `basis="assumed"`, not experimental `"literature"` values.
- **Digest Baseline Upgrade:** Because `MechanismNode` adds serialized multiscale fields, `graph.canonical_sha256()` (`graph_sha256`) transitions to a new `v0.3` baseline relative to `v0.2`, while `spec_sha256` (`graph.kinetic_spec.canonical_sha256()`) remains unchanged.
- **`structural_sha256(graph)`:** Strips operating conditions (`OPERATING_CONDITION_PARAMS`) and continuous parameter values (retaining topology, species, discrete switches, and `(parameter, unit)` calibration schemas) so parameter/condition variants such as `VH_Asymmetric` and `VolmerHeyrovsky` share a topological identity.

### Pure-`Fraction` Interval Arithmetic & Model Discrepancy $\delta$ (`intervals.py`, `uncertainty.py`)

- `intervals.py` implements exact rational closed intervals (`RatInterval`) and outward-rounded rational bounds for `exp` (`exp_rat_bounds`, `exp_interval`) and `log` (`log_rat_bounds`, `log_interval`) using only Python's standard-library `fractions.Fraction`—with zero floating-point overrides (`check_interval_encloses_nominal` is strictly a read-only sanity check).
- `predict_interval` evaluates all three mechanism families and emits `IntervalPrediction` explicitly decomposing total uncertainty into $\delta = 0$ parameter-box width (`parameter_box_width`) and discrepancy increment (`discrepancy_width_increment`) across `linear` or strictly positive `log` discrepancy spaces and `observable_residual` / `vector_field_bound` semantics.
- **OER Wegscheider Manifold Closure:** `A_rev_3` and `Ea_rev_3` are analytically eliminated from the free axes; any parameter box whose derived bounds are non-positive or whose explicit `A_rev_3`/`Ea_rev_3` bounds fail to enclose the derived interval is rejected with `ValueError`.
- **Catalytic Reactor `thermal_margin`:** Bounds the irrational Semenov threshold $e^{-1}$ using exact rational `exp_interval(RatInterval(-1, -1))`, eliminating floating-point `math.exp(-1.0)` error.

### `FormalChemLab` `@1` Bidirectional Bridge & Read-Only Falsification Overlay (`lab_bridge.py`)

- Validates and exchanges all six core `FormalChemLab` `@1` contracts (`mechanism_ref@1`, `parameter_interval@1`, `observable_observation@1`, `model_discrepancy_cert@1`, `discrimination_task@1`, `discrimination_result@1`), hashing incoming external records verbatim via `lab_canonical_sha256` when computing `input_digests`.
- `export_competing_ensemble` produces both a standard `discrimination_task@1` and a `FormalChemGen`-produced sidecar **`formalchemgen.competing_mechanism_ensemble@1`** (explicitly labeled as a `FormalChemGen` sidecar, not a `FormalChemLab` core `@1` schema), carrying per-grid-point `IntervalPrediction` envelopes, exact rational pairwise separation matrices, a recommended witness condition, and a `degenerate_separation` flag.
- `apply_falsification_feedback` re-verifies every supplied certificate and observation to build an immutable, read-only `EmpiricalDiscoveryOverlay` (`certificates_untouched=True`), preserving `DiscoveryReport` and all Lean certificates untouched while strictly separating `falsified_hard_bound`, `inconsistent_at_coverage`, `claimed_falsified_unverified`, `consistent`, and `not_evaluated`.

---

## Automated Discovery & Sandboxed Proof Repair

### Multi-Domain Compositional Discovery (`formalchemgen/discover.py`)

`run_discovery` evaluates a homogeneous family of `MechanismGraph` candidates through canonical SHA-256 deduplication, Z3 `QF_LRA` pruning, optional Lean `v4.36.0` 7-theorem certification (with optional `cert_dir` persistence publishing post-verification `Statement.lean`/`Proof.lean`/`manifest.json` symlinks), SciPy validation and objective scoring, deterministic lexicographic sorting, exact Pareto front extraction, and native SVG/DOT/JSON string diagram export.

### Sandboxed Proof-Repair Loop (`formalchemgen/repair.py`)

`run_proof_repair_loop` wraps 7-theorem certificate verification in a tamper-checked edit loop for any pluggable `RepairStrategy`, locking `<Prefix>Statement.lean` and `certificate_manifest.json` bytes in memory, writing candidate `<Prefix>Proof.lean` revisions atomically via staging + `Path.replace()`, rejecting symlinks or tampering with `STATUS_REPAIR_TAMPER_REJECTED`, and returning `STATUS_REPAIR_VERIFIED` only upon full canonical-regeneration kernel verification.

> **Scope of `DiagnosticProofRepairer`:** The bundled `DiagnosticProofRepairer` is an **offline deterministic oracle reference strategy** for exercising the repair loop, Lean diagnostic localization, budget exhaustion, and anti-tampering checks without network calls; it is **not** a general automated theorem prover or an LLM prover.

---

## Quick Start

### Prerequisites

- **Python** `>= 3.11`
- A local, prebuilt checkout of [**FormalChem/FormalChem**](https://github.com/FormalChem/FormalChem) on Lean `v4.36.0` (with `.lake/build/lib/lean/ChemPaperLib.olean` and prebuilt `ChemPaperLib/Composition/{PetriNet,PlaceInvariants,TInvariants,OpenNetworks,WiringDiagrams}.olean` compiled via `lake build ChemPaperLib`)
- The Lean `v4.36.0` executable available via `elan` (or pointed to explicitly via `LEAN_BIN`)

### Installation

```bash
git clone https://github.com/FormalChem/FormalChemGen.git
cd FormalChemGen
python -m venv .venv
source .venv/bin/activate
pip install -e .
```

### Run the `v0.3` Composition & `FormalChemLab` Bridge Demo & Benchmark

Point `FORMALCHEM_ROOT` to your prebuilt `FormalChem` checkout (or pass `--formalchem-root <PATH>`):

```bash
export FORMALCHEM_ROOT=/path/to/FormalChem

# 1. End-to-end v0.3 demo: 7-theorem Composition certificates, multiscale metadata,
#    pure-Fraction interval + delta propagation, FormalChemLab @1 contracts,
#    competing-mechanism ensemble export, and read-only falsification overlay
#    CLI flags: --formalchem-root <PATH>, --output-dir <DIR>, --skip-certificates, --json
python examples/v03_lab_bridge/run_v03_demo.py
python examples/v03_lab_bridge/run_v03_demo.py --output-dir ./v03_demo_out --json
python examples/v03_lab_bridge/run_v03_demo.py --skip-certificates

# 2. 14-case v0.3 deterministic composition & lab-bridge benchmark
#    CLI flags: --formalchem-root <PATH>, --json
python benchmarks/v03_composition_lab_benchmark.py
python benchmarks/v03_composition_lab_benchmark.py --json
```

### Run the Preserved `v0.2` and `v0.1` Demos & Benchmarks

```bash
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

## Verification Boundaries & Trust Model

- **Surface-Projection Assumption (`H0_surface_projection_reservoir`):** Surface-projected `PetriNet` theorems treat non-surface species (gas, aqueous, electron) as external constant-chemical-potential reservoirs; full-species element, site, and charge conservation is proved separately by Theorem 1 (`ElementBalanced`).
- **OER Theorem 7 (`oer_open_network_composition_and_cycle`) Scope:** Stated explicitly as a **parallel conjunction** of `OpenNetworks.compose` stoichiometry recovery and `TInvariants.CyclicallyRealizable oerSurfaceNet ![1, 1, 1, 1]`. No generic upstream bridge theorem identifies `OpenNetworks.Network` with `PetriNet.Net`, and no formal equivalence is claimed.
- **CatalyticReactor Theorem 7 (`reactor_wiring_reachability`) Scope:** Proves only port-reachability preservation across `WiringDiagrams.eval_substitute` for the fixed `sizingInterface` (`k_eff → {tau_pfr, tau_ncstr}`). It does not replace dimensional consistency (Theorem 2) or Semenov thermal safety (Theorem 5), and does not vary dynamically with non-`k_eff` topology edits.
- **Python Interval Checker $\neq$ Lean Kernel Proof:** In `export_model_discrepancy_cert`, `checker_backend="python_interval"` defaults to `proof_status="not_run"` and is **forbidden** from claiming `proof_status="verified"` without a Lean checker backend and an existing `.lean` certificate file.
- **Statistical Coverage $\neq$ Hard-Bound Falsification:** In `evaluate_empirical_verdict` and `apply_falsification_feedback`, disjointness against statistical coverage intervals (`expanded_uncertainty` / `standard_uncertainty`) is classified as `inconsistent_at_coverage` and is **never** promoted to `falsified_hard_bound`. Only independently re-verified disjointness against a `hard_bound` observation produces `falsified_hard_bound`, and unbacked external claims are isolated as `claimed_falsified_unverified`.
- **Z3 Screen Is Necessary, Not Sufficient:** `linear_relaxation_feasible` checks port typing, exact conservation, exact parameter/calibration bounds, OER Wegscheider balance, and linear `QF_LRA` feasibility—not global nonlinear kinetic validity.
- **Lean Trusted Computing Base & Proof $\neq$ Empirical Truth:** Certificate auditing trusts the pinned Lean `v4.36.0` kernel and prebuilt `FormalChem` baseline recorded in `certificate_manifest.json`. In accordance with [AI-POLICY.md](AI-POLICY.md), Lean proofs establish logical consistency with declared assumptions, whereas empirical consistency is tracked strictly in read-only `EmpiricalDiscoveryOverlay` records without modifying Lean certificates.

---

## Repository Layout

```text
FormalChemGen/
├── README.md
├── LICENSE                                  # Apache-2.0
├── AI-POLICY.md                             # Immutable statement & verifier integrity policy
├── CONTRIBUTING.md
├── CITATION.cff                             # v0.3.0 citation metadata
├── pyproject.toml                           # Python >=3.11 package metadata (v0.3.0)
├── formalchemgen/
│   ├── __init__.py                          # v0.3.0 top-level schema & lazy PEP 562 operation exports
│   ├── schema.py                            # Frozen contracts, multiscale metadata, structural_sha256, 21-theorem map
│   ├── her_models.py                        # HER species, baseline spec, VolmerHeyrovsky & LangmuirTafel
│   ├── oer_models.py                        # 4-step OER PCET cycle parent & Wegscheider-preserving variants
│   ├── reactor_models.py                    # 4-node catalytic reactor chain parent & parameter variants
│   ├── screen.py                            # Port typing, E·S = 0, calibrated bounds, OER 4e⁻/Wegscheider & Z3 QF_LRA
│   ├── mutate.py                            # Pure Addition, Substitution & Crossover graph operators
│   ├── certificate.py                       # Lean v4.36.0 7-theorem HER generator, surface_cycle_vectors & auditor
│   ├── cert_multidomain.py                  # 7-theorem OER & catalytic reactor Lean statements/proofs
│   ├── repair.py                            # Sandboxed proof-repair loop & DiagnosticProofRepairer reference
│   ├── intervals.py                         # Pure-Fraction RatInterval & outward-rounded rational exp/log
│   ├── uncertainty.py                       # Multi-domain exact interval + δ propagation & nominal cross-check
│   ├── lab_bridge.py                        # FormalChemLab @1 bridge, OED ensemble sidecar & falsification overlay
│   ├── diagram.py                           # Deterministic JSON, Graphviz DOT & pure-Python native SVG
│   ├── simulate.py                          # Multi-domain simulation dispatcher, HER 2D Radau & sweeps
│   ├── sim_multidomain.py                   # OER 4D Radau & reactor simplex/Semenov/quad/CSTR validation
│   └── discover.py                          # Multi-domain discovery, optional cert_dir persistence & Pareto ranking
├── benchmarks/
│   ├── connection_screen.py                 # v0.1 6-case port & Z3 linear-domain screening benchmark
│   ├── mutation_benchmark.py                # v0.1 16-case HER fault-injection & proof-rewrite benchmark
│   ├── v02_multidomain_benchmark.py         # v0.2 12-case OER, reactor & sandboxed proof-repair benchmark
│   └── v03_composition_lab_benchmark.py     # v0.3 14-case Composition, interval & FormalChemLab bridge benchmark
├── examples/
│   ├── her_composition/
│   │   └── run_her_mvp.py                   # v0.1 4-case end-to-end HER compositional verification demo
│   ├── multidomain_discovery/
│   │   └── run_v02_discovery.py             # v0.2 multi-domain discovery, Pareto & proof-repair demo
│   └── v03_lab_bridge/
│       └── run_v03_demo.py                  # v0.3 Composition, rational interval & FormalChemLab bridge demo
└── docs/
    ├── architecture_v0.1.md                 # v0.1 HER architecture & security specification
    ├── architecture_v0.2.md                 # v0.2 multi-domain architecture, API & benchmark specification
    └── architecture_v0.3.md                 # v0.3 Composition certificates, intervals & Lab bridge specification
```

---

## Attribution & Comparison with FormalGen

FormalChemGen is directly inspired by the compositional formalization, mutation, and tamper-resistant verification paradigm introduced by [**lamm-mit/FormalGen**](https://github.com/lamm-mit/FormalGen) (*Marom & Buehler, arXiv:2611.41809*, Apache-2.0), adapted and extended for multi-domain chemistry, electrocatalysis, reaction engineering, and empirical experimental-design workflows on top of `ChemPaperLib`:

| Aspect | lamm-mit/FormalGen (Reference) | FormalChemGen (`v0.3.0`) |
| --- | --- | --- |
| **Domain Foundation** | General physics/mechanics formalization and compositional model discovery | Three chemical families (`her_surface`, `oer_surface`, `catalytic_reactor`) built read-only on 13 `FormalChem / ChemPaperLib` modules (including 5 `Composition` modules) |
| **Pre-Proof Screening & Metadata** | Typed interface composition & constraint screening | Exact 7D SI port typing, integer $E S = 0$ conservation, OER 4-electron & Wegscheider cycle balance, multiscale node assumptions, calibrated-bound admissibility, `structural_sha256`, and Z3 `QF_LRA` feasibility |
| **Certificate & Repair** | Locked statement / editable proof separation with axiom checks | Dual-file Lean `v4.36.0` certificates (21 theorems: 7 per family) with canonical statement regeneration, graph/spec SHA-256 locks, isolated `lean` compilation, kernel `Expr.const` binding, exhaustive `CollectAxioms` audit, and tamper-checked sandboxed proof-repair loop |
| **Uncertainty, Lab Bridge & Simulation** | Compositional wiring visualization and numerical evaluation | Pure-`Fraction` outward-rounded interval + $\delta$ propagation, `FormalChemLab` `@1` contract bridge, competing-mechanism OED sidecar, read-only `EmpiricalDiscoveryOverlay` falsification feedback, pure-Python native SVG/DOT/JSON diagrams, and multi-domain SciPy ODE/quadrature validation |

---

## Related Repositories & Documentation

- **Core Lean 4 Chemistry Foundation:** [FormalChem/FormalChem](https://github.com/FormalChem/FormalChem) (`ChemPaperLib`)
- **`v0.3` Composition, Interval & `FormalChemLab` Bridge Specification:** [docs/architecture_v0.3.md](docs/architecture_v0.3.md)
- **`v0.2` Multi-Domain Architecture, API & Benchmark Specification:** [docs/architecture_v0.2.md](docs/architecture_v0.2.md)
- **`v0.1` HER Architecture Specification:** [docs/architecture_v0.1.md](docs/architecture_v0.1.md)
- **Verification Integrity Policy:** [AI-POLICY.md](AI-POLICY.md)
- **Contributing Guidelines:** [CONTRIBUTING.md](CONTRIBUTING.md)
- **Inspiration & Reference (Apache-2.0):** [lamm-mit/FormalGen](https://github.com/lamm-mit/FormalGen) (`arXiv:2611.41809`)

## License

Released under the **Apache License 2.0** (see [LICENSE](LICENSE)).
