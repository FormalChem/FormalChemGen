# FormalChemGen `v2.0.0` Architecture Specification

This document specifies the architecture, module boundaries, mathematical soundness invariants, Lean `v4.36.0` certification contract, and `FormalChemLab` JSON interchange for **FormalChemGen `v2.0.0`**.

---

## 1. Design Thesis (`v1.x` $\to$ `v2.0.0`)

`FormalChemGen v1.x` explored open-ended cross-paper law recombination and evolutionary discovery over a declarative morphism catalog. Practical electrochemistry evaluation on multi-paper continuous-flow Li-NRR systems exposed a structural limitation of fragment recombination: grafting an individual rate law or salt formulation across incompatible reactors either breaks unmodeled cross-component interactions (e.g., sulfur-bearing `LiNTf2` poisoning a `PtAu` HOR anode) or, once unsafe grafts are blocked, collapses back to the unimproved literature baseline.

`FormalChemGen v2.0.0` pivots to a **complete single-system mechanistic workflow**:

1. Represent one complete physical system (electrodes/compartments, stoichiometry, wide physical parameter priors, operating variables, linear hardware/barrier bounds, and nonlinear safety bounds).
2. Invert real experimental measurement intervals via exact rational **Set-Membership Inversion (SIVIA)** with inclusion-preserving contraction and a constant output-side discrepancy bound $\delta$.
3. Validate out-of-sample measurements against the certified outer cover (`inner ∪ boundary`) to detect physical regime breaks honestly.
4. Search admissible operating windows to certify **strictly worst-case dominating designs**, **guaranteed kinetic failure controls**, and **maximally discriminating OED experiments**.
5. Certify stoichiometry and exact rational design inequalities in **Lean `v4.36.0`** (`CollectAxioms` standard 3 axioms, zero linter warnings) and exchange immutable JSON sidecars with **`FormalChemLab`**.

The complete `v1.2.0` codebase remains permanently preserved in git history on `main`.

---

## 2. Layered Acyclic Module Inventory

`formalchemgen/` comprises **5 non-upward acyclic layers and 14 modules (2,167 lines)**:

| Layer | Module | Lines | Responsibility |
| --- | --- | ---: | --- |
| 0 | `formalchemgen/canonical.py` | 101 | Package version constant (`PACKAGE_VERSION`), exact `Fraction` conversion, canonical JSON/SHA-256 serialization (`CanonicalMixin`), Lean identifier guard |
| 0 | `formalchemgen/units.py` | 99 | 7D SI exact rational dimensional algebra |
| 0 | `formalchemgen/intervals.py` | 299 | Closed pure-`Fraction` interval arithmetic (`RatInterval`), outward rounding, transcendental enclosures, `Budget` |
| 0 | `formalchemgen/lean_backend.py` | 230 | Read-only zero-`lake` discovery and SHA-256 anchoring of compiled `Chemlib` / `ChemPaperLib` `.olean` modules |
| 1 | `formalchemgen/model.py` | 170 | Frozen mechanistic model schema (`Species`, `Reaction`, `ParameterSpec`, `OperatingVariable`, `LinearConstraint`, `ObservableSpec`, `SafetySpec`, `MechanisticModel`, `Observation`) and exact `monotone_enclosure` |
| 1 | `formalchemgen/constraints.py` | 61 | Exact rational Z3 `QF_LRA` screening (`screen_operating_point`, `screen_box_linear_relaxation`) with subset-minimal `unsat_core` |
| 2 | `formalchemgen/inversion.py` | 189 | Exact rational SIVIA (`invert_parameters`) with fixed-point contractor loop, strict 3-state `FeasibleParameterSet`, and `validate_out_of_sample` |
| 2 | `formalchemgen/optimize.py` | 100 | Robust evaluation over outer covers (`evaluate_robust`), operating-window optimization (`optimize_operating_window`), and max-gap OED (`design_discriminating_experiment`) |
| 3 | `formalchemgen/cert.py` | 321 | Lean `v4.36.0` `Statement`/`Proof` synthesis, lexical guard, `CollectAxioms` audit, Mathlib linter check, and hash-locked `verify_certificate` |
| 3 | `formalchemgen/lab_bridge.py` | 488 | `FormalChemLab` JSON contract validation (`system_ref@2` 16-key extended format, `discovery_feedback@2`, `model_discrepancy_cert@1`, `observable_observation@1`, `parameter_interval@1`, `discrimination_task@1`, `discrimination_result@1`), v2 exporters, and `ingest_discovery_feedback_v2` |
| 4 | `formalchemgen/workflow.py` | 68 | End-to-end `run_v2_pipeline` orchestrating inversion, holdout validation, robust optimization, optional OED, Lean certification, and Lab JSON emission |
| 4 | `formalchemgen/cli.py` | 33 | CLI entry points: `doctor`, `demo-nature2024`, `validate-lab-contract` |
| 4 | `formalchemgen/__main__.py` | 4 | `python -m formalchemgen` dispatcher |
| 4 | `formalchemgen/__init__.py` | 4 | Package version facade (`__version__`) |

