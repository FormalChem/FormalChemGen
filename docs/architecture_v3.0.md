# FormalChemGen v3.0 Architecture Specification

## 1. Overview & Architectural Evolution (`v2.0.0` → `v3.0.0`)

**FormalChemGen** (`v3.0.0`, Python 3.11+, Apache-2.0) is an offline, deterministic framework for proposing, formally checking, and discriminatively comparing candidate chemical reaction mechanisms.

`v3.0.0` preserves 100% backward compatibility with the `v2.0.0` core while adding an isolated `formalchemgen/v3/` subsystem for schema-locked hypothesis generation, multi-level physical/domain/formal verification, multi-mechanism maximin optimal experimental design (OED), and zero-coupling cross-repository contract exchange with `FormalChemLab`.

| Aspect | `v2.0.0` Baseline (Preserved) | `v3.0.0` Additions (`formalchemgen/v3/`) |
| :--- | :--- | :--- |
| Package footprint | 17 Python modules across 5 acyclic layers | +40 Python modules (5,725 lines); 57 modules total in `formalchemgen/` |
| Third-party dependencies | `z3-solver>=5.0` | Zero new dependencies (`z3-solver>=5.0` only) |
| Core capabilities | Exact rational SIVIA inversion, discrepancy propagation, Z3 `QF_LRA` screening, paired dominance, offline HTML/Markdown reports, 3 worked cases | Versioned JSON contracts & canonical SHA-256 digests, 1,152-state orthogonal verdict engine, 3 mechanism generator routes (A/B/C), L1–L4 verifier with dual-library Lean 4.36.0 backend, multi-mechanism maximin OED, `@2` lab-sync protocol |
| CLI surface | `doctor`, `validate-lab-contract`, `init-project`, `run`, `demo-nature2024`, `demo-co2rr2021`, `demo-meoh2025` | `doctor` enhanced with `dual_library` metadata; adds `v3-verify`, `v3-discover`, `v3-oed` |
| Empirical evidence scope | Offline synthetic and literature cases (`lab_measured = 0`) | Offline public synthetic/literature benchmarks only (`lab_measured = 0`; `private_custody_verified = false`; no online LLM APIs or wet-lab runs) |

### Architectural Invariants

1. **Exact arithmetic and canonical serialization**: Floating-point inputs, `NaN`, `Infinity`, and duplicate JSON keys are rejected at the contract boundary. All content-addressed digests are computed over canonical UTF-8 JSON.
2. **Separation of formal validity from empirical proof**: Formal verification status, empirical evidence level, claim scope, and recommendation status occupy orthogonal dimensions. Under `lab_measured = 0`, wet-lab verification and certified recommendations are structurally unreachable.
3. **Read-only formal toolchain integration**: The Lean 4 backend discovers precompiled `.olean` libraries in read-only mode, never runs `lake build`, compiles obligations single-threaded (`-j1`) inside temporary directories, and restricts proof axioms to `{Classical.choice, Quot.sound, propext}`.
4. **Zero-coupling repository boundary**: Interoperability with `FormalChemLab` occurs exclusively through versioned JSON contracts and subprocess CLI invocations (`cross_repo_python_imports = 0`).
5. **Advisory-only experimental design**: All OED outputs enforce `advisory_only = true`, `can_auto_dispatch = false`, and `requires_human_approval = true`.

---

## 2. Module & Layer Inventory

`formalchemgen/` contains **57 Python modules** in total: the 17 preserved `v2.0.0` modules and **40 modules (5,725 lines)** under `formalchemgen/v3/`.

