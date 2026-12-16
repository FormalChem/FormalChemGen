# Governance

This document defines the open research governance model, cross-repository boundaries, review workflow, stability tiers, and contract-migration rules for **FormalChemGen**.

---

## 1. Ecosystem Boundary (Zero-Overlap Ownership)

FormalChemGen operates inside a strict four-component FormalChem ecosystem with zero overlap in ownership:

| Repository / Layer | Owned Scope | Explicit Non-Goals & Interface Boundary |
| --- | --- | --- |
| [**FormalChem/chemlib**](https://github.com/FormalChem/chemlib) (`v0.5.0`, `Chemlib` core + optional `ChemlibAlpha` incubation) | Pure Lean 4 mathematical chemistry foundations (`≥136` compiled modules across 16 subdomains: 7D SI units, stoichiometry, thermodynamics, kinetics, electrochemistry, surface & catalysis, chemical engineering, biochemistry, spectroscopy & photochemistry, statistical mechanics, polymer & soft matter, materials, nuclear, organic/inorganic, quantum, computational, analytical, environmental, and compositional network formalisms). | Zero Python, SMT, or numerical solver dependencies. Consumed strictly **read-only** by `FormalChemGen` via prebuilt `.olean` artifacts; `FormalChemGen` never invokes `lake` or writes into upstream checkouts. |
| [**FormalChem/FormalChem**](https://github.com/FormalChem/FormalChem) | Paper-specific Lean 4 formalizations built on `chemlib` and the historical `v0.4` `ChemPaperLib` baseline. | Not duplicated inside `FormalChemGen`; supported read-only via split-repo `.lake/packages/chemlib` and legacy `ChemPaperLib` detection in `lean_backend.py`. |
| **FormalChemGen** (this repository, `v1.2.0`) | Open-ended Python engine for typed chemical IR and strict codecs (`ir.py`), declarative morphism catalogs and port-superset substitution matching (`catalog.py`), domain-branch-free composition including connected subgraph crossover (`compose.py`), Z3 `QF_LRA` screening (`screen.py`), compositional Lean `v4.36.0` certificate generation and kernel auditing (`lean_kernel.py`), memory-locked proof repair (`repair.py`), pure-`Fraction` interval and $n$-dimensional Krawczyk solvers (`intervals.py`, `krawczyk.py`), deterministic diagrams (`diagram.py`), pluggable proposers, evaluators and cached model transports (`backends.py`, `llm_clients.py`), directed physical evaluation (`physics_eval.py`), budgeted multi-generation discovery (`discover.py`), page-verified literature composition (`literature.py`), sandboxed simulation judging (`simulation.py`), immutable composition registry with replay (`registry.py`), bounded supervision (`supervisor.py`), and `FormalChemLab` contract adaptation (`lab_bridge.py`). | Does not host reusable upstream Lean chemistry libraries (those belong in `FormalChem/chemlib`) and does not own raw experimental hardware control, safety compilation, or laboratory instrumentation pipelines (those belong in `FormalChemLab`). |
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
2. Changes to the IR and codecs, certificate generators, kernel auditors, lexical guards, composition/screening engines, simulation sandbox or trust levels, registry publication and replay, interval/Krawczyk solvers, physical evaluation semantics, or `FormalChemLab` contracts require independent review using [`review/rubrics/`](review/rubrics/README.md).
3. Maintainers do not bypass review rubrics, axiom checks, linter checks, or regression benchmarks.
4. AI-assisted contributions carry no special exemptions and no reduced evidentiary bar. A human contributor or maintainer remains accountable for every line submitted, and all constraints of [`AI-POLICY.md`](AI-POLICY.md) apply without exception.

---

## 3. Module Stability Tiers (`v1.2.0`)

The package is organized as **6 acyclic layers and 25 modules (7,430 lines)**, exporting **252** public names through a PEP 562 lazy facade. Every internal import flows strictly downward across the layers; the dependency graph is acyclic. Repository components are classified into three stability tiers:

| Layer | Modules | Tier |
| --- | --- | --- |
| 0 | `canonical.py`, `units.py`, `intervals.py`, `krawczyk.py`, `lean_backend.py` | A |
| 1 | `ir.py` | A |
| 2 | `catalog.py`, `compose.py`, `diagram.py`, `screen.py` | B |
| 3 | `lean_kernel.py`, `repair.py` | A |
| 3 | `backends.py`, `lab_bridge.py`, `llm_clients.py`, `physics_eval.py` | A for `lab_bridge.py`; B otherwise |
| 4 | `simulation.py`, `registry.py` | A |
| 4 | `discover.py`, `literature.py` | B |
| 5 | `supervisor.py`, `workflow.py`, `cli.py`, `__main__.py`, `__init__.py` | B |

### Tier A — Stable Core Contracts, Verifier Surface, Sandbox & Publication Trust
- Exact serialization, identifier guards, and 7D SI dimensional algebra (`formalchemgen/canonical.py`, `formalchemgen/units.py`).
- Frozen open chemical IR, closed 11-node `LeanTerm` AST, `ComposedSystem`, `structural_sha256`, `ProofBundle`, `WorkflowFeedback`, `QuoteVerifier`, the schema-tagged envelopes `formalchemgen.composed_system@1` and `formalchemgen.proof_bundle@1`, and the strict codecs `system_to_dict`/`system_from_dict`/`bundle_to_dict`/`bundle_from_dict` (`formalchemgen/ir.py`).
- Read-only zero-`lake` `.olean` library discovery and per-module SHA-256 anchoring, including the `≥136` compiled `chemlib@v0.5.0` module inventory (`formalchemgen/lean_backend.py`).
- Compositional Lean `v4.36.0` certificate synthesis, lexical safety guard, isolated verification, exhaustive `CollectAxioms` auditing, and proof linting (`formalchemgen/lean_kernel.py`).
- Memory-byte-locked sandboxed proof-repair anti-tampering invariants (`formalchemgen/repair.py`).
- Exact pure-`Fraction` interval primitives and general $n$-dimensional Krawczyk enclosures (`formalchemgen/intervals.py`, `formalchemgen/krawczyk.py`).
- Simulation judging: frozen criteria, held-out anti-hardcoding points, OS sandbox and resource limits, `verified`/`resumed_rejudged`/`untrusted_process_only`/`tampered` trust levels, and the rule that only `verified` results may accompany a publication (`formalchemgen/simulation.py`).
- Registry integrity: `flock`-guarded publication, case-insensitive name collision rejection, in-process certificate re-verification against a rebuilt bundle, `replay_registry_certificate`, and `export_registry_lab_sidecar` (`formalchemgen/registry.py`).
- `FormalChemLab` `system_ref@2` + historical `mechanism_ref@1` contract validation, OED separation, and read-only falsification overlays (`formalchemgen/lab_bridge.py`).

Changes to Tier A interfaces require backward compatibility or an explicit versioned migration path approved under [`DECISION_MAKING.md`](DECISION_MAKING.md).

### Tier B — Declarative Catalog, Composition, Evaluation, Discovery & Workflows
- Declarative morphism catalog loader, bundled cross-disciplinary catalog, `compatible_substitutions`, and `compatible_substitutions_for_system` (`formalchemgen/catalog.py`, `formalchemgen/catalogs/chemlib_v05_core.yaml`).
- Domain-branch-free composition operators including connected multi-node `subgraph_crossover`, multi-hop `BridgeLemma` synthesis, deterministic wiring diagrams, and Z3 `QF_LRA` screening (`formalchemgen/compose.py`, `formalchemgen/diagram.py`, `formalchemgen/screen.py`).
- Built-in physical kernels, DAG-ordered evaluation, `ObjectiveSpec` parsing and `PhysicsEvaluator` ranking (`formalchemgen/physics_eval.py`).
- Pluggable proposers and evaluators, cached model transports, budgeted multi-generation discovery, page-verified literature composition, bounded supervision, the workflow facade, and the CLI (`formalchemgen/backends.py`, `formalchemgen/llm_clients.py`, `formalchemgen/discover.py`, `formalchemgen/literature.py`, `formalchemgen/supervisor.py`, `formalchemgen/workflow.py`, `formalchemgen/cli.py`, `formalchemgen/__init__.py`).
- Reference verification suite: the six `benchmarks/v1_*.py` and `benchmarks/v1_1_*.py` suites (91 checkpoints: 56 across the five `v1_*` suites and 35 in the `v1_1` end-to-end suite), plus `examples/v1_open_discovery/run_v1_discovery.py` and `examples/v1_1_worked_example/run_worked_example.py`.

Promotion of new catalog domains, backends, or discovery operators into Tier B requires passing all four adversarial rubrics in [`review/rubrics/`](review/rubrics/README.md) and adding deterministic regression coverage.

### Tier C — Experimental Extensions & Forward-Looking Roadmaps
- Experimental domain catalogs, additional live model transports, exploratory OED campaigns, and forward-looking infrastructure tracked in [`roadmap/`](roadmap/README.md) (such as monoidal convex-subdiagram rewrite certificates, sparse Farkas witnesses, and live `FormalChemLab` Modules 2–5 integration).
- Experimental code must remain strictly isolated from Tier A/B digests and must never weaken existing certificate checks, simulation trust levels, or benchmark baselines.

---

## 4. Semantic Versioning & Release Contracts

FormalChemGen follows **Semantic Versioning** (`MAJOR.MINOR.PATCH`) as declared in `pyproject.toml`, `formalchemgen/__init__.py`, and `CITATION.cff`:

- **Patch releases (`1.x.Y`):** Bug fixes, tightened validation, documentation updates, and non-breaking compatibility improvements that preserve existing canonical digests and `system_ref@2` / `@1` contract shapes.
- **Minor releases (`1.X.0`):** Backward-compatible additions to the declarative catalog, new pluggable evaluator, proposer, or transport backends, new optional sidecars, additively extended IR records, additional public names, and additional verified benchmarks.
- **Major releases (`X.0.0`):** Breaking API, Tier A contract, or digest-baseline transitions.

### Declaration of `v1.1.0 → v1.2.0` Minor Release

`v1.2.0` is a **backward-compatible minor release** focused on explicit assumption discharge, stricter screening, and bidirectional `FormalChemLab` v2 contract interoperability without adding new top-level modules or IR compartment records:

| Area | Addition | Compatibility Note |
| --- | --- | --- |
| Evaluation (`physics_eval.py`) | `allow_default_ports=False` default, explicit `missing_inputs` blocking, `default_fallbacks_used` tracking | Tightens default behavior so unprovided operating ports cannot silently fall back; callers can opt in explicitly |
| IR & Composition (`ir.py`, `compose.py`, `literature.py`) | Optional `dropped_declarations` and `literature_conditions` on `ComposedSystem`, loss accounting across cuts/substitutions, literature condition binding | Omitted from canonical serialization when empty, preserving all `v1.0.0`/`v1.1.0` digests |
| Screening (`screen.py`) | Undeclared constraint variable rejection, ambiguous `node.port` alias rejection, unified port-parameter Z3 binding, `carrier` compartment tag validation | Strengthens `QF_LRA` soundness and compartment barrier `unsat_core` reporting |
| Lab Bridge & Registry (`lab_bridge.py`, `registry.py`) | Extended `system_ref@2` (`material_ids`, `compartments`, multi-term `barrier_requirements`, `assumption_discharge`, `claim_scope`) and `ingest_discovery_feedback_v2` for `discovery_feedback@2` + `incompatibility_evidence` | Additive optional extension on `system_ref@2`; never mutates mathematical certificates or emits boolean `verified_compatible` |

### Declaration of `v1.0.0 → v1.1.0` Minor Release

`v1.1.0` is a **backward-compatible minor release**. No public name was removed or renamed, the eight CLI subcommands are introduced as additive entry points over the Python API, and the `system_ref@2` / `@1` sidecar contracts are unchanged. The release adds:

| Area | Addition | Compatibility Note |
| --- | --- | --- |
| IR (`ir.py`) | `system_to_dict`/`system_from_dict`, `bundle_to_dict`/`bundle_from_dict`, `WorkflowFeedback`, `QuoteVerifier` | Additive; the codecs are a new serialization path, `to_canonical_dict` remains authoritative for digests |
| Catalog (`catalog.py`) | `compatible_substitutions_for_system` | Additive; existing `compatible_substitutions` semantics unchanged |
| Composition (`compose.py`) | `subgraph_crossover`, port-superset substitution, `CompositionOp` lineage reuse | Additive operator; `addition`, `substitution`, and `crossover` keep their contracts |
| Evaluation (`physics_eval.py`) | 43 built-in kernels, DAG-ordered evaluation, `ObjectiveSpec`, `parse_objective_spec`, `PhysicsEvaluator` | New module; structural ranking remains the default |
| Discovery (`discover.py`) | `run_discovery_with_systems`, per-generation proposer context | `run_discovery` keeps its signature and returns the same `DiscoveryRun` |
| Literature (`literature.py`) | PDF and text ingestion, page-level quote verification, in-process re-verification | New module; `--expected-source reference_quote` consumes its provenance records |
| Simulation (`simulation.py`) | Frozen criteria, held-out points, Seatbelt and `RLIMIT_*` isolation, trust levels, `resumed_rejudged` downgrade | New module; publication refuses anything other than a `verified` report |
| Registry (`registry.py`) | `publish_system`, `list_registry`, `load_registry_entry`, `replay_registry_certificate`, `export_registry_lab_sidecar` | New module; entries carry `cert_status: not_run` unless verification succeeded |
| Supervision (`supervisor.py`) | `simulation_loop`, `supervise_discovery` | New module; never executes model-supplied actions |
| Facade (`workflow.py`, `cli.py`, `__main__.py`) | Eight subcommands with uniform `--json` output and exit codes `0`/`1`/`2` | New entry points over the same Python API |

Two consequences deserve emphasis. First, validation was tightened: malformed systems, non-verbatim quotes, inconsistent manifests, unsafe registry names, and non-finite or non-rational values that earlier releases could accept are now rejected at the boundary. Second, simulation and registry trust levels are enforced rather than advisory, so a workflow that previously published on an unverified or tampered report now stops instead.

### Declaration of `v0.5.0 → v1.0.0` Major Tier A Contract Migration (Historical)

**`v1.0.0` executed an explicit Major Tier A contract migration** from the five-family hardcoded `v0.1`–`v0.5.0` codebase to the open, domain-agnostic compositional architecture (`5` layers, `16` modules, `3,725` lines at that release).

- **Historical Preservation:** The complete `v0.5.0` implementation—including all five hardcoded mechanism families (`her_surface`, `oer_surface`, `catalytic_reactor`, `nh3_thermal`, `nh3_electro`), deep NH3 joint falsification scripts, OED v3 / sequential OED suites, and legacy benchmarks—remains permanently preserved and reproducible at the git tag **[`v0.5.0`](https://github.com/FormalChem/FormalChemGen/tree/v0.5.0)** alongside historical architecture documents (`docs/architecture_v0.{1,2,3}.md`).
- **Contract & Module Migration Map (`v0.5.0` Tag $\to$ `v1.0.0`):**

| Legacy `v0.5.0` Component (Archived at Tag `v0.5.0`) | `v1.0.0` Replacement | Migration Notes |
| --- | --- | --- |
| `formalchemgen/schema.py` (`MechanismGraph`, family-specific 35-theorem map) | `canonical.py` + `units.py` + `ir.py` (`ComposedSystem`, 11-node `LeanTerm` AST, `ProofBundle`, `SystemRef`) | Replaces hardcoded mechanism-family schemas with an open typed-morphism IR and closed AST. |
| `certificate.py`, `cert_multidomain.py`, `cert_nh3.py`, `cert_nh3_kernel.py` | `lean_kernel.py` (+ upgraded `lean_backend.py`) | Replaces family-specific Lean templates with compositional Tier 1 / Tier 2a / Tier 2b certificates, lexical safety guard, per-module `.olean` SHA-256 anchoring, and `lint_proof_lean`. |
| `formalchemgen/mutate.py` | `formalchemgen/compose.py` | Generalizes `addition`, `substitution`, `crossover` with `seed_system`, `seq`, `par`, and automatic multi-hop `derive_monotone_bridges`; `v1.1.0` adds `subgraph_crossover`. |
| `formalchemgen/krawczyk_interval.py` | `intervals.py` + `krawczyk.py` | Extracts pure-`Fraction` `sqrt`/`exp`/`log` (adding relative-scaled negative `exp`) and generalizes 2D Krawczyk to arbitrary $n$-D `solve_krawczyk` with Neumann sensitivities. |
| `her_models.py`, `oer_models.py`, `reactor_models.py`, `nh3_thermal_models.py`, `nh3_electro_models.py`, `nh3_deep_models.py`, `uncertainty.py`, `joint_falsification.py`, `oed_v3.py`, `sequential_oed.py`, `simulate.py`, `sim_multidomain.py` | `catalog.py` + `catalogs/chemlib_v05_core.yaml` + `backends.py` | Retired from core package; domain laws live declaratively in YAML catalogs backed by compiled `chemlib@v0.5.0` modules, with pluggable `SimulationBackend` / `IntervalEvaluatorBackend` registration. |
| `mechanism_ref@1` (`lab_bridge.py`) | `system_ref@2` (with read-only historical `mechanism_ref@1` compatibility in `lab_bridge.py`) | Open `domain_tag`, `system_ref_id = "fcg:" + system_sha256`, `producer_version`; `validate_lab_contract`, `validate_lab_bundle`, and `apply_falsification_feedback` remain backward-compatible with archived `mechanism_ref@1` records. |

### Ongoing Contract & Digest Stability Principles (`v1.x`)

1. **No Silent Digest Drift:** Changes altering `canonical_sha256()`, `structural_sha256()`, `certificate_manifest.json` provenance fields (including `imported_module_olean_sha256`), registry manifest hashes, or `input_digests` must be declared explicitly in release notes and accompanied by compatibility assertions.
2. **Versioned Sidecar Stability:** `system_ref@2` and existing `@1` `FormalChemLab` sidecar schemas, and the `formalchemgen.composed_system@1` / `formalchemgen.proof_bundle@1` envelopes, are frozen at their declared version suffixes. Incompatible changes require a coordinated new schema version.
3. **Read-Only Upstream Transitions:** Upstream Lean library transitions must remain strictly read-only, fail closed on missing sentinels or `.olean` conflicts, and never invoke `lake`.
4. **Honest Trust Reporting:** Simulation trust levels and certificate statuses are recorded, never inferred. A `resumed_rejudged`, `untrusted_process_only`, or `tampered` result may be reported but must not authorize publication, and `not_proved` obligations are excluded from the Pareto front.
5. **Honest Deprecation:** Deprecated aliases or legacy sidecars remain documented with explicit migration paths before removal in a subsequent Major release.

---

## 5. Related Governance Documents

- [DECISION_MAKING.md](DECISION_MAKING.md) — Tiered approval rules and hard-boundary change controls.
- [AI-POLICY.md](AI-POLICY.md) — Mandatory constraints on AI-assisted discovery, verification, and empirical claims.
- [CONTRIBUTING.md](CONTRIBUTING.md) — Contributor workflow and pre-submission checklist.
- [review/rubrics/README.md](review/rubrics/README.md) — Short-circuit multi-angle adversarial review protocol.
- [roadmap/README.md](roadmap/README.md) — Thematic engineering roadmaps and proposal process.
- [docs/architecture_v1.1.md](docs/architecture_v1.1.md) — `v1.1.0` architecture specification.