Verification and example artifacts:
- `benchmarks/v2_core_benchmark.py` (132 lines): deterministic end-to-end verification suite.
- `examples/nature2024_li_nrr_v2/run_case.py` (363 lines): real continuous-flow Li-NRR case (Li, S. et al., *Nature* 629, 92–97, 2024, `10.1038/s41586-024-07276-5`) with optional live OpenAlex `FormalChemLab` pair-evidence round-trip.

---

## 3. Mathematical Soundness Invariants

### 3.1 Zero-Overestimation Monotone Enclosure & HC4 Contraction (`model.py`, `inversion.py`)
- Naive natural interval arithmetic overestimates rational expressions when a parameter appears multiple times (the interval dependency problem).
- `ObservableSpec.enclose(box, u)` first checks `monotonic_signs`: whenever every parameter in `box` has a declared constant partial-derivative sign in `{-1, 0, +1}`, `monotone_enclosure` evaluates the exact lower/upper extremal corners in two exact `Fraction` evaluations — eliminating dependency overestimation completely. Otherwise it falls back to `evaluate_interval(box, u)`.
- Before classification and bisection, `invert_parameters` iterates any provided `contract_box(box, u, admissible)` contractor to fixed point and enforces **inclusion preservation** (`box[k].contains(updated[k])` for every parameter, raising `ValueError` if a contractor attempts to expand or alter the domain).

### 3.2 Constant Output-Side Discrepancy & Strict 3-State SIVIA (`inversion.py`)
- Model discrepancy $\delta$ (`discrepancy_delta`) is supplied as a constant `RatInterval` per observable across all operating points (never tuned per condition).
- For an observation $Y_\text{obs}(u)$, the admissible model-output set is $Y_\text{adm}(u) = Y_\text{obs}(u) - \delta$ (so $\exists d \in \delta$ with $y(\theta, u) + d \in Y_\text{obs}(u)$).
- A parameter box $B$ is:
  - **pruned** if contraction empties $B$ or $y(B, u) \cap Y_\text{adm}(u) = \emptyset$ for any observation;
  - **inner** if $y(B, u) \subseteq Y_\text{adm}(u)$ for all observations;
  - **boundary** otherwise (split along its widest relative dimension up to `InversionBudget(max_leaves=4096, max_depth=20, min_width_ratio=1/64, max_sec=60, max_bits=4096)`).
- `FeasibleParameterSet.status` enforces strict three-state semantics:
  - `"feasible"` iff `len(inner) > 0`;
  - `"indeterminate"` iff `len(inner) == 0` and `len(boundary) > 0`;
  - `"falsified"` **only** when `len(inner) == 0` and `len(boundary) == 0` (the pruned cover exhausts 100% of the prior box), explicitly reporting `falsified_object = ("model_structure", "discrepancy_delta", "prior_box")`.
- Reports `max_depth_reached`, `stop_reason` (`"converged"` when every remaining boundary box reached `min_width_ratio` or the cover completed without exhausting leaf/depth/time/bit caps; `"budget_exhausted"` when a resource cap stopped splitting; `"falsified"` when both `inner` and `boundary` are empty), `inner_volume_ratio`, `outer_volume_ratio`, and `pruned_volume_ratio`.

### 3.3 Z3 vs. Interval Soundness Boundary (`constraints.py`, `optimize.py`)
- Z3 (`QF_LRA`, `unsat_core=True`) screens exact linear variable bounds, `model.linear_constraints`, and optional linear outer relaxations over a parameter box.
- **Asymmetric trust rule:** Z3 `unsat` is a sound infeasibility certificate (shrunk by deletion to a subset-minimal `unsat_core`). Z3 `sat` **never** certifies nonlinear safety.
- `evaluate_robust` computes exact interval enclosures across every leaf box in `feasible_set.outer` (`inner ∪ boundary`) and marks an operating point `admissible=True` only when Z3 returns `sat` **and** every `SafetySpec` holds across the entire outer hull (rejecting any mixed box).
- Strict dominance requires `J_worst(u) > J_best(u_baseline)` (plus any `extra_min_bounds` checked at the lower endpoint across `outer`). Kinetic failure controls require `admissible=True` and `obs_hi(u) < failure_threshold` across `outer`.