| Subpackage / Module (`formalchemgen/v3/`) | Reported Module Scope | Primary Modules | Responsibilities |
| :--- | :--- | :--- | :--- |
| `contracts/` | 6 modules + `verify_v3_contracts.py` | `codec.py`, `schema.py`, `candidate.py`, `validation.py`, `verdict.py` | Strict exact JSON codec, canonical UTF-8/SHA-256 digests, content-addressed candidate hashing, schema validation, Kleene 3-valued logic, and 1,152-state orthogonal verdict matrix |
| `lean/` | 3 modules + `verify_v3_lean.py` | `catalog.py`, `obligations.py` | Read-only dual-library `.olean` discovery (`chemlib` + `FormalChem`), single-threaded (`-j1`) Lean 4.36.0 obligation checking, `Lean.Util.CollectAxioms` auditing |
| `generators/templates/` | Route A subpackage | `library.py`, `proposer.py`, `verify_templates.py` | `TemplateNetworkProposer`: deterministic family-based mechanism network enumeration (`her`, `co2rr_pulsed`, `thermal_meoh`, `isomerization`) |
| `generators/graphs/` | Route B subpackage | `components.py`, `rewriter.py`, `proposer.py`, `verify_graphs.py` | `TypedGraphRewriteProposer`: typed bipartite reaction-graph rewriter preserving element, charge, and site conservation |
| `generators/guided/` | Route C subpackage | `clients.py`, `edit_plan.py`, `proposer.py`, `verify_guided.py` | `GuidedEditProposer`: sandboxed edit-plan proposer with offline deterministic `RuleGuidedRepairClient` |
| `validators/` | 5 modules + `verify_v3_validators.py` | `physical.py`, `domain.py`, `oracle.py`, `evidence.py`, `pipeline.py` | L1 physical/chemical checks, L2 applicability domain & Z3 `QF_LRA` model-card checks, deterministic/sidecar oracle adapters, L3 SIVIA/evidence qualification, L1–L4 `verify_candidate` pipeline (aliased as `validate_candidate` in `workflow/runner.py`) |
| `design/` | OED subpackage | `oed.py` | Multi-mechanism maximin OED (`recommend_oed`, aliased as `select_discriminative_design` in `workflow/runner.py`), unit-scale invariance, connected-component indistinguishable-group partitioning, hard advisory locks |
| `lab_sync.py` | Top-level v3 module | `lab_sync.py` | Cross-repo `@2` contract export (`export_discrepancy_cert_v2`), feedback ingestion (`acknowledge_discovery_feedback_v2`), canonical vector verification (zero Python imports from `FormalChemLab`) |
| `workflow/` | Orchestration subpackage | `runner.py`, `verify_workflow.py` | Offline deterministic workflows (`verify_candidate_workflow`, `discover_mechanisms_workflow`, `oed_design_workflow`) re-exported through `formalchemgen/__init__.py` and `formalchemgen/cli.py` |

*(Package `__init__.py` files and the verification scripts listed above bring `formalchemgen/v3/` to 40 Python modules / 5,725 lines.)*

---

## 3. Versioned Contracts & Canonical Digest Discipline

### 3.1 Strict Exact Codec (`contracts/codec.py`)

All v3 artifacts pass through a strict JSON parser and canonical serializer before validation or hashing:

- **Input rejection rules**: Rejects JSON floating-point numbers, `NaN`, `Infinity`, `-Infinity`, and duplicate object keys. Numerical quantities requiring exact arithmetic are represented without IEEE-754 floating-point ambiguity.
- **Canonical form**: Produces deterministic canonical UTF-8 byte sequences and SHA-256 hex digests, ensuring byte-for-byte reproducibility across runs and across repositories.
- **Cross-repo vector lock**: `schemas/v3/canonical_vectors.json` defines **3 golden canonical UTF-8/SHA-256 vectors** that are byte-identical to `FormalChemLab/schemas/v3/canonical_vectors.json` (`canonical_vectors_byte_identical = true`).

### 3.2 Content-Addressed Candidate Identifiers (`contracts/candidate.py`)

Each hypothesis candidate carries three distinct content-addressed SHA-256 hashes:

