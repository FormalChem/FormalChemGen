# FormalChemGen

**FormalChemGen** is an open-ended chemical compositional generation, structured mutation, Lean `v4.36.0` compositional certificate verification, dual-mode proof repair, exact rational & Krawczyk interval propagation, and multi-generation automated discovery engine built on [**FormalChem/chemlib (`v0.5.0`)**](https://github.com/FormalChem/chemlib)—maintaining a strict zero-overlap boundary with `FormalChem/chemlib`, [**FormalChem/FormalChem**](https://github.com/FormalChem/FormalChem), and `FormalChemLab`.

> **Status (`v1.0.0` — Open Compositional Discovery Architecture):** `v1.0.0` retires the five hardcoded mechanism-family modules from `v0.1`–`v0.5` (preserved in full under the [`v0.5.0`](https://github.com/FormalChem/FormalChemGen/tree/v0.5.0) archive tag) and converges the entire engine into **5 acyclic layers and 16 Python modules (3,725 lines, a 62.4% reduction from 9,901 lines in `v0.5.0`)**. It discovers all **136 compiled `chemlib@v0.5.0` modules** without invoking `lake`, ships a declarative **50-morphism cross-disciplinary catalog** spanning **16 `chemlib` subdomains** and **36 modules**, synthesizes arbitrary-length Lean `v4.36.0` monotonicity bridge certificates alongside exact 7D SI dimensional and stoichiometric checks, supports pluggable rule-based and LLM proposers/repairers under strict sandbox isolation, provides a general $n$-dimensional pure-`Fraction` Krawczyk solver with Neumann sensitivities, and interoperates with `FormalChemLab` via the open `system_ref@2` contract (with read-only backward compatibility for historical `mechanism_ref@1` sidecars).

---

## Paradigm Shift in `v1.0.0`

Aligned with the open-ended compositional discovery model of [**lamm-mit/FormalGen**](https://github.com/lamm-mit/FormalGen), `FormalChemGen v1.0.0` separates **domain knowledge** (compiled Lean `chemlib` theorems and declarative YAML morphism catalogs) from **domain-agnostic discovery and verification**:

- **Five-Layer, 16-Module Acyclic Core (`3,725` lines):** Zero circular imports and zero domain-specific branches in composition, screening, kernel certification, repair, or discovery (`formalchemgen/`). Legacy five-family domain modules remain permanently accessible at git tag `v0.5.0`.
- **Zero-`lake` Discovery of All 136 `chemlib@v0.5.0` Modules (`lean_backend.py`):** Scans precompiled `.olean` trees read-only via `O_NOFOLLOW` traversal across three layouts—standalone `chemlib`, split-repo `.lake/packages/chemlib`, and legacy `v0.4` `ChemPaperLib`—while reading `lakefile.toml` to exclude auxiliary roots (such as `LintAll`), preventing full-path leaf-name collisions (e.g., dual `ArrheniusLaw` and `DetailedBalance` modules), rejecting cross-directory `.olean` conflicts, and anchoring a per-module SHA-256 digest (`imported_module_olean_sha256`) for every imported module in `certificate_manifest.json`.
- **Declarative Cross-Disciplinary Morphism Catalog (`catalog.py`, `catalogs/chemlib_v05_core.yaml`):** Encodes **50 typed chemical morphisms** (**36 primary laws + 14 connectors and specializations**) across **16 `chemlib` subdomains** and **36 compiled modules**, indexed inversely by `(Dimension7D, quantity_kind)` (with optional `carrier` filtering) so `seq`, `par`, `addition`, `substitution`, and `crossover` compose laws across disciplines with zero domain-hardcoded rules.
- **Two-Tier Compositional Lean `v4.36.0` Certificates & Dual-Mode Sandboxed Repair (`lean_kernel.py`, `repair.py`):**
  - **Tier 1 (`structural`):** Automatically synthesizes 7D SI wire dimensional equalities (`Foundations.Units`), optional exact integer element/site/charge conservation (`Foundations.Stoichiometry.ElementBalanced` when species and reactions are declared), and arbitrary-length `BridgeLemma` monotonicity chains (`StrictMono`/`StrictAnti`/`StrictMonoOn`/`StrictAntiOn`) with zero `sorry`, standard axioms only (`propext`, `Classical.choice`, `Quot.sound`), and zero `weak.linter.mathlibStandardSet` warnings on generated `Proof.lean`.
  - **Tier 2 (`emergent_auto` / `emergent_ref`):** Explicitly distinguishes algebraic obligations discharged automatically via `hint_tactics` or `OfflineTacticProver` (**Tier 2a**, `emergent_auto`) from deeper analysis obligations proved via `statement_sha256`-locked reference proofs or a pluggable `LLMProofRepairer` (**Tier 2b**, `emergent_ref`). Any unproved obligation is recorded honestly as `not_proved` and is strictly excluded from the verified Pareto front.
- **Three Cross-Subdomain Discovery Benchmarks & Anti-Degeneration Verification (`benchmarks/v1_cross_domain_discovery_benchmark.py`):**
  1. **Membrane–Particle Series Transport & Viscosity Anomaly (`transport`):** Composes Stokes–Einstein diffusion, membrane conductance, Smoluchowski / Collins–Kimball particle uptake, and series uptake resistance across polymer/soft matter, chemical engineering, and kinetics.
  2. **Electrode Kinetics Fixed-Potential Temperature Derivative & $\ln Q$ Cancellation (`electrode`):** Composes chemical equilibrium, Nernst potential, Tafel slope, Tafel activation barrier, and Eyring / Arrhenius rate laws across thermodynamics, electrochemistry, and kinetics.
  3. **Ligand-Binding Fluorescence Anisotropy Crossing (`binding`):** Composes first-order ligand decay, Adair 1-site / 2-site binding occupancy, and Perrin mixture fluorescence anisotropy across kinetics, biochemistry, and spectroscopy/photochemistry.
  - **Anti-Degeneration Guarantee:** All six target cross-domain topologies (each spanning $\ge 3$ subdomains) are reconstructed automatically from seeds and the declarative catalog by the domain-branch-free `RuleBasedProposer`—verified by exact `structural_sha256` match—before passing Lean `v4.36.0` certification, zero-warning linting, exact rational Krawczyk bounds, and independent SciPy numerical checks.
- **General $n$-D Krawczyk Intervals & Open `system_ref@2` Lab Bridge (`intervals.py`, `krawczyk.py`, `lab_bridge.py`):** Pure-`Fraction` outward-rounded interval arithmetic (`RatInterval`, `sqrt_interval`, relative-scaled negative-exponent `exp_rat_bounds`, `log_rat_bounds`) under shared `Budget` limits, general $n$-dimensional Krawczyk unique-root enclosures with Neumann-series implicit sensitivities, open `system_ref@2` sidecars with read-only historical `mechanism_ref@1` compatibility, verbatim non-normalized external rational digests, and read-only empirical falsification overlays (`certificates_untouched=True`).

---

## Architecture & Ecosystem Layering

FormalChemGen maintains a strict zero-overlap separation across the FormalChem ecosystem (pinned to Lean `v4.36.0`; see [docs/architecture_v1.0.md](docs/architecture_v1.0.md), [GOVERNANCE.md](GOVERNANCE.md), and [DECISION_MAKING.md](DECISION_MAKING.md)):

- **[`FormalChem/chemlib`](https://github.com/FormalChem/chemlib) (`v0.5.0`, Core Lean 4 Mathematical Chemistry Library):** Owns reusable, kernel-verified mathematical chemistry foundations across 16 subdomains (`136` compiled `.olean` modules in `Chemlib` core, plus optional `ChemlibAlpha` incubation) with zero Python, SMT, or numerical solver dependencies. Consumed strictly **read-only** without invoking `lake`.
- **[`FormalChem/FormalChem`](https://github.com/FormalChem/FormalChem) (Lean 4 Paper Suite & Legacy `v0.4` Baseline):** Hosts paper-specific Lean formalizations built on `chemlib` and the historical `v0.4` `ChemPaperLib` layout.
- **`FormalChemGen` (`v1.0.0`, Python Open Discovery, Certification & Interval Engine):** Consumes prebuilt `.olean` artifacts read-only to represent typed chemical systems, compose and mutate them from declarative catalogs, screen linear and conservation constraints with Z3 `QF_LRA`, synthesize and audit compositional Lean `v4.36.0` certificates, repair proofs in a byte-locked sandbox, compute exact rational / Krawczyk enclosures, render deterministic wiring diagrams, and run budgeted multi-generation discovery.
- **`FormalChemLab` (Experimental Data, Falsification & Safety Companion):** Interoperates strictly via immutable content-addressed JSON sidecars (`system_ref@2`, historical `mechanism_ref@1`, `parameter_interval@1`, `observable_observation@1`, `model_discrepancy_cert@1`, `discrimination_task@1`, `discrimination_result@1`) with zero runtime import coupling.

```text
Layer 0 — Primitives & Read-Only Library Discovery
  canonical.py · units.py · intervals.py · krawczyk.py · lean_backend.py
       │
Layer 1 — Open Chemical IR & Closed 11-Node Lean AST
  ir.py  (TypedPort, ChemicalMorphism, ComposedSystem, MonotoneEdgeSpec,
          BridgeLemma, 11-node LeanTerm AST, ProofBundle, DiscoveryBudget, DiscoveryRun)
       │
Layer 2 — Declarative Catalog, Composition, Visualization & Screening
  catalog.py (+ catalogs/chemlib_v05_core.yaml: 50 morphisms, 16 subdomains, 36 modules)
  compose.py (seq, par, addition, substitution, crossover, derive_monotone_bridges)
  screen.py  (7D SI ports, optional E·S = 0, simplex_pool, Z3 QF_LRA minimal unsat core)
  diagram.py (deterministic canonical JSON, Graphviz DOT, pure-Python native SVG)
       │
Layer 3 — Lean v4.36.0 Kernel Security, Sandboxed Repair, Backends & Lab Bridge
  lean_kernel.py (AST render, lexical safety guard, per-module .olean SHA-256,
                  isolated compile, Expr.const type binding, CollectAxioms, mathlibStandardSet lint)
  repair.py      (memory byte lock, O_NOFOLLOW, atomic replace, OfflineTacticProver, LLMProofRepairer)
  backends.py    (RuleBasedProposer, LLMProposer, ReplayLLMClient, RegistryEvaluatorBackend)
  lab_bridge.py  (system_ref@2 + historical @1, OED separation, read-only EmpiricalDiscoveryOverlay)
       │
Layer 4 — Budgeted Multi-Generation Discovery & Lazy Package Facade
  discover.py (dedup → Z3 screen → Lean verify/repair → evaluate → verified-only Pareto front)
  __init__.py (PEP 562 lazy public exports)
```

For full technical details, see **[docs/architecture_v1.0.md](docs/architecture_v1.0.md)**. Earlier specifications ([docs/architecture_v0.3.md](docs/architecture_v0.3.md), [docs/architecture_v0.2.md](docs/architecture_v0.2.md), [docs/architecture_v0.1.md](docs/architecture_v0.1.md)) are retained strictly as historical archive references for the `v0.1`–`v0.5.0` codebase.

---

## Quick Start

### Prerequisites

- **Python** `>= 3.11`
- A local, prebuilt checkout of [**FormalChem/chemlib (`v0.5.0`)**](https://github.com/FormalChem/chemlib) compiled on Lean `v4.36.0` (with `.lake/build/lib/lean/Chemlib.olean` and all 136 compiled modules). `FormalChemGen` resolves the library root in the following precedence order without ever running `lake`:
  1. Explicit `--formalchem-root <PATH>` CLI flag (or `formalchem_root=` keyword argument);
  2. `export CHEMLIB_ROOT=/path/to/chemlib`;
  3. `export FORMALCHEM_ROOT=/path/to/FormalChem` (supports both split-repo `.lake/packages/chemlib/.lake/build/lib/lean/Chemlib.olean` and legacy `v0.4` `.lake/build/lib/lean/ChemPaperLib.olean`);
  4. Adjacent sibling checkout `../chemlib` (when `Chemlib.olean` is present), falling back to `../FormalChem`.
- The Lean `v4.36.0` executable installed via `elan` (or configured explicitly via `LEAN_BIN`).

### Installation

```bash
git clone https://github.com/FormalChem/FormalChemGen.git
cd FormalChemGen
python -m venv .venv
source .venv/bin/activate
pip install -e .
```

### Run the `v1.0.0` Open Discovery CLI Demo

`examples/v1_open_discovery/run_v1_discovery.py` evolves typed cross-domain extensions from a `nernst` seed over two generations, certifies accepted candidates in Lean `v4.36.0`, and exports deterministic `summary.json` plus `diagram.{svg,dot,json}` artifacts for every Pareto-optimal system:

```bash
export CHEMLIB_ROOT=/path/to/chemlib

# Full end-to-end discovery with Lean v4.36.0 certificate verification
# CLI flags: --output-dir <DIR> (required), --formalchem-root <PATH>, --skip-certificates, --json
python examples/v1_open_discovery/run_v1_discovery.py --output-dir ./v1_demo_out

# Emit canonical DiscoveryRun JSON directly to stdout
python examples/v1_open_discovery/run_v1_discovery.py --output-dir ./v1_demo_out --json

# Explicit library root override or fast structural-only run without Lean compilation
python examples/v1_open_discovery/run_v1_discovery.py --output-dir ./v1_demo_out --formalchem-root /path/to/chemlib
python examples/v1_open_discovery/run_v1_discovery.py --output-dir ./v1_demo_out --skip-certificates
```

### Run All Five `v1.0.0` Verification Benchmarks

All five benchmark scripts share the uniform CLI interface `--formalchem-root <PATH>` and `--json`:

```bash
export CHEMLIB_ROOT=/path/to/chemlib

# 1. Kernel security, lexical guards, per-module .olean drift, symlink rejection & offline tactic repair
python benchmarks/v1_kernel_security_benchmark.py

# 2. 136-module discovery, 3 layouts + conflict rejection, 50-morphism catalog, composition,
#    Z3 QF_LRA minimal unsat core, deterministic diagrams & 3 multi-hop monotonicity bridge chains
python benchmarks/v1_catalog_compose_screen_benchmark.py

# 3. Pure-Fraction sqrt/exp/log & budgets, 1D/2D/3D Krawczyk + Neumann sensitivities,
#    system_ref@2 & historical @1 contracts, OED separation & read-only empirical overlays
python benchmarks/v1_lab_interval_benchmark.py

# 4. Anti-degeneration open discovery of 6 cross-domain topologies across transport, electrode &
#    binding studies, Lean v4.36.0 certification with 0 lint warnings & Krawczyk/SciPy checks
python benchmarks/v1_cross_domain_discovery_benchmark.py

# 5. Deterministic offline replay of LLMProposer, LLMProofRepairer, not_proved Pareto exclusion
#    and mid-repair statement tamper rejection
python benchmarks/v1_llm_replay_benchmark.py

# Any benchmark accepts --formalchem-root <PATH> and --json, e.g.:
python benchmarks/v1_kernel_security_benchmark.py --formalchem-root /path/to/chemlib --json
```

---

## Governance, Roadmaps & Adversarial Review

FormalChemGen operates under an open research governance model with explicit stability tiers and short-circuit adversarial review checklists:

- **[GOVERNANCE.md](GOVERNANCE.md):** Ecosystem zero-overlap boundaries, equal-track public PR workflow, `v0.5.0 → v1.0.0` Major Tier A contract migration map, and module stability tiers.
- **[DECISION_MAKING.md](DECISION_MAKING.md):** Tiered approval rules (routine fixes, RFCs, and no-silent-edit hard-boundary changes) enforcing [AI-POLICY.md](AI-POLICY.md).
- **[AI-POLICY.md](AI-POLICY.md):** Mandatory separation between candidate generation, formal Lean verification, and empirical validation—including untrusted LLM input isolation, memory byte locks, and standard-axiom enforcement.
- **[review/rubrics/](review/rubrics/README.md):** Short-circuit multi-angle adversarial review checklists covering [certificate soundness & kernel security](review/rubrics/01-certificate-soundness.md), [physical, dimensional & compositional fidelity](review/rubrics/02-physical-kinetic-fidelity.md), [exact rational intervals, Krawczyk & empirical verdicts](review/rubrics/03-interval-and-discrepancy.md), and [public hygiene & reproducibility](review/rubrics/04-public-hygiene-and-reproducibility.md).
- **[roadmap/](roadmap/README.md):** Thematic roadmaps covering the completed [`chemlib@v0.5.0` migration](roadmap/chemlib-v05-migration.md), [monoidal diagram rewriting & sparse Farkas proofs](roadmap/monoidal-diagram-rewriting.md), and [multiscale `FormalChemLab` OED integration](roadmap/multiscale-oed-bridge.md).
- **[CONTRIBUTING.md](CONTRIBUTING.md):** Contributor scope, `v1.0.0` benchmark checklist, and rubric entry points.

---

## Verification Boundaries & Trust Model

- **Closed AST & Zero Untrusted Proof Directives:** Generated `Statement.lean` files are rendered strictly from the 11-node frozen `LeanTerm` AST with construction-time identifier validation (`check_lean_ident`). Both `Statement.lean` and `Proof.lean` pass `check_proof_source_safety`, which strips comments, reverse-checks imports against the manifest bundle, and rejects `macro`, `elab`, `syntax`, `unsafe`, `native_decide`, `axiom`, `opaque`, metaprogramming commands, and non-whitelisted `set_option` directives (allowing only `set_option maxHeartbeats <N> in`).
- **Two-Tier Certificate Honesty (`structural` vs. `emergent_auto` / `emergent_ref`):** Tier 1 structural obligations (7D SI wire dimensions, optional `ElementBalanced` stoichiometry, and `BridgeLemma` monotonicity chains) are synthesized and proved directly from `ComposedSystem`. Tier 2 obligations are separated into `emergent_auto` (algebraic tactics) and `emergent_ref` (`statement_sha256`-locked reference proofs or `LLMProofRepairer`). Unproved obligations report `not_proved` and never enter `DiscoveryRun.pareto_front`.
- **Per-Module `.olean` Provenance & Standard Axioms Only:** Every accepted certificate compiles in a fresh `tempfile.TemporaryDirectory`, checks exact module ownership and `Expr.const` type binding, audits **every** declaration in both `Statement` and `Proof` modules via `CollectAxioms` against `{propext, Classical.choice, Quot.sound}`, and verifies exact SHA-256 hashes for the core sentinel, optional `ChemlibAlpha.olean`, `lake-manifest.json`, and every imported module `.olean` (`imported_module_olean_sha256`).
- **Z3 `QF_LRA` Screen Is Necessary, Not Sufficient:** `screen_system` enforces typed port alignment, single-driver wires, optional integer $E \cdot S = 0$ conservation, conserved `simplex_pool` invariants, parameter bounds, and exact rational linear feasibility (returning a minimal `unsat_core` on conflict), not global nonlinear dynamical validity.
- **Exact Rational Intervals $\neq$ Lean Kernel Proof:** `export_model_discrepancy_cert` defaults `checker_backend="python_interval"` to `proof_status="not_run"` and rejects `proof_status="verified"` without a Lean checker backend and an existing `.lean` certificate file.
- **Statistical Coverage $\neq$ Hard-Bound Falsification & Read-Only Overlays:** Disjointness against `expanded_uncertainty` or `standard_uncertainty` yields `inconsistent_at_coverage` and is never promoted to `falsified_hard_bound`. `apply_falsification_feedback` returns a read-only `EmpiricalDiscoveryOverlay` (`certificates_untouched=True`) without mutating any Lean certificate or `DiscoveryRun`.

---

## Repository Layout

```text
FormalChemGen/
├── README.md
├── LICENSE                                  # Apache-2.0
├── GOVERNANCE.md                            # Ecosystem boundaries, v1.0.0 Tier A migration & stability tiers
├── DECISION_MAKING.md                       # Tiered approvals & AI-POLICY enforcement
├── AI-POLICY.md                             # Untrusted LLM isolation, byte locks & verifier integrity
├── CONTRIBUTING.md                          # Contributor workflow & v1.0.0 benchmark checklist
├── CITATION.cff                             # v1.0.0 citation metadata
├── pyproject.toml                           # Python >=3.11 package metadata (v1.0.0)
├── formalchemgen/                           # 5 layers, 16 acyclic modules (3,725 lines)
│   ├── __init__.py                          # PEP 562 lazy public exports (v1.0.0)
│   ├── canonical.py                         # Exact Fraction coercion, Lean ident guard & canonical JSON/SHA-256
│   ├── units.py                             # 7D SI Dimension7D algebra, 29 SI constants & Lean rendering
│   ├── intervals.py                         # Pure-Fraction RatInterval, Budget, sqrt/exp/log outward enclosures
│   ├── krawczyk.py                          # General n-D Krawczyk unique-root enclosures & Neumann sensitivities
│   ├── lean_backend.py                      # Read-only zero-lake 3-layout .olean scanner & per-module SHA-256
│   ├── ir.py                                # Open chemical IR, 11-node LeanTerm AST, ProofBundle & DiscoveryRun
│   ├── catalog.py                           # Safe YAML loader, inverted port index & backend validation
│   ├── catalogs/
│   │   └── chemlib_v05_core.yaml            # 50 typed chemical morphisms across 16 chemlib subdomains & 36 modules
│   ├── compose.py                           # seq, par, addition, substitution, crossover & BridgeLemma synthesis
│   ├── diagram.py                           # Deterministic canonical JSON, Graphviz DOT & pure-Python SVG
│   ├── screen.py                            # 7D SI ports, optional E·S = 0, simplex_pool & Z3 QF_LRA unsat core
│   ├── lean_kernel.py                       # Statement/Proof render, lexical guard, isolated compile, audit & lint
│   ├── repair.py                            # Memory-locked proof-repair sandbox, OfflineTacticProver & LLMProofRepairer
│   ├── backends.py                          # RuleBasedProposer, LLMProposer, ReplayLLMClient & RegistryEvaluatorBackend
│   ├── lab_bridge.py                        # system_ref@2 + historical @1 validation, OED & EmpiricalDiscoveryOverlay
│   └── discover.py                          # Budgeted multi-generation discovery, Pareto ranking & artifact export
├── benchmarks/
│   ├── v1_kernel_security_benchmark.py      # Certificate integrity, lexical guards, .olean drift & tactic repair
│   ├── v1_catalog_compose_screen_benchmark.py # 136-module scan, catalog, composition, Z3 core & 3 bridge chains
│   ├── v1_lab_interval_benchmark.py         # Rational enclosures, 1D-3D Krawczyk, system_ref@2/@1, OED & overlays
│   ├── v1_cross_domain_discovery_benchmark.py # Anti-degeneration 6-topology discovery, Lean certs & SciPy checks
│   └── v1_llm_replay_benchmark.py           # Offline LLMProposer/LLMProofRepairer replay, not_proved & tamper tests
├── examples/
│   └── v1_open_discovery/
│       └── run_v1_discovery.py              # Deterministic cross-domain Nernst open discovery CLI demo
├── docs/
│   ├── architecture_v1.0.md                 # v1.0.0 open compositional discovery & verification architecture
│   ├── architecture_v0.3.md                 # Historical archive reference (v0.3)
│   ├── architecture_v0.2.md                 # Historical archive reference (v0.2)
│   └── architecture_v0.1.md                 # Historical archive reference (v0.1)
├── review/
│   └── rubrics/
│       ├── README.md                        # Short-circuit multi-angle adversarial review protocol
│       ├── 01-certificate-soundness.md      # AST, lexical guard, per-module .olean SHA-256, axioms & lint
│       ├── 02-physical-kinetic-fidelity.md  # 7D SI ports, E·S = 0, Z3 core, bridges & anti-degeneration
│       ├── 03-interval-and-discrepancy.md   # Pure-Fraction, n-D Krawczyk, system_ref@2/@1 & empirical overlays
│       └── 04-public-hygiene-and-reproducibility.md # Determinism, sanitization, read-only chemlib & CLI parity
└── roadmap/
    ├── README.md                            # Thematic roadmap index, status legend & proposal process
    ├── chemlib-v05-migration.md             # Completed chemlib@v0.5.0 136-module cutover & legacy retirement
    ├── monoidal-diagram-rewriting.md        # Deferred monoidal rewrite certificates & sparse Farkas proofs
    └── multiscale-oed-bridge.md             # Planned live FormalChemLab Modules 2-5 & domain catalog expansion
```

---

## Attribution & Comparison with FormalGen

FormalChemGen is directly inspired by the compositional formalization, structured mutation, and tamper-resistant verification paradigm introduced by [**lamm-mit/FormalGen**](https://github.com/lamm-mit/FormalGen) (*Marom & Buehler, arXiv:2611.41809*, Apache-2.0), adapted and extended for open-ended multi-domain chemistry on top of `FormalChem/chemlib`:

| Aspect | lamm-mit/FormalGen (Reference) | FormalChemGen (`v1.0.0`) |
| --- | --- | --- |
| **Domain Foundation** | General physics/mechanics formalization and compositional model discovery | Zero-`lake` auto-discovery of all **136 compiled `FormalChem/chemlib@v0.5.0` modules** plus a declarative **50-morphism** catalog spanning **16 chemical subdomains** (`chemlib_v05_core.yaml`) |
| **Composition & Screening** | Typed interface composition & constraint screening | Domain-branch-free `seq`/`par`/`addition`/`substitution`/`crossover` over `(Dimension7D, quantity_kind)` inverted indices, automatic multi-hop `BridgeLemma` monotonicity synthesis, optional exact $E \cdot S = 0$ & `simplex_pool` conservation, and Z3 `QF_LRA` minimal unsat cores |
| **Certificate & Repair** | Locked statement / editable proof separation with axiom checks | Closed 11-node `LeanTerm` AST, lexical safety guard, per-module `.olean` SHA-256 anchoring, isolated Lean `v4.36.0` compilation, `Expr.const` type binding, exhaustive `CollectAxioms` (standard 3 axioms only), 0-warning `mathlibStandardSet` linting, and memory-byte-locked sandboxed repair (`OfflineTacticProver` + `LLMProofRepairer`) with honest `not_proved` Pareto exclusion |
| **Intervals, Lab Bridge & Discovery** | Compositional wiring visualization and numerical evaluation | Pure-`Fraction` outward-rounded `sqrt`/`exp`/`log`, general $n$-D Krawczyk unique-root enclosures & Neumann sensitivities, `system_ref@2` + historical `@1` `FormalChemLab` contracts, OED separation matrices, read-only `EmpiricalDiscoveryOverlay` (`certificates_untouched=True`), pure-Python SVG/DOT/JSON diagrams, and budgeted multi-generation discovery (`RuleBasedProposer` + `LLMProposer`) |

---

## Related Repositories & Documentation

- **Core Lean 4 Chemistry Library (`v0.5.0`):** [FormalChem/chemlib](https://github.com/FormalChem/chemlib)
- **Lean 4 Paper Suite & Legacy `v0.4` Baseline:** [FormalChem/FormalChem](https://github.com/FormalChem/FormalChem)
- **Architecture Specification (`v1.0.0`):** [docs/architecture_v1.0.md](docs/architecture_v1.0.md)
- **Governance & Decision Making:** [GOVERNANCE.md](GOVERNANCE.md), [DECISION_MAKING.md](DECISION_MAKING.md), [AI-POLICY.md](AI-POLICY.md), [CONTRIBUTING.md](CONTRIBUTING.md)
- **Adversarial Review Rubrics:** [review/rubrics/README.md](review/rubrics/README.md)
- **Thematic Roadmaps:** [roadmap/README.md](roadmap/README.md)
- **Historical Architecture Specifications (`v0.1`–`v0.3` Archive):** [docs/architecture_v0.3.md](docs/architecture_v0.3.md), [docs/architecture_v0.2.md](docs/architecture_v0.2.md), [docs/architecture_v0.1.md](docs/architecture_v0.1.md)
- **Inspiration & Reference (Apache-2.0):** [lamm-mit/FormalGen](https://github.com/lamm-mit/FormalGen) (`arXiv:2611.41809`)

## License

Released under the **Apache License 2.0** (see [LICENSE](LICENSE)).