### 3.4 Out-of-Sample Holdout Validation (`inversion.py`, `workflow.py`)
- `run_v2_pipeline` enforces disjoint observation IDs between training and holdout sets.
- `validate_out_of_sample` requires the exact same `discrepancy_delta` used in inversion and checks every holdout point against the entire `feasible_set.outer` cover (optionally intersected with an analytically proved necessary prediction bound to eliminate spurious outer-box over-approximation). Its `consistent` flag is **necessary-only** (an overlap means the holdout observation is not falsified by the outer cover, not a positive proof that a single parameter point fits both training and holdout data).

---

## 4. Lean `v4.36.0` Certificate Architecture (`cert.py`)

`certify_v2_run` generates three immutable files in `out_dir`:

1. `<Prefix>Statement.lean`: Pure proposition definitions (`def ... : Prop := ...`) over `Chemlib.Foundations.Stoichiometry` (for `ElementBalanced`) and `Mathlib.Tactic.NormNum` (`ℚ` inequalities).
2. `<Prefix>Proof.lean`: Proves each required theorem (`stoichiometry_balanced`, `hardware_bounds_satisfied`, and when present `robust_dominance_certified`, `failure_control_certified`, `oed_separation_certified`) referencing the statement definitions.
3. `certificate_manifest.json`: Anchors `system_sha256`, `statement_sha256`, `proof_sha256`, `lean_toolchain`, `core_olean_sha256`, `lake_manifest_sha256`, `imported_module_olean_sha256`, and `required_theorems`.

Verification (`verify_certificate`) enforces:
- Symlink rejection (`O_NOFOLLOW`) and canonical statement regeneration check;
- Lexical safety guard (`check_proof_source_safety`) rejecting `sorry`, `admit`, `axiom`, `opaque`, `unsafe`, `native_decide`, custom macros/elaborators, and unapproved imports;
- Isolated Lean `v4.36.0` compilation with `-DautoImplicit=false -DrelaxedAutoImplicit=false`;
- Kernel `Lean.Util.CollectAxioms` audit verifying module ownership, proposition/theorem typing, absence of `axiomInfo`/`opaqueInfo`, and axiom subset of `{propext, Classical.choice, Quot.sound}`;
- Zero linter warnings under `-Dweak.linter.mathlibStandardSet=true`.

> **Trust Boundary:** Lean certifies the exact stoichiometric balance and the emitted rational theorem statements; it does not formally verify the Python SIVIA loop itself. Likewise, `MechanisticModel.canonical_sha256()` (and thus `system_sha256` in `system_ref@2` and `certificate_manifest.json`) binds each observable's canonical `equation` string and `monotonic_signs` declaration rather than the Python callable bytecode of `evaluate_point` or `contract_box`.

---

## 5. `FormalChemLab` JSON Contract Surface (`lab_bridge.py`)

Interoperability with `FormalChemLab` is strictly file/JSON-based with zero Python import coupling:

- **`system_ref@2` (16-key extended format):** Emitted by `export_system_ref_v2`, including sorted `material_ids` and `compartments`, multi-term `barrier_requirements` (`is_barrier=True`, `len(terms) >= 2`), 5-key `assumption_discharge` (`lean_assumptions`, `literature_conditions`, `default_fallbacks`, `dropped_declarations`, `unmodeled_gaps`), and `claim_scope` (`"candidate_for_lab_protocol_review"` only when `cert_status == "certificate_verified"` and all three unresolved-assumption lists are empty; otherwise `"partial_model_only"`).
- **`parameter_interval@1`, `observable_observation@1`, `model_discrepancy_cert@1`, `discrimination_task@1`, `discrimination_result@1`:** Preserved with identical schema fields and `lab_canonical_sha256` input digests.
- **`discovery_feedback@2`:** Validated and ingested by `ingest_discovery_feedback_v2` (checking `target_consumer == "FormalChemGen"`, reduced rational `delta_bound`, `proof_instance_ref` requirements when `lean_status == "verified"`, and `pair_id == "::".join(sorted(materials))` for `incompatibility_evidence`), never mutating mathematical certificates and never emitting a boolean `verified_compatible` status.