- `structural_sha256`: Digest of the mechanism's invariant chemical/topological structure.
- `revision_sha256`: Digest capturing revision-level edits and parameter/annotation changes.
- `candidate_sha256`: Complete canonical digest of the candidate payload.

### 3.3 Versioned v3 JSON Schemas (`schemas/v3/`)

| Schema File | Contract Identifier | Role |
| :--- | :--- | :--- |
| `hypothesis_candidate.v1.schema.json` | `hypothesis_candidate@1` | Structured chemical mechanism network, species/sites, reactions, assumptions, and provenance |
| `domain_model_card.v1.schema.json` | `domain_model_card@1` | Operating bounds, exclusion regions, and linear arithmetic constraints for L2 Z3 `QF_LRA` screening |
| `simulation_oracle_request.v1.schema.json` | `simulation_oracle_request@1` | Deterministic request envelope for L3 oracle evaluation |
| `simulation_oracle_response.v1.schema.json` | `simulation_oracle_response@1` | Oracle response payload including exact values, uncertainty intervals, and provenance flags |
| `verification_verdict.v1.schema.json` | `verification_verdict@1` | Orthogonal L1–L4 verdict, claim scope, evidence classification, and advisory/blocking status |
| `canonical_vectors.json` | Canonical test vectors (3) | Golden canonical UTF-8/SHA-256 conformance vectors shared byte-identically with `FormalChemLab` |

### 3.4 Cross-Repository `@2` Exchange Contracts

Bilateral data exchange with `FormalChemLab` uses five versioned `@2` contracts:

- `system_ref@2`
- `discrepancy_cert@2`
- `experiment_observation@2`
- `falsification_oed@2`
- `discovery_feedback@2`

---

## 4. Orthogonal Verdict State Machine & Evidence Blocking

`contracts/verdict.py` replaces flat pass/fail booleans with Kleene 3-valued logic and an orthogonal verdict state machine so that mathematical consistency, simulation support, and physical laboratory validation cannot be conflated.

### 4.1 Orthogonal Verdict Axes

| Axis | Verified States (Non-Exhaustive Where Noted) | Semantic Meaning |
| :--- | :--- | :--- |
| `formal_status` | `certified_formal`, `provisional_pending_lean`, `rejected_hallucination`, `error_blocked` | Outcome of L1–L2 physical/domain screening and L4 Lean 4 obligation proofs |
| `evidence_level` | `simulated_or_literature_only`, ... (`verified_wet_lab` gated by `lab_measured > 0`) | Provenance class of supporting quantitative evidence |
| `claim_scope.scope_level` | `candidate_for_lab_protocol_review`, `partial_model_only`, ... | Permissible epistemic claim boundary for downstream consumers |
| `recommendation_status` | `blocked_pending_local_validation`, `blocked_pending_lean_certification`, ... (`certified_recommendation` gated by `lab_measured > 0`) | Operational readiness and gating condition for laboratory protocol action |

### 4.2 Exhaustive 1,152-State Verification & `lab_measured = 0` Blocking

`contracts/verify_v3_contracts.py` exhaustively enumerates all **1,152 state combinations** across the orthogonal verdict matrix to verify structural invariants:

- Whenever `lab_measured == 0`, both `verified_wet_lab` (in `evidence_level`) and `certified_recommendation` (in `recommendation_status`) are **structurally impossible**.
- A candidate that passes L1–L4 under offline simulation or literature data reaches at most `formal_status = "certified_formal"`, `claim_scope.scope_level = "candidate_for_lab_protocol_review"`, and `recommendation_status = "blocked_pending_local_validation"`.
- Passing L1–L3 without running L4 Lean certification yields `formal_status = "provisional_pending_lean"` and `recommendation_status = "blocked_pending_lean_certification"`.

---

## 5. Generator Routes (A/B/C) & Sandbox Isolation

`formalchemgen/v3/generators/` implements three complementary offline candidate-generation routes behind unified candidate contracts. All generated proposals pass through the same L1–L4 verification pipeline before acceptance.

