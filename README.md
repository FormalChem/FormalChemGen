# FormalChemGen

**FormalChemGen** is the companion compositional discovery, structured mutation, Lean 4 certificate verification, and numerical simulation engine built on top of [**FormalChem / ChemPaperLib**](https://github.com/FormalChem/FormalChem).

> **Status (`v0.1` — Compositional HER Microkinetics MVP):** Implements typed chemical mechanism graphs (`MechanismGraph`), exact Z3 (`QF_LRA`) port/conservation/domain screening, structured mechanism mutation (`Addition`, `Substitution`, `Crossover`), tamper-resistant Lean `v4.36.0` dual-file certificate generation and kernel auditing, pure-Python string diagram export (JSON / DOT / native SVG), stiff 2D microkinetic ODE (`Radau`) validation, and two reproducible benchmark suites.

---

## Architecture & Layering Boundary

FormalChemGen maintains a strict zero-overlap separation from [**FormalChem/FormalChem**](https://github.com/FormalChem/FormalChem) (`ChemPaperLib`, pinned to Lean `v4.36.0`):

- **`FormalChem / ChemPaperLib` (Pure Lean 4 Foundation):** Owns kernel-verified chemical foundations—7D SI dimensional algebra (`Foundations.Units`), exact element/site/charge stoichiometry (`Foundations.Stoichiometry`), surface coverage simplices (`SurfaceAndCatalysis.Simplex`), and Butler–Volmer rate laws (`Electrochemistry.ButlerVolmer`)—with zero Python, SMT, or numerical solver dependencies.
- **`FormalChemGen` (Python Discovery & Verification Engine):** Consumes prebuilt `ChemPaperLib` `.olean` artifacts read-only (never invoking `lake` or writing into `FormalChem`) to compose, mutate, screen, certify, visualize, and numerically test candidate mechanisms.

```text
MechanismGraph (frozen dataclasses, exact Fraction parameters)
   │
   ├── 1. Z3 QF_LRA Screen (formalchemgen/screen.py)
   │      • 7D SI port typing, carrier & required-driver check
   │      • Exact integer E·S = 0 (elements, sites, charge) & surface simplex structure
   │      • Exact parameter bounds & Z3 QF_LRA linear feasibility
   │
   ├── 2. Lean v4.36.0 Dual-File Certificate & Kernel Audit (formalchemgen/certificate.py)
   │      • <Prefix>Statement.lean (locked) + <Prefix>Proof.lean (editable proof script)
   │      • Provenance, graph/spec SHA-256 lock, canonical regeneration, isolated `lean` build
   │      • Kernel Expr.const type binding, no axiom/opaque decls, CollectAxioms audit
   │
   ├── 3. Deterministic String Diagrams (formalchemgen/diagram.py)
   │      • Canonical JSON + Graphviz DOT + zero-external-dependency pure-Python SVG
   │
   └── 4. Stiff 2D Microkinetic ODE Verification (formalchemgen/simulate.py)
          • Independent (θ_vac, θ_H) Radau integration with analytical Jacobian
          • 4 analytic/directional anchors, simplex invariance, multi-start convergence
```

See [docs/architecture_v0.1.md](docs/architecture_v0.1.md) for the complete mathematical specification, Python API contract reference, certificate security model, and `ChemPaperLib` interoperability specification.

---

## Worked Example: Electrocatalytic HER Surface Microkinetics

The `v0.1` MVP models fully reversible Hydrogen Evolution Reaction (HER) surface microkinetics over 5 species (`vac`, `H_ads`, `H_plus`, `e_minus`, `H2`) and 3 reversible elementary steps (Volmer, Heyrovsky, Tafel) with unit reservoir activities and site-normalized rates.

Starting from two verified parent mechanisms—**`VolmerHeyrovsky`** (`bv_drive` → `volmer_step` → `heyrovsky_step`) and **`LangmuirTafel`** (`thermal_drive` → `langmuir_adsorption` → `tafel_recombination`)—FormalChemGen derives three candidate mechanisms via pure, port-checked graph operators:

| Candidate | Operator | Parent(s) | Structural Transformation |
| --- | --- | --- | --- |
| **`VHT`** | `Addition` | `VolmerHeyrovsky` | Attaches a parallel reversible `tafel_recombination` branch wired from `volmer_step` coverages |
| **`VH_Asymmetric`** | `Substitution` | `VolmerHeyrovsky` | Port-preserving replacement of `bv_drive` with an asymmetric Butler–Volmer drive ($\alpha_V = 7/20$, $\alpha_H = 1/2$) |
| **`VT`** | `Crossover` | `VolmerHeyrovsky`, `LangmuirTafel` | Replaces `heyrovsky_step` with donor `tafel_recombination`, rewiring coverages and inheriting donor parameters (`kT`, `kmT`) |

Every parent and derived candidate passes through five verification and analysis stages:

1. **Z3 (`QF_LRA`) Dimensional, Conservation & Domain Screening (`formalchemgen/screen.py`):**
   Validates port compatibility against 7D SI exponents aligned with `ChemPaperLib.Foundations.Units.BaseDimension` (`length`, `mass`, `time`, `current`, `temperature`, `amount`, `luminousIntensity`), checks exact integer element/site/charge conservation $E S = 0$ and surface simplex preservation, verifies exact `Fraction` parameter bounds against `KineticModelSpec`, and checks linear domain and wire-equality feasibility in Z3 `QF_LRA` with minimized unsatisfiable cores.
2. **Lean `v4.36.0` Dual-File Certificate & Kernel Audit (`formalchemgen/certificate.py`):**
   Generates a locked `<Prefix>Statement.lean`, an editable `<Prefix>Proof.lean`, and `certificate_manifest.json` binding all five HER obligations (`element_charge_balanced`, `port_dimensions_consistent`, `bv_rates_positive_and_ratio`, `simplex_inward_boundary`, `steady_state_in_simplex_and_root`). Verification enforces provenance matching, canonical graph/spec SHA-256 locks, non-bypassable deterministic statement regeneration, direct zero-`lake`-write `lean` compilation in an isolated temporary directory, kernel `Expr.const` type-binding checks (forbidding `axiomInfo`/`opaqueInfo`), and exhaustive `Lean.collectAxioms` auditing restricted to `{propext, Classical.choice, Quot.sound}`.
3. **Deterministic String Diagram Export (`formalchemgen/diagram.py`):**
   Renders canonical JSON, Graphviz DOT, and native SVG directly from `MechanismGraph` using only the Python standard library (zero external `dot` binary required), including port dimensions, reaction equations, mutation highlights, and screening/certificate status badges.
4. **Stiff 2D Microkinetic ODE Verification (`formalchemgen/simulate.py`):**
   Integrates the independent 2D surface state $(\theta_{\text{vac}}, \theta_H)$ using `scipy.integrate.solve_ivp(..., method="Radau")` with an analytical Jacobian and terminal simplex-exit event across multiple initial coverages (`0.05`, `0.50`, `0.95`), verifies four analytic and directional anchors (limiting Volmer–Tafel root, detailed-balance equilibrium at $\eta = 0$, cathodic polarization response, and asymmetric $\alpha_V$ coverage shift), enforces mixed absolute + relative steady-state tolerances (`1e-6 + 1e-6 * |pred|`), and automatically performs a single stiff tolerance tightening retry (`(1e-9, 1e-12)` → `(1e-12, 1e-14)`) when needed.
5. **Verification Benchmarks (`benchmarks/`):**
   - `benchmarks/connection_screen.py`: 6-case port, quantity-kind, domain-disjointness, and missing-driver screening benchmark asserting exact `status`, `failed_check_id`, and 5-check ordering.
   - `benchmarks/mutation_benchmark.py`: 16-case benchmark (`1 baseline + 14 single-point faults + 1 equivalent proof rewrite control`) exercising screening rejections, certificate tamper/bypass rejections, numerical ODE rejections, and an admissible proof-only rewrite control.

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

`formalchemgen/diagram.py` renders native SVG directly in pure Python and exports Graphviz `.dot` text by default without invoking any external `dot` binary. If you want to render exported `.dot` files to PNG or PDF separately, use your system's Graphviz `dot` command directly.

### Run the HER MVP Pipeline & Benchmarks

Point `FORMALCHEM_ROOT` to your prebuilt `FormalChem` checkout (or pass `--formalchem-root <path>` to the scripts that invoke Lean):

```bash
export FORMALCHEM_ROOT=/path/to/FormalChem

# 1. End-to-end HER composition, screening, Lean v4.36.0 certification, diagrams, and ODE validation
#    CLI flags: --output-dir <DIR>, --formalchem-root <PATH>, --json
python examples/her_composition/run_her_mvp.py
python examples/her_composition/run_her_mvp.py --output-dir ./her_mvp_out --json

# 2. 6-case Z3 / typed-port screening benchmark
#    CLI flags: --json
python benchmarks/connection_screen.py
python benchmarks/connection_screen.py --json

# 3. 16-case mutation benchmark (1 baseline + 14 single-point faults + 1 equivalent proof rewrite control)
#    CLI flags: --formalchem-root <PATH>, --json
python benchmarks/mutation_benchmark.py
python benchmarks/mutation_benchmark.py --json
```

---

## Verification Boundaries & Trust Model

- **Z3 Screen Is Necessary, Not Sufficient:** A screening status of `linear_relaxation_feasible` confirms structural port typing, exact integer conservation ($E S = 0$), parameter bounds, and linear domain feasibility under `QF_LRA`. It is **not** a global nonlinear proof of kinetic or thermodynamic correctness.
- **Native SVG Default:** `formalchemgen.diagram` renders deterministic JSON, Graphviz `.dot` text, and pure-Python native SVG without calling an external `dot` binary (system Graphviz `dot` is only needed if you separately convert `.dot` to PNG/PDF).
- **Lean Trusted Computing Base:** Certificate auditing trusts the host Lean `v4.36.0` kernel/toolchain and the prebuilt `FormalChem` baseline whose exact Git commit, dirty status, `lean-toolchain`, `lake-manifest.json` SHA-256, and `ChemPaperLib.olean` SHA-256 are recorded in `certificate_manifest.json`.
- **Proof $\neq$ Empirical Truth:** In accordance with [AI-POLICY.md](AI-POLICY.md), Lean verification establishes logical consistency with declared physical assumptions (such as unit reservoir activities and idealized Langmuir/Butler–Volmer kinetics); empirical physical accuracy always requires independent simulation and experimental validation.

---

## Repository Layout

```text
FormalChemGen/
├── README.md
├── LICENSE                            # Apache-2.0
├── AI-POLICY.md                       # Immutable statement & verifier integrity policy
├── CONTRIBUTING.md
├── CITATION.cff
├── pyproject.toml                     # Python >=3.11 package metadata (v0.1.0)
├── formalchemgen/
│   ├── __init__.py                    # Top-level 16 schema types, 9 PEP 562 lazy operations & version
│   ├── schema.py                      # Frozen contracts, 7D SI dimensions, HER kinetics, status/check IDs
│   ├── her_models.py                  # HER species, baseline spec, VolmerHeyrovsky & LangmuirTafel parents
│   ├── screen.py                      # Port typing, E·S = 0 conservation, simplex & Z3 QF_LRA screening
│   ├── mutate.py                      # Pure Addition, Substitution & Crossover graph operators
│   ├── certificate.py                 # Lean v4.36.0 dual-file generator & 6-stage kernel auditor
│   ├── diagram.py                     # Deterministic JSON, Graphviz DOT & pure-Python native SVG renderer
│   └── simulate.py                    # SciPy 2D stiff Radau ODE verifier, anchors & polarization sweep
├── benchmarks/
│   ├── connection_screen.py           # 6-case port & Z3 linear-domain screening benchmark
│   └── mutation_benchmark.py          # 16-case benchmark (1 baseline + 14 faults + 1 proof-rewrite control)
├── examples/
│   └── her_composition/
│       └── run_her_mvp.py             # End-to-end HER compositional discovery & verification script
└── docs/
    └── architecture_v0.1.md           # Public architecture, API contract & security specification
```

---

## Attribution & Comparison with FormalGen

FormalChemGen is directly inspired by the compositional formalization, mutation, and tamper-resistant verification paradigm introduced by [**lamm-mit/FormalGen**](https://github.com/lamm-mit/FormalGen) (*Marom & Buehler, arXiv:2611.41809*, Apache-2.0), adapted and specialized for chemical reaction networks and electrocatalysis on top of `ChemPaperLib`:

| Aspect | lamm-mit/FormalGen (Reference) | FormalChemGen (`v0.1`) |
| --- | --- | --- |
| **Domain Foundation** | General physics/mechanics formalization and compositional model discovery | Chemistry & electrocatalysis built read-only on `FormalChem / ChemPaperLib` (7D SI `BaseDimension`, $E S = 0$ stoichiometry, surface simplex, Butler–Volmer) |
| **Pre-Proof Screening** | Typed interface composition & constraint screening | Exact 7D SI port typing, integer element/site/charge conservation ($E S = 0$), surface simplex invariance check, exact `Fraction` parameter bounds, and Z3 `QF_LRA` feasibility |
| **Certificate Verification** | Locked statement / editable proof separation with axiom checks | Dual-file Lean `v4.36.0` certificates with canonical statement regeneration, SHA-256 + graph/spec locks, zero-`lake`-write isolated `lean` compilation, kernel `Expr.const` binding, forbidden `axiom`/`opaque` scan, and exhaustive `CollectAxioms` audit |
| **Diagram & Numerical Feedback** | Compositional wiring visualization and numerical evaluation | Deterministic JSON + DOT + zero-dependency pure-Python native SVG; independent 2D stiff `Radau` ODE integration with analytical Jacobian, 4 analytic anchors, and two-tier tolerance retry |

---

## Related Repositories & Documentation

- **Core Lean 4 Chemistry Foundation:** [FormalChem/FormalChem](https://github.com/FormalChem/FormalChem) (`ChemPaperLib`)
- **Architecture & API Specification:** [docs/architecture_v0.1.md](docs/architecture_v0.1.md)
- **Verification Integrity Policy:** [AI-POLICY.md](AI-POLICY.md)
- **Contributing Guidelines:** [CONTRIBUTING.md](CONTRIBUTING.md)
- **Inspiration & Reference (Apache-2.0):** [lamm-mit/FormalGen](https://github.com/lamm-mit/FormalGen) (`arXiv:2611.41809`)

## License

Released under the **Apache License 2.0** (see [LICENSE](LICENSE)).
