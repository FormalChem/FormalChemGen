# Governance

This document defines the open research governance model, cross-repository boundaries, review workflow, stability tiers, and contract-migration rules for **FormalChemGen**.

---

## 1. Ecosystem Boundary (Zero-Overlap Ownership)

FormalChemGen operates inside a strict four-component FormalChem ecosystem with zero overlap in ownership:

| Repository / Layer | Owned Scope | Explicit Non-Goals & Interface Boundary |
| --- | --- | --- |
| [**FormalChem/chemlib**](https://github.com/FormalChem/chemlib) (`v0.5.0`, `Chemlib` core + optional `ChemlibAlpha` incubation) | Pure Lean 4 mathematical chemistry foundations (`136` compiled modules across 16 subdomains: 7D SI units, stoichiometry, thermodynamics, kinetics, electrochemistry, surface & catalysis, chemical engineering, biochemistry, spectroscopy & photochemistry, statistical mechanics, polymer & soft matter, materials, nuclear, organic/inorganic, quantum, computational, analytical, environmental, and compositional network formalisms). | Zero Python, SMT, or numerical solver dependencies. Consumed strictly **read-only** by `FormalChemGen` via prebuilt `.olean` artifacts; `FormalChemGen` never invokes `lake` or writes into upstream checkouts. |
| [**FormalChem/FormalChem**](https://github.com/FormalChem/FormalChem) | Paper-specific Lean 4 formalizations built on `chemlib` and the historical `v0.4` `ChemPaperLib` baseline. | Not duplicated inside `FormalChemGen`; supported read-only via split-repo `.lake/packages/chemlib` and legacy `ChemPaperLib` detection in `lean_backend.py`. |
| **FormalChemGen** (this repository, `v1.0.0`) | Open-ended Python engine for typed chemical IR (`ir.py`), declarative morphism catalogs (`catalog.py`), domain-branch-free composition and monotonicity bridge synthesis (`compose.py`), Z3 `QF_LRA` screening (`screen.py`), compositional Lean `v4.36.0` certificate generation and kernel auditing (`lean_kernel.py`), memory-locked proof repair (`repair.py`), pure-`Fraction` and $n$-D Krawczyk interval solvers (`intervals.py`, `krawczyk.py`), deterministic diagrams (`diagram.py`), pluggable backends (`backends.py`), budgeted multi-generation discovery (`discover.py`), and `FormalChemLab` contract adaptation (`lab_bridge.py`). | Does not host reusable upstream Lean chemistry libraries (those belong in `FormalChem/chemlib`) and does not own raw experimental hardware control, safety compilation, or laboratory instrumentation pipelines (those belong in `FormalChemLab`). |
| **FormalChemLab** | Experimental data curation, empirical uncertainty characterization, contrapositive falsification campaigns, protocol safety compilation, and online laboratory safety guardrails. | Interoperates with `FormalChemGen` strictly through immutable content-addressed JSON sidecar contracts (`system_ref@2`, read-only historical `mechanism_ref@1`, `parameter_interval@1`, `observable_observation@1`, `model_discrepancy_cert@1`, `discrimination_task@1`, `discrimination_result@1`) verified by `lab_canonical_sha256`, with zero runtime import coupling. |

Contributions that cross these boundaries must be routed to the owning repository rather than duplicated here.

---

## 2. Roles and Equal-Track Review

FormalChemGen recognizes three community roles:

- **Contributors:** Anyone submitting issues, RFCs, pull requests, catalog morphisms, evaluator backends, benchmarks, or documentation improvements.
- **Independent Reviewers:** Community members or maintainers who did not author a change and evaluate it against the short-circuit checklists in [`review/rubrics/`](review/rubrics/README.md).
- **Maintainers:** Stewards responsible for repository health, release tagging, enforcing the trust boundaries in [`DECISION_MAKING.md`](DECISION_MAKING.md) and [`AI-POLICY.md`](AI-POLICY.md), and merging reviewed pull requests.

### Equal-Track Pull Request Workflow

Maintainers and external contributors—including workflows using AI assistance—follow the **exact same public pull request and independent review track**:

1. All substantive changes land through pull requests against the default branch with verifiable benchmark execution records.
2. Changes to the IR, certificate generators, kernel auditors, lexical guards, composition/screening engines, interval/Krawczyk solvers, or `FormalChemLab` contracts require independent review using [`review/rubrics/`](review/rubrics/README.md).
3. Maintainers do not bypass review rubrics, axiom checks, linter checks, or regression benchmarks.
4. AI-assisted contributions carry no special exemptions and no reduced evidentiary bar. A human contributor or maintainer remains accountable for every line submitted, and all constraints of [`AI-POLICY.md`](AI-POLICY.md) apply without exception.

---

## 3. Module Stability Tiers (`v1.0.0`)

Repository components are classified into three stability tiers to clarify compatibility expectations:

### Tier A — Stable Core Contracts, Verifier Surface & Exact Arithmetic
- Exact serialization, identifier guards, and 7D SI dimensional algebra (`formalchemgen/canonical.py`, `formalchemgen/units.py`).
- Frozen open chemical IR, closed 11-node `LeanTerm` AST, `ComposedSystem`, `structural_sha256`, `ProofBundle`, and `DiscoveryRun` (`formalchemgen/ir.py`).
- Read-only zero-`lake` `.olean` library discovery and per-module SHA-256 anchoring (`formalchemgen/lean_backend.py`).
- Compositional Lean `v4.36.0` certificate synthesis, lexical safety guard, isolated verification, exhaustive `CollectAxioms` auditing, and proof linting (`formalchemgen/lean_kernel.py`).
- Memory-byte-locked sandboxed proof-repair anti-tampering invariants (`formalchemgen/repair.py`).
- Exact pure-`Fraction` interval primitives and general $n$-dimensional Krawczyk enclosures (`formalchemgen/intervals.py`, `formalchemgen/krawczyk.py`).
- `FormalChemLab` `system_ref@2` + historical `mechanism_ref@1` contract validation, OED separation, and read-only falsification overlays (`formalchemgen/lab_bridge.py`).

Changes to Tier A interfaces require backward compatibility or an explicit versioned migration path approved under [`DECISION_MAKING.md`](DECISION_MAKING.md).

### Tier B — Declarative Catalog, Composition, Screening, Discovery & Reference Benchmarks
- Declarative morphism catalog loader and bundled cross-disciplinary catalog (`formalchemgen/catalog.py`, `formalchemgen/catalogs/chemlib_v05_core.yaml`).
- Domain-branch-free composition operators, multi-hop `BridgeLemma` synthesis, deterministic wiring diagrams, and Z3 `QF_LRA` screening (`formalchemgen/compose.py`, `formalchemgen/diagram.py`, `formalchemgen/screen.py`).
- Pluggable proposer/evaluator backends, budgeted multi-generation discovery, and top-level lazy exports (`formalchemgen/backends.py`, `formalchemgen/discover.py`, `formalchemgen/__init__.py`).
- Reference verification suite: the five `benchmarks/v1_*.py` benchmarks and `examples/v1_open_discovery/run_v1_discovery.py`.

Promotion of new catalog domains, backends, or discovery operators into Tier B requires passing all four adversarial rubrics in [`review/rubrics/`](review/rubrics/README.md) and adding deterministic regression coverage.

### Tier C — Experimental Extensions & Forward-Looking Roadmaps
- Experimental domain catalogs, live external LLM client adapters, exploratory OED campaigns, and forward-looking infrastructure tracked in [`roadmap/`](roadmap/README.md) (such as monoidal convex-subdiagram rewrite certificates, sparse Farkas witnesses, and live `FormalChemLab` Modules 2–5 integration).
- Experimental code must remain strictly isolated from Tier A/B digests and must never weaken existing certificate checks or benchmark baselines.

---

## 4. Semantic Versioning & `v0.5.0 → v1.0.0` Major Tier A Migration

FormalChemGen follows **Semantic Versioning** (`MAJOR.MINOR.PATCH`) as declared in `pyproject.toml`, `formalchemgen/__init__.py`, and `CITATION.cff`:

- **Patch releases (`1.x.Y`):** Bug fixes, tightened validation, documentation updates, and non-breaking compatibility improvements that preserve existing canonical digests and `system_ref@2` / `@1` contract shapes.
- **Minor releases (`1.X.0`):** Backward-compatible additions to the declarative catalog, new pluggable evaluator or proposer backends, additive optional sidecars, or additional verified benchmarks.
- **Major releases (`X.0.0`):** Breaking API, Tier A contract, or digest-baseline transitions.

### Declaration of `v0.5.0 → v1.0.0` Major (`1.0.0`) Tier A Contract Migration

In accordance with Sections 3–4 of this governance policy, **`v1.0.0` executes an explicit Major Tier A contract migration** from the five-family hardcoded `v0.1`–`v0.5.0` codebase to the open, domain-agnostic compositional architecture (`5` layers, `16` modules, `3,725` lines).

- **Historical Preservation:** The complete `v0.5.0` implementation—including all five hardcoded mechanism families (`her_surface`, `oer_surface`, `catalytic_reactor`, `nh3_thermal`, `nh3_electro`), deep NH3 joint falsification scripts, OED v3 / sequential OED suites, and legacy benchmarks—remains permanently preserved and reproducible at the git tag **[`v0.5.0`](https://github.com/FormalChem/FormalChemGen/tree/v0.5.0)** alongside historical architecture documents (`docs/architecture_v0.{1,2,3}.md`).
- **Contract & Module Migration Map (`v0.5.0` Tag $\to$ `v1.0.0`):**

| Legacy `v0.5.0` Component (Archived at Tag `v0.5.0`) | `v1.0.0` Replacement | Migration Notes |
| --- | --- | --- |
| `formalchemgen/schema.py` (`MechanismGraph`, family-specific 35-theorem map) | `canonical.py` + `units.py` + `ir.py` (`ComposedSystem`, 11-node `LeanTerm` AST, `ProofBundle`, `SystemRef`) | Replaces hardcoded mechanism-family schemas with an open typed-morphism IR and closed AST. |
| `certificate.py`, `cert_multidomain.py`, `cert_nh3.py`, `cert_nh3_kernel.py` | `lean_kernel.py` (+ upgraded `lean_backend.py`) | Replaces family-specific Lean templates with compositional Tier 1 / Tier 2a / Tier 2b certificates, lexical safety guard, per-module `.olean` SHA-256 anchoring, and `lint_proof_lean`. |
| `formalchemgen/mutate.py` | `formalchemgen/compose.py` | Generalizes `addition`, `substitution`, `crossover` with `seed_system`, `seq`, `par`, and automatic multi-hop `derive_monotone_bridges`. |
| `formalchemgen/krawczyk_interval.py` | `intervals.py` + `krawczyk.py` | Extracts pure-`Fraction` `sqrt`/`exp`/`log` (adding relative-scaled negative `exp`) and generalizes 2D Krawczyk to arbitrary $n$-D `solve_krawczyk` with Neumann sensitivities. |
| `her_models.py`, `oer_models.py`, `reactor_models.py`, `nh3_thermal_models.py`, `nh3_electro_models.py`, `nh3_deep_models.py`, `uncertainty.py`, `joint_falsification.py`, `oed_v3.py`, `sequential_oed.py`, `simulate.py`, `sim_multidomain.py` | `catalog.py` + `catalogs/chemlib_v05_core.yaml` + `backends.py` | Retired from core package; domain laws live declaratively in YAML catalogs backed by compiled `chemlib@v0.5.0` modules, with pluggable `SimulationBackend` / `IntervalEvaluatorBackend` registration. |
| `mechanism_ref@1` (`lab_bridge.py`) | `system_ref@2` (with read-only historical `mechanism_ref@1` compatibility in `lab_bridge.py`) | Open `domain_tag`, `system_ref_id = "fcg:" + system_sha256`, `producer_version`; `validate_lab_contract`, `validate_lab_bundle`, and `apply_falsification_feedback` remain backward-compatible with archived `mechanism_ref@1` records. |

### Ongoing Contract & Digest Stability Principles (`v1.x`)

1. **No Silent Digest Drift:** Changes altering `canonical_sha256()`, `structural_sha256()`, `certificate_manifest.json` provenance fields (including `imported_module_olean_sha256`), or `input_digests` must be declared explicitly in release notes and accompanied by compatibility assertions.
2. **Versioned Sidecar Stability:** `system_ref@2` and existing `@1` `FormalChemLab` sidecar schemas are frozen at their declared version suffixes. Incompatible changes require a coordinated new schema version.
3. **Read-Only Upstream Transitions:** Upstream Lean library transitions must remain strictly read-only, fail closed on missing sentinels or `.olean` conflicts, and never invoke `lake`.
4. **Honest Deprecation:** Deprecated aliases or legacy sidecars remain documented with explicit migration paths before removal in a subsequent Major release.

---

## 5. Related Governance Documents

- [DECISION_MAKING.md](DECISION_MAKING.md) — Tiered approval rules and hard-boundary change controls.
- [AI-POLICY.md](AI-POLICY.md) — Mandatory constraints on AI-assisted discovery, verification, and empirical claims.
- [CONTRIBUTING.md](CONTRIBUTING.md) — Contributor workflow and `v1.0.0` pre-submission checklist.
- [review/rubrics/README.md](review/rubrics/README.md) — Short-circuit multi-angle adversarial review protocol.
- [roadmap/README.md](roadmap/README.md) — Thematic engineering roadmaps and proposal process.