| Route | Package & Proposer | Strategy | Supported Domains / Inputs | Key Safety & Determinism Properties |
| :--- | :--- | :--- | :--- | :--- |
| **Route A** | `generators/templates/` (`TemplateNetworkProposer`) | Deterministic family-based mechanism network enumeration | `her`, `co2rr_pulsed`, `thermal_meoh`, `isomerization` (de novo; no seed required) | Fully deterministic enumeration over curated chemical reaction families |
| **Route B** | `generators/graphs/` (`TypedGraphRewriteProposer`) | Typed bipartite reaction-graph rewriting | De novo graph expansion across reaction components | Structural rewrite rules preserve element, charge, and catalytic site conservation by construction |
| **Route C** | `generators/guided/` (`GuidedEditProposer`) | Structured edit-plan proposal and repair | Requires an explicit `seed_candidate` plus structured validation feedback | Offline deterministic `RuleGuidedRepairClient`; sandboxed safety guards reject unsafe edit plans without mutating locked assumptions or declarative statements |

### Sandbox Isolation for Route C

- Route C does **not** invoke online LLM APIs in the verified v3 architecture (`online LLM APIs: not_run`). All benchmarked runs use the offline deterministic `RuleGuidedRepairClient`.
- Edit plans are validated against explicit guardrails before application: plans attempting to alter locked assumptions, bypass declarative statements, or apply disallowed structural mutations are rejected cleanly without side effects on the seed candidate.
- Because Route C strictly requires a `seed_candidate` and structured validation feedback, it submits `0` proposals on unseeded de-novo tasks by design (see Section 10.2).

---

## 6. L1–L4 Multi-Level Verification & Dual-Library Lean 4 Backend

`validators/pipeline.py` orchestrates four progressive verification layers via `verify_candidate` (aliased as `validate_candidate` in `workflow/runner.py` and re-exported at package root):

```mermaid
flowchart LR
    C["Candidate (hypothesis_candidate@1)"] --> L1["L1: Physical & Chemical Checks (physical.py)"]
    L1 --> L2["L2: Applicability Domain & Z3 QF_LRA (domain.py)"]
    L2 --> L3["L3: Oracle & Evidence Qualification (oracle.py, evidence.py)"]
    L3 --> L4["L4: Dual-Library Lean 4.36.0 Audit (lean/obligations.py)"]
    L4 --> V["Orthogonal Verdict (verification_verdict@1)"]
```

### 6.1 Verification Layers

1. **L1 — Chemistry & Physics (`validators/physical.py`)**:
   - Element, electrical charge, and catalytic site stoichiometric conservation.
   - Dimensional analysis consistency.
   - Thermodynamic ceiling compliance.
   - Detailed balance checks.
   - Monotonicity checks.
2. **L2 — Applicability Domain (`validators/domain.py`)**:
   - Validates candidate operating conditions and declared regimes against `domain_model_card@1` specifications.
   - Executes exact Z3 `QF_LRA` boundary and exclusion-region satisfiability checks.
3. **L3 — Simulation Oracle & Evidence Qualification (`validators/oracle.py`, `validators/evidence.py`)**:
   - Deterministic oracle adapters: `local_formula`, `mock_deterministic`, and read-only `file_sidecar` (conforming to `simulation_oracle_request@1` / `simulation_oracle_response@1`).
   - Integrates SIVIA/evidence qualification and enforces hard `lab_measured = 0` evidence-level and recommendation blocking.
