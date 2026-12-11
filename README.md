# FormalChemGen

**FormalChemGen** is the companion multi-domain compositional discovery, structured mutation, Lean 4 certificate verification, sandboxed proof-repair, and numerical validation engine built on top of [**FormalChem / ChemPaperLib**](https://github.com/FormalChem/FormalChem).

> **Status (`v0.2` — Multi-Domain Compositional Discovery & Sandboxed Proof Repair):** Extends the `v0.1` HER surface microkinetics MVP to three distinct chemical domains—**HER electrocatalysis** (`her_surface`), **4-step OER electrocatalysis** (`oer_surface`), and **catalytic reactor chains** (`catalytic_reactor`)—adding automated multi-objective discovery with deterministic Pareto front extraction, a tamper-checked sandboxed Lean `v4.36.0` proof-repair harness, a 12-case multi-domain verification benchmark, and full backward compatibility with all `v0.1` HER interfaces, examples, and benchmarks.

---

## Architecture & Layering Boundary

FormalChemGen maintains a strict zero-overlap separation from [**FormalChem/FormalChem**](https://github.com/FormalChem/FormalChem) (`ChemPaperLib`, pinned to Lean `v4.36.0`):

- **`FormalChem / ChemPaperLib` (Pure Lean 4 Foundation):** Owns reusable, kernel-verified chemical foundations—7D SI dimensional algebra (`Foundations.Units`), exact element/site/charge stoichiometry (`Foundations.Stoichiometry`), surface coverage simplices (`SurfaceAndCatalysis.Simplex`), competitive Langmuir isotherms (`SurfaceAndCatalysis.LangmuirIsotherm`), Arrhenius kinetics (`Kinetics.ArrheniusLaw`), Butler–Volmer and Nernst electrochemistry (`Electrochemistry.{ButlerVolmer, NernstEquation}`), and PFR/$N$-CSTR/Semenov reactor theory (`ChemicalEngineering.Reactors`)—with zero Python, SMT, or numerical solver dependencies.
- **`FormalChemGen` (Python Discovery & Verification Engine):** Consumes prebuilt `ChemPaperLib` `.olean` artifacts strictly read-only (never invoking `lake` or writing into `FormalChem`) to compose, mutate, screen, certify, repair proofs for, visualize, simulate, and rank candidate chemical mechanisms.

```text
MechanismGraph (frozen dataclasses, exact Fraction parameters; 3 kinetic families)
   │
   ├── 1. Z3 QF_LRA Structural & Domain Screen (formalchemgen/screen.py)
   │      • 7D SI port typing, carrier & required-driver validation
   │      • Exact integer E·S = 0 (elements, sites, charge), OER 4e⁻ balance & surface simplex
   │      • Exact Fraction parameter bounds, OER Wegscheider cycle balance & Z3 QF_LRA feasibility
   │
   ├── 2. Lean v4.36.0 Dual-File Certificate & Kernel Audit (certificate.py, cert_multidomain.py)
   │      • <Prefix>Statement.lean (locked) + <Prefix>Proof.lean (editable proof script)
   │      • Provenance, graph/spec SHA-256 lock, canonical regeneration, isolated `lean` build
   │      • Kernel Expr.const type binding, no axiom/opaque decls, exhaustive CollectAxioms audit
   │
   ├── 3. Sandboxed Proof-Repair Loop (formalchemgen/repair.py)
   │      • Pluggable RepairStrategy over locked statement & manifest bytes
   │      • Atomic proof replacement, symlink/tamper rejection & DiagnosticProofRepairer reference
   │
   ├── 4. Deterministic String Diagrams (formalchemgen/diagram.py)
   │      • Canonical JSON + Graphviz DOT + zero-external-dependency pure-Python SVG
   │
   ├── 5. Multi-Domain Numerical Validation (simulate.py, sim_multidomain.py)
   │      • HER: 2D stiff Radau ODE with analytical Jacobian, 4 anchors & polarization sweep
   │      • OER: 4D stiff Radau ODE, King–Altman steady state, expm1 flux & polarization sweep
   │      • Reactor: adsorption simplex, Semenov brentq/regime check, PFR quad & N-CSTR Radau train
   │
   └── 6. Automated Compositional Discovery & Pareto Ranking (formalchemgen/discover.py)
          • SHA-256 deduplication → Z3 pruning → Lean certification → SciPy scoring
          • Deterministic lexicographic ordering, exact Pareto front & diagram export
```

See [docs/architecture_v0.2.md](docs/architecture_v0.2.md) for the complete `v0.2.0` mathematical specification, theorem attribution boundary, Python API contract reference, proof-repair security model, and benchmark matrix. The original `v0.1` HER specification remains available at [docs/architecture_v0.1.md](docs/architecture_v0.1.md).

---

## Supported Chemical Domains (`v0.2`)

FormalChemGen `v0.2` models three chemical mechanism families over a unified `MechanismGraph` contract, each exporting five locked Lean `v4.36.0` proof obligations:

| Family | Module(s) | Chemical Scope | Reused `ChemPaperLib` Foundations | Constructed in `FormalChemGen` Certificates |
| --- | --- | --- | --- | --- |
| **`her_surface`** | `her_models.py`, `certificate.py`, `simulate.py` | Reversible Volmer–Heyrovsky–Tafel HER microkinetics (5 species, 3 steps); `Addition`, `Substitution`, `Crossover` | `Units`, `Stoichiometry`, `Simplex` (`ClosedSimplex`, `withVacancy`), `ButlerVolmer` | Concrete $E S = 0$ proof, wire 7D dimension equalities, unified quadratic steady-state root & uniqueness (`vhtRHS`, `vhtSteady`, `root_formula`) |
| **`oer_surface`** | `oer_models.py`, `cert_multidomain.py`, `sim_multidomain.py` | 4-step reversible PCET Oxygen Evolution cycle (8 species, 4 steps) with Nernst–Arrhenius–Butler–Volmer coupling & Wegscheider balance | `Units`, `Stoichiometry`, `Simplex` (`OpenSimplex`, `ClosedSimplex`), `ButlerVolmer`, `NernstEquation`, `ArrheniusLaw` | Concrete $4 \times 8$ $E S = 0$ proof, 7D cross-dimensional identities ($[F\cdot E]=[R\cdot T]=[\mathrm{J/mol}]$), Nernst–Arrhenius–BV bridge, and **4D King–Altman `ClosedSimplex (Fin 4)` existence, uniform flux & cofactor uniqueness proof** |
| **`catalytic_reactor`** | `reactor_models.py`, `cert_multidomain.py`, `sim_multidomain.py` | 4-node reactor train: Arrhenius surface kinetics → competitive Langmuir adsorption (A/I) → PFR vs. $N$-CSTR sizing → Semenov thermal safety | `Units`, `Stoichiometry`, `ArrheniusLaw`, `LangmuirIsotherm`, `Reactors` (PFR/$N$-CSTR & Semenov theorems) | Concrete $4 \times 6$ $E S = 0$ proof, 7D cross-dimensional identities ($[K\cdot p]=[k_{\mathrm{eff}}\cdot \tau]=1$, $[R\cdot T]=[\mathrm{J/mol}]$), nonnegative-pressure coverage extension, `reactorKEff` bridge into PFR/$N$-CSTR ordering, and bundled Semenov regime obligation |

### Backward-Compatible `v0.1` HER Worked Example

All `v0.1` HER composition operators remain intact: starting from **`VolmerHeyrovsky`** and **`LangmuirTafel`**, pure port-checked graph operators derive **`VHT`** (`Addition`), **`VH_Asymmetric`** (`Substitution`, $\alpha_V = 7/20$), and **`VT`** (`Crossover`), verified end-to-end by `examples/her_composition/run_her_mvp.py`.

---

## Automated Discovery & Sandboxed Proof Repair

### Multi-Domain Compositional Discovery (`formalchemgen/discover.py`)

`run_discovery` evaluates a homogeneous family of `MechanismGraph` candidates through a deterministic pipeline:

1. **Canonical Deduplication:** Collapses structurally identical graphs by `graph.canonical_sha256()`.
2. **Z3 `QF_LRA` Pruning:** Rejects ill-typed, unbalanced, out-of-domain, or infeasible candidates before invoking Lean or SciPy (e.g., `VH_Unbalanced`, `OER_ThreeElectrons`, `Reactor_NegativeAdsorption`).
3. **Lean `v4.36.0` Certification (Optional `--skip-certificates`):** Generates and audits full canonical dual-file certificates per surviving candidate.
4. **SciPy Multi-Domain Validation & Objective Scoring:** Computes domain-specific objectives (`her_objectives`, `oer_objectives`, `reactor_objectives`, or any custom `ObjectivesFn`).
5. **Deterministic Pareto Front & Diagram Export:** Orients all objectives toward minimization, sorts lexicographically by `(primary_key, remaining_keys, graph_sha256)`, marks exact componentwise nondominated candidates (`pareto_optimal=True`), and optionally exports native SVG/DOT/JSON string diagrams for every Pareto-optimal design.

### Sandboxed Proof-Repair Loop (`formalchemgen/repair.py`)

`run_proof_repair_loop` wraps certificate verification in a tamper-checked edit loop for any pluggable `RepairStrategy = Callable[[str, str, str, int], str]`:

- Generates and locks `<Prefix>Statement.lean` and `certificate_manifest.json` bytes in memory before attempt `0`.
- Allows a strategy to revise only `<Prefix>Proof.lean` (written atomically via staging directory + `Path.replace()`).
- Verifies statement/manifest byte identity and rejects symlinks both immediately after strategy execution and after Lean auditing; any tampering halts the loop with `STATUS_REPAIR_TAMPER_REJECTED` (`"rejected_statement_tamper"`).
- Terminates with `STATUS_REPAIR_VERIFIED` (`"repaired_verified"`) only when `verify_certificate(..., verify_canonical_regeneration=True)` returns `certificate_verified`, or `STATUS_REPAIR_EXHAUSTED` (`"repair_exhausted"`) once `max_attempts` is reached.

> **Scope of `DiagnosticProofRepairer`:** The bundled `DiagnosticProofRepairer` class is an **offline deterministic oracle reference strategy** that localizes failing theorem blocks from Lean diagnostics and substitutes known reference proofs one theorem per attempt. It is provided to validate the repair loop, diagnostic localization, budget exhaustion, and anti-tampering boundary without network calls; it is **not** a general automated theorem prover or an LLM prover.

---

## Quick Start

### Prerequisites

- **Python** `>= 3.11`
- A local, prebuilt checkout of [**FormalChem/FormalChem**](https://github.com/FormalChem/FormalChem) on Lean `v4.36.0` (with `.lake/build/lib/lean/ChemPaperLib.olean` compiled via `lake build ChemPaperLib`)
- The Lean `v4.36.0` executable available via `elan` (or pointed to explicitly via `LEAN_BIN`)

### Installation

```bash
git clone https://github.com/FormalChem/FormalChemGen.git
cd FormalChemGen
python -m venv .venv
source .venv/bin/activate
pip install -e .
```

> **Packaging Note (`v0.2.0`):** The unused `graphviz` optional extra present in `v0.1`'s `pyproject.toml` has been removed in `v0.2.0`. `formalchemgen/diagram.py` has always generated canonical JSON, Graphviz `.dot` text, and native SVG directly in pure Python with zero external dependencies. If you wish to render exported `.dot` files to PNG or PDF separately, invoke your system's `dot` binary directly.

### Run the `v0.2` Multi-Domain Discovery Demo & Benchmark

Point `FORMALCHEM_ROOT` to your prebuilt `FormalChem` checkout (or pass `--formalchem-root <PATH>`):

```bash
export FORMALCHEM_ROOT=/path/to/FormalChem

# 1. Multi-domain automated discovery (HER, OER, Catalytic Reactor), Pareto extraction,
#    string diagrams, and OER sandboxed proof-repair demonstration
#    CLI flags: --output-dir <DIR>, --formalchem-root <PATH>, --skip-certificates, --json
python examples/multidomain_discovery/run_v02_discovery.py
python examples/multidomain_discovery/run_v02_discovery.py --output-dir ./v02_discovery_out --json
python examples/multidomain_discovery/run_v02_discovery.py --skip-certificates

# 2. 12-case v0.2 multi-domain verification & proof-repair benchmark
#    CLI flags: --formalchem-root <PATH>, --json
python benchmarks/v02_multidomain_benchmark.py
python benchmarks/v02_multidomain_benchmark.py --json
```

### Run the Backward-Compatible `v0.1` HER MVP & Benchmarks

```bash
# 1. End-to-end HER composition, screening, Lean v4.36.0 certification, diagrams, and ODE validation
#    CLI flags: --output-dir <DIR>, --formalchem-root <PATH>, --json
python examples/her_composition/run_her_mvp.py
python examples/her_composition/run_her_mvp.py --output-dir ./her_mvp_out --json

# 2. 6-case Z3 / typed-port screening benchmark (CLI flags: --json)
python benchmarks/connection_screen.py

# 3. 16-case HER fault-injection & proof-rewrite control benchmark (CLI flags: --formalchem-root <PATH>, --json)
python benchmarks/mutation_benchmark.py
```

---

## Verification Boundaries & Trust Model

- **Z3 Screen Is Necessary, Not Sufficient:** A screening status of `linear_relaxation_feasible` confirms structural port typing, exact integer conservation ($E S = 0$, plus 4-electron OER transfer balance), exact `Fraction` parameter bounds (plus OER Wegscheider balance), and linear domain feasibility under `QF_LRA`. It is **not** a global nonlinear proof of kinetic or thermodynamic validity.
- **Clear Theorem Attribution:** FormalChemGen certificates explicitly distinguish foundation laws imported read-only from `ChemPaperLib` (7D SI units, `ElementBalanced`, simplices, Arrhenius, Butler–Volmer, Nernst, competitive Langmuir, PFR/$N$-CSTR, and Semenov theorems) from newly constructed mechanism-level proofs (concrete $E S = 0$ matrices, 7D cross-dimensional bridge identities, HER quadratic uniqueness, OER 4D King–Altman `ClosedSimplex (Fin 4)` existence/flux/uniqueness, and cross-domain bridge lemmas).
- **Proof-Repair Oracle Boundary:** `DiagnosticProofRepairer` is an offline deterministic oracle reference strategy for exercising the sandboxed `RepairStrategy` protocol and anti-tampering checks—not a general theorem prover or LLM prover.
- **Lean Trusted Computing Base:** Certificate auditing trusts the host Lean `v4.36.0` kernel/toolchain and the prebuilt `FormalChem` baseline whose exact Git commit, dirty status, `lean-toolchain`, `lake-manifest.json` SHA-256, and `ChemPaperLib.olean` SHA-256 are recorded in `certificate_manifest.json`.
- **Proof $\neq$ Empirical Truth:** In accordance with [AI-POLICY.md](AI-POLICY.md), Lean verification establishes logical consistency with declared physical assumptions; empirical physical accuracy always requires independent numerical simulation and experimental confirmation.

---

## Repository Layout

```text
FormalChemGen/
├── README.md
├── LICENSE                            # Apache-2.0
├── AI-POLICY.md                       # Immutable statement & verifier integrity policy
├── CONTRIBUTING.md
├── CITATION.cff
├── pyproject.toml                     # Python >=3.11 package metadata (v0.2.0; no graphviz extra)
├── formalchemgen/
│   ├── __init__.py                    # v0.2.0 top-level 22 schema types & 12 PEP 562 lazy exports
│   ├── schema.py                      # Frozen contracts, 15 7D SI dims, 3 kinetic specs, statuses/checks
│   ├── her_models.py                  # HER species, baseline spec, VolmerHeyrovsky & LangmuirTafel
│   ├── oer_models.py                  # 4-step OER PCET cycle parent & Wegscheider-preserving variants
│   ├── reactor_models.py              # 4-node catalytic reactor chain parent & parameter variants
│   ├── screen.py                      # Port typing, E·S = 0, OER 4e⁻/Wegscheider & Z3 QF_LRA screen
│   ├── mutate.py                      # Pure Addition, Substitution & Crossover graph operators
│   ├── certificate.py                 # Lean v4.36.0 dual-file generator & 6-stage kernel auditor
│   ├── cert_multidomain.py            # OER 4D King–Altman & catalytic reactor Lean statements/proofs
│   ├── repair.py                      # Sandboxed proof-repair loop & DiagnosticProofRepairer reference
│   ├── diagram.py                     # Deterministic JSON, Graphviz DOT & pure-Python native SVG
│   ├── simulate.py                    # Multi-domain simulation dispatcher, HER 2D Radau & sweeps
│   ├── sim_multidomain.py             # OER 4D Radau & reactor simplex/Semenov/quad/CSTR validation
│   └── discover.py                    # Multi-domain candidate generation, scoring & Pareto ranking
├── benchmarks/
│   ├── connection_screen.py           # v0.1 6-case port & Z3 linear-domain screening benchmark
│   ├── mutation_benchmark.py          # v0.1 16-case HER fault-injection & proof-rewrite benchmark
│   └── v02_multidomain_benchmark.py   # v0.2 12-case OER, reactor & sandboxed proof-repair benchmark
├── examples/
│   ├── her_composition/
│   │   └── run_her_mvp.py             # v0.1 end-to-end HER compositional verification script
│   └── multidomain_discovery/
│       └── run_v02_discovery.py       # v0.2 multi-domain discovery, Pareto & proof-repair script
└── docs/
    ├── architecture_v0.1.md           # v0.1 HER architecture & security specification
    └── architecture_v0.2.md           # v0.2 multi-domain architecture, API & benchmark specification
```

---

## Attribution & Comparison with FormalGen

FormalChemGen is directly inspired by the compositional formalization, mutation, and tamper-resistant verification paradigm introduced by [**lamm-mit/FormalGen**](https://github.com/lamm-mit/FormalGen) (*Marom & Buehler, arXiv:2611.41809*, Apache-2.0), adapted and specialized for multi-domain chemistry, electrocatalysis, and reaction engineering on top of `ChemPaperLib`:

| Aspect | lamm-mit/FormalGen (Reference) | FormalChemGen (`v0.2`) |
| --- | --- | --- |
| **Domain Foundation** | General physics/mechanics formalization and compositional model discovery | Three chemical families (`her_surface`, `oer_surface`, `catalytic_reactor`) built read-only on 8 `FormalChem / ChemPaperLib` modules |
| **Pre-Proof Screening** | Typed interface composition & constraint screening | Exact 7D SI port typing, integer $E S = 0$ conservation, OER 4-electron & Wegscheider cycle balance, exact `Fraction` parameter bounds, and Z3 `QF_LRA` feasibility |
| **Certificate & Repair** | Locked statement / editable proof separation with axiom checks | Dual-file Lean `v4.36.0` certificates with canonical statement regeneration, graph/spec SHA-256 locks, isolated `lean` compilation, kernel `Expr.const` binding, exhaustive `CollectAxioms` audit, and tamper-checked sandboxed proof-repair loop |
| **Discovery, Diagrams & Simulation** | Compositional wiring visualization and numerical evaluation | Automated deduplication + deterministic Pareto ranking; pure-Python native SVG/DOT/JSON diagrams; 2D HER & 4D OER stiff `Radau` ODEs, PFR quadrature, Semenov `brentq`/regime checks, and $N$-CSTR transient sparse `Radau` |

---

## Related Repositories & Documentation

- **Core Lean 4 Chemistry Foundation:** [FormalChem/FormalChem](https://github.com/FormalChem/FormalChem) (`ChemPaperLib`)
- **`v0.2` Architecture, API & Benchmark Specification:** [docs/architecture_v0.2.md](docs/architecture_v0.2.md)
- **`v0.1` HER Architecture Specification:** [docs/architecture_v0.1.md](docs/architecture_v0.1.md)
- **Verification Integrity Policy:** [AI-POLICY.md](AI-POLICY.md)
- **Contributing Guidelines:** [CONTRIBUTING.md](CONTRIBUTING.md)
- **Inspiration & Reference (Apache-2.0):** [lamm-mit/FormalGen](https://github.com/lamm-mit/FormalGen) (`arXiv:2611.41809`)

## License

Released under the **Apache License 2.0** (see [LICENSE](LICENSE)).