4. **L4 — Dual-Library Lean 4 Backend (`lean/catalog.py`, `lean/obligations.py`)**:
   - **Read-only `.olean` discovery (`Lean 4 v4.36.0`)**: Indexes two precompiled libraries without mutating or rebuilding them:
     - `chemlib`: **215 modules**
     - `FormalChem`: **362 modules**
     - Total indexed: **577 modules**, with **25 orphan `.olean` files excluded** and **0 module-name collisions**.
   - **Execution discipline**: Never invokes `lake build`. Generates isolated obligation modules in temporary directories and compiles single-threaded (`-j1`).
   - **Axiom audit**: Runs `Lean.Util.CollectAxioms` on every verified theorem and accepts only the standard three Lean 4 axioms: `{Classical.choice, Quot.sound, propext}`.
   - **Declared proof scope**: Certifies network stoichiometric balance and first-reaction positive balancing as declared rational/stoichiometric obligations. Failed conservation obligations fail compilation deterministically (e.g., `L4_LEAN_COMPILE_FAILED`).

---

## 7. Multi-Mechanism Maximin OED

`design/oed.py` (`recommend_oed`, aliased as `select_discriminative_design` in `workflow/runner.py` and re-exported at package root) selects discriminative experimental operating points across multiple competing candidate mechanisms:

- **Maximin separation criterion**: Maximizes the worst-case pairwise separation distance $D$ across competing mechanisms rather than relying on greedy pairwise heuristics (which can collapse to $D = 0$ on multi-mechanism sets where a maximin point achieves strictly positive separation).
- **Unit-scale invariance**: Separation metrics are formulated to remain invariant under consistent unit rescaling of observables.
- **Indistinguishable-group partitioning**: Builds an indistinguishability graph over mechanisms and computes connected components to report exact equivalence groups whenever candidates cannot be separated within the observation space or noise bounds (`D = 0`, `unresolved`).
- **Hard advisory locks**: Every OED artifact unconditionally serializes:
  - `advisory_only = true`
  - `can_auto_dispatch = false`
  - `requires_human_approval = true`

---

## 8. Cross-Repository Zero-Coupling Protocol (`FormalChemGen ↔ FormalChemLab`)

`formalchemgen/v3/lab_sync.py` connects mechanism discovery and OED in `FormalChemGen` to protocol compilation, dispatch gating, and falsification analysis in `FormalChemLab` with **zero Python imports** across repositories (`cross_repo_python_imports = 0`, AST-audited). All cross-repository calls occur via subprocess CLI invocations exchanging canonical `@2` JSON contracts.

```mermaid
flowchart TD
    S1["Stage 1 (FormalChemGen): L1-L4 Verification\ncertified_formal + candidate_for_lab_protocol_review\nblocked_pending_local_validation"]
    S2["Stage 2 (FormalChemGen): Maximin OED + @2 Export\nexport_discrepancy_cert_v2 -> discrepancy_cert@2 / falsification_oed@2"]
    S3["Stage 3 (FormalChemLab CLI): Cross-Repo Contract Check\nvalidate + reconcile (@2 schemas & canonical SHA-256)"]
    S4["Stage 4 (FormalChemLab CLI): Protocol & Dispatch Compile\nprotocol-compile + dispatch-compile\n100% discriminability retention (1/1)\ncan_auto_dispatch=false, requires_human_approval=true"]
    S5["Stage 5 (FormalChemLab CLI): Wet-Lab Validation & Falsification\nwetlab-validate / wetlab-ingest / wetlab-falsify\nproduction default rejects fixtures;\nstandard_uncertainty -> inconsistent_at_coverage;\nhard_bound -> falsified_hard_bound (revise_mechanisms)"]
    S6["Stage 6 (FormalChemGen): Feedback Ingestion\nacknowledge_discovery_feedback_v2 (discovery_feedback@2)\nCloses full SHA-256 digest chain"]

    S1 --> S2
    S2 -->|"subprocess CLI + canonical @2 JSON"| S3
    S3 --> S4
    S4 --> S5
    S5 -->|"discovery_feedback@2 JSON"| S6
```

### 6-Stage Digest Chain & E2E Validation Summary (`bilateral_e2e_report.json`)

Validated end-to-end on both **pulsed CO₂RR** (`electrochem_cell`) and **fixed-bed thermal MeOH** (`reactor_thermal`):

1. **Stage 1 (`FormalChemGen`)**: L1–L4 verification emits `certified_formal`, `candidate_for_lab_protocol_review`, and `blocked_pending_local_validation`.
2. **Stage 2 (`FormalChemGen`)**: Maximin OED computes discriminative operating points and `export_discrepancy_cert_v2` serializes canonical `@2` contracts.
3. **Stage 3 (`FormalChemLab` subprocess)**: `validate` and `reconcile` verify schema conformance and canonical SHA-256 consistency against `system_ref@2` and `discrepancy_cert@2`.
4. **Stage 4 (`FormalChemLab` subprocess)**: `protocol-compile` and `dispatch-compile` classify protocols (`dispatchable`, `draft_only`, `blocked`) with **100% discriminability retention ratio (`1/1`)**, while preserving `can_auto_dispatch = false` and `requires_human_approval = true`.
5. **Stage 5 (`FormalChemLab` subprocess)**: `wetlab-validate`, `wetlab-ingest`, and `wetlab-falsify` enforce production safety gates:
   - Production default rejects synthetic fixture observations.
   - Under explicit test-fixture evaluation: `standard_uncertainty` produces `inconsistent_at_coverage` with `falsified_ref_ids = []`; `hard_bound` produces `falsified_hard_bound` with action `revise_mechanisms`.
6. **Stage 6 (`FormalChemGen`)**: `acknowledge_discovery_feedback_v2` ingests `discovery_feedback@2`, verifying and closing the end-to-end SHA-256 digest chain.

Reproducibility and evidence audit metrics from `bilateral_e2e_report.json`:
- `cross_repo_python_imports = 0` (AST-audited)
- `canonical_vectors_byte_identical = true`
- Byte-identical **8,574-byte** report across reruns
- `lab_measured = 0`
- `private_custody_verified = false`

---

## 9. CLI & Python API Reference

### 9.1 CLI Subcommands (`formalchemgen/cli.py`)

All `v2.0.0` subcommands remain unchanged:
`doctor`, `validate-lab-contract`, `init-project`, `run`, `demo-nature2024`, `demo-co2rr2021`, `demo-meoh2025`.

#### Enhanced `doctor` Output

`formalchemgen doctor` adds a `dual_library` JSON object reporting read-only Lean 4 library discovery state:

- `chemlib_modules`
- `formalchem_modules`
- `orphan_oleans_excluded`
- `collisions`
- `alpha_olean_sha256`

#### New v3 Subcommands

```bash
# 1. Verify a candidate through L1-L3 (and optionally L4 Lean 4)
formalchemgen v3-verify CANDIDATE_JSON \
  [--model-card PATH ...] \
  [--oracle-mode {local_formula,mock_deterministic,file_sidecar}]  # default: local_formula \
  [--oracle-response PATH] \
  [--with-lean] \
  [--formalchem-root PATH] \
  [--out PATH]

# 2. Run offline candidate discovery across Route A, B, C, or all
formalchemgen v3-discover \
  [--route {A,B,C,all}]                                            # default: A \
  [--domain {her,co2rr_pulsed,thermal_meoh,isomerization}]         # default: her \
  [--seed INT]                                                     # default: 0 \
  [--max-candidates INT]                                           # default: 64 \
  [--max-rounds INT]                                               # default: 3 \
  [--with-lean] \
  [--formalchem-root PATH] \
  [--out PATH]

# 3. Compute multi-mechanism maximin OED (or greedy baseline comparison)
formalchemgen v3-oed POINTS_JSON \
  [--greedy] \
  [--out PATH]
```

### 9.2 Public Python API (`formalchemgen/__init__.py`)

The following v3 entry points are exported at package root:

| Exported Symbol | Underlying Module / Target | Purpose |
| :--- | :--- | :--- |
| `verify_candidate_workflow` | `formalchemgen.v3.workflow.runner` | End-to-end offline L1–L4 candidate verification workflow |
| `discover_mechanisms_workflow` | `formalchemgen.v3.workflow.runner` | Offline mechanism discovery workflow across routes A/B/C |
| `oed_design_workflow` | `formalchemgen.v3.workflow.runner` | Offline multi-mechanism OED workflow |
| `validate_candidate` | Created in `formalchemgen.v3.workflow.runner` (aliases `validators.pipeline.verify_candidate`) | Programmatic L1–L4 candidate verification |
| `select_discriminative_design` | Created in `formalchemgen.v3.workflow.runner` (aliases `design.oed.recommend_oed`) | Programmatic maximin discriminative OED selection |

---

## 10. Frozen Benchmark & Empirical Verification Summary

The **5 frozen benchmark datasets** under `benchmarks/v3_bench/` are locked by canonical SHA-256 digests in `MANIFEST.json` (evaluation result reports under `benchmarks/v3_bench/results/` embed those dataset hashes rather than being entries in `MANIFEST.json`). **All benchmarks are offline synthetic or public-literature evaluations (`lab_measured = 0`).**

### 10.1 SHA-256-Locked Datasets (`benchmarks/v3_bench/MANIFEST.json`)

1. `chemhyp_hallubench_v0_dev.json` — 60 cases
2. `chemhyp_hallubench_v0_heldout.json` — 60 cases (0 overlap with dev)
3. `volmer_heyrovsky_tafel.json`
4. `co2rr_pulsed_public_benchmark.json`
5. `thermal_meoh_public_benchmark.json`

### 10.2 Frozen Heldout Hallucination Screening (`abc_heldout_eval.json`)

60 frozen heldout cases: 30 legal mechanisms + 30 perturbations across 5 violation categories (conservation, dimension, thermodynamics, applicability, monotonicity) × 3 severities (light, medium, subtle).

| Configuration | FAR | FRR | Recall | Perturbations Blocked | Breakdown / Reference Check |
| :--- | :---: | :---: | :---: | :---: | :--- |
| Unfiltered baseline | `100%` | `0%` | `100%` (`30/30`) | `0/30` | Admits all candidates without physical or domain filtering (`FAR=1, FRR=0, recall=1`) |
| L1 + L2 verifier | `0%` (`0/30`) | `0%` (`0/30`) | `100%` (`30/30`) | `30/30` | 24 L1 physical blocks + 6 L2 model-card blocks; `0/60` disagreements vs `independent_ref_checker` |

### 10.3 Equal-Budget Route A / B / C Comparison

Evaluated at fixed budget (`max_candidates = 64`, `max_rounds = 3`, `seed = 20261222`):

| Evaluation Panel | Protocol / Seed Condition | Route A | Route B | Route C | Panel Decision / Interpretation |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Symmetric de-novo 3-task panel** (`her`, `co2rr_pulsed`, `thermal_meoh`) | No candidate seeds provided | HER `3/3`, CO₂RR `4/4`, MeOH `4/4` | HER `2/3`, CO₂RR `1/4`, MeOH `2/4` | HER `0/3`, CO₂RR `0/4`, MeOH `0/4` (0 proposals submitted without `seed_candidate`) | `decision_de_novo_symmetric = select A` |
| **Seeded public-probe 3-task control** | Route C permitted to edit rejected public probes | Selected for `her` | — | Selected for `co2rr_pulsed`, `thermal_meoh` | `static_routing`: `her -> A`, `co2rr_pulsed -> C`, `thermal_meoh -> C` |
| **Dedicated seeded repair panel** (`hallubench_repair`) | 60 shared probes + 4 generation slots, `AC_repair_tag = "co2rr_pulsed"` | Control network recovery `0/1` (no seed-repair API) | Control network recovery `0/1` (no seed-repair API) | Repairs `4/4` perturbed cases (`fixture:heldout-04`, `-19`, `-22`, `-26`); recovers full control network `1/1` | Asymmetric 4-task control selects C solely due to seed-repair capability asymmetry; explicitly disclosed and not generalized to de-novo discovery |

### 10.4 Multi-Mechanism OED Verification (`6/6` Exact Reference Match)

All 6 test cases match the independent reference implementation exactly in rational arithmetic, with `advisory_only = true`, `can_auto_dispatch = false`, and `requires_human_approval = true`:

| Benchmark Case | Regime / Method | Exact Separation $D$ | Partition Status |
| :--- | :--- | :---: | :--- |
| Volmer–Heyrovsky | `current_only` | `0` | `unresolved` |
| Volmer–Heyrovsky | `low_noise` | `289/550` | `separated` |
| Volmer–Heyrovsky | `high_noise` | `0` | `unresolved` |
| Synthetic 3-mechanism control | `greedy` baseline vs `maximin` | `greedy: 0` vs `maximin: 3/2` | `maximin: separated` |
| Pulsed CO₂RR | `maximin` | `2473/52250` | `separated` |
| Fixed-bed thermal MeOH | `maximin` | `402364/13457375` | `separated` |

### 10.5 Single-Threaded Lean 4.36.0 Audit (`-j1`)

| Audit Sample | Candidates Verified | Obligations Verified | Axiom Check (`CollectAxioms`) | Notes |
| :--- | :---: | :---: | :--- | :--- |
| Stratified heldout sample | `5/6` | `10/12` | `{Classical.choice, Quot.sound, propext}` | Conservation perturbation `fixture:heldout-04` fails as expected (`L4_LEAN_COMPILE_FAILED`) |
| First-pass generated candidates across routes/tasks | `12/12` | `24/24` | `{Classical.choice, Quot.sound, propext}` | Scope restricted to network stoichiometric balance and first-reaction positive balancing |

---

## 11. Trust Base, Scope & Non-Claims

### 11.1 Trusted Computing Base (TCB)

The correctness of v3.0.0 outputs relies on:

1. The Python 3.11+ runtime and standard library (`json`, `hashlib`, `fractions`, etc.).
2. `z3-solver>=5.0` for `QF_LRA` applicability-domain checks and v2 screening.
3. The `Lean 4 v4.36.0` kernel, `Lean.Util.CollectAxioms`, and the read-only precompiled `.olean` libraries (`chemlib`: 215 modules; `FormalChem`: 362 modules).
4. The SHA-256 digest integrity of locked benchmark manifests (`MANIFEST.json`) and canonical contract vectors (`canonical_vectors.json`).

### 11.2 Explicit Non-Claims & `not_run` Boundaries

To avoid overstating formal or empirical guarantees, the following boundaries hold across `v3.0.0`:

- **No wet-lab measurements (`lab_measured = 0`, `not_run`)**: No physical laboratory experiments were executed. All v3 benchmark results are derived exclusively from offline public synthetic and literature datasets.
- **No online LLM API execution (`not_run`)**: No external or online LLM endpoints were called during development verification or benchmark evaluation. Route C executes deterministically offline using `RuleGuidedRepairClient`.
- **Private custody not verified (`private_custody_verified = false`, `not_run`)**: Cross-repository E2E runs exercised public synthetic/literature fixtures only and did not verify private data custody workflows.
- **Scope of Lean 4 certificates**: Lean 4 proofs certify declared stoichiometric and rational obligations (specifically network stoichiometric balance and first-reaction positive balancing). They do **not** verify the correctness of the Python codebase, Z3 solver internals, simulation oracle physics, or empirical truth in a real reactor or electrochemical cell.
- **No autonomous laboratory dispatch**: OED recommendations and compiled protocols are strictly advisory (`advisory_only = true`, `can_auto_dispatch = false`, `requires_human_approval = true`) and require human review before any laboratory execution.
