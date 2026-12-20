# FormalChemGen `v2.0.0` Architecture Specification

This document specifies the architecture, module boundaries, mathematical soundness invariants, evidence qualification rules, Lean `v4.36.0` certification contract, and `FormalChemLab` JSON interchange for **FormalChemGen `v2.0.0`**.

---

## 1. Design Thesis (`v1.x` $\to$ `v2.0.0`)

`FormalChemGen v1.x` explored open-ended cross-paper law recombination and evolutionary discovery over a declarative morphism catalog. Practical electrochemistry evaluation on multi-paper continuous-flow Li-NRR systems exposed two structural failure modes: (i) grafting an individual rate law or salt across incompatible reactors breaks unmodeled cross-component interactions (e.g., sulfur-bearing `LiNTf2` poisoning a `PtAu` HOR anode), and (ii) fitting simplified static equations directly to mixed or unverified literature numbers without condition auditing or discrepancy propagation produces overconfident operating recommendations.

`FormalChemGen v2.0.0` pivots to a **single-system, evidence-gated mechanistic workflow**:

1. Represent one complete physical system (electrodes/compartments, stoichiometry, wide physical parameter priors, operating variables, linear hardware/barrier bounds, and nonlinear safety bounds) with batch-structured experimental records and explicit `conditions_meta`.
2. Audit cross-experiment condition differences (`audit.py`) before inversion—rejecting mixed training regimes, flagging shared-batch correlations and confounded external references, and separating same-structure baselines from cross-structure external ceilings.
3. Invert measurement intervals via exact rational **Set-Membership Inversion (SIVIA)** with inclusion-preserving contraction and a constant output-side discrepancy bound $\delta$.
4. Propagate $\delta$ directly into robust operating-window screening, strict dominance, kinetic failure controls, and OED separation (`optimize.py`), rejecting zero-gap OED designs.
5. Enforce a four-stage evidence qualification gate (`workflow.py`) so literature-only or holdout-failing runs block formal recommendations and emit a bounded local calibration plan instead.
6. Certify stoichiometry and exact rational inequalities in **Lean `v4.36.0`** (`CollectAxioms` standard 3 axioms, zero linter warnings) and exchange immutable JSON sidecars (`system_ref@2`, `experiment_observation@2`, `discovery_feedback@2`, etc.) with **`FormalChemLab`**.

The complete `v1.2.0` codebase remains permanently preserved in git history on `main`.

---

## 2. Layered Acyclic Module Inventory

`formalchemgen/` comprises **5 non-upward acyclic layers and 17 modules (5,995 lines)**:

| Layer | Module | Lines | Responsibility |
| --- | --- | ---: | --- |
| 0 | `formalchemgen/canonical.py` | 101 | Package version constant (`PACKAGE_VERSION`), exact `Fraction` conversion, canonical JSON/SHA-256 serialization (`CanonicalMixin`), Lean identifier guard |
| 0 | `formalchemgen/units.py` | 99 | 7D SI exact rational dimensional algebra |
| 0 | `formalchemgen/intervals.py` | 299 | Closed pure-`Fraction` interval arithmetic (`RatInterval`), outward rounding, transcendental enclosures, `Budget` |
| 0 | `formalchemgen/lean_backend.py` | 230 | Read-only zero-`lake` discovery and SHA-256 anchoring of compiled `Chemlib` / `ChemPaperLib` `.olean` modules |
| 1 | `formalchemgen/model.py` | 199 | Frozen mechanistic model schema (`Species`, `Reaction`, `ParameterSpec`, `OperatingVariable`, `LinearConstraint`, `ObservableSpec` with inclusion-monotone `discrepancy_propagation`, `SafetySpec`, `MechanisticModel`, batch/metadata-enriched `Observation`) and exact `monotone_enclosure` |
| 1 | `formalchemgen/audit.py` | 98 | Cross-experiment condition-difference auditing (`audit_experiment_conditions`), external ceiling records (`ExternalReference`, `ExternalReferenceComparison`), and local calibration planning (`propose_local_calibration_plan`) |
| 1 | `formalchemgen/constraints.py` | 61 | Exact rational Z3 `QF_LRA` screening (`screen_operating_point`, `screen_box_linear_relaxation`) with subset-minimal `unsat_core` |
| 2 | `formalchemgen/inversion.py` | 189 | Exact rational SIVIA (`invert_parameters`) with fixed-point contractor loop, strict 3-state `FeasibleParameterSet`, and `validate_out_of_sample` |
| 2 | `formalchemgen/optimize.py` | 234 | Discrepancy-propagated robust evaluation (`evaluate_robust`), exact branch-and-bound paired gain (`evaluate_paired_gain`), operating-window optimization in `"uncoupled"` or `"paired"` mode with external reference comparisons (`optimize_operating_window`), and max-gap OED rejecting zero-gap designs (`design_discriminating_experiment`) |
| 3 | `formalchemgen/cert.py` | 325 | Lean `v4.36.0` `Statement`/`Proof` synthesis (`robust_dominance_certified` vs `paired_dominance_certified`), lexical guard, `CollectAxioms` audit, Mathlib linter check, and hash-locked `verify_certificate` |
| 3 | `formalchemgen/lab_bridge.py` | 580 | `FormalChemLab` JSON contract validation and bidirectional codecs (`system_ref@2` 16-key extended format, `experiment_observation@2`, `discovery_feedback@2`, `model_discrepancy_cert@1`, `observable_observation@1`, `parameter_interval@1`, `discrimination_task@1`, `discrimination_result@1`), v2 exporters/importers, and `ingest_discovery_feedback_v2` |
| 4 | `formalchemgen/workflow.py` | 113 | End-to-end `run_v2_pipeline` orchestrating condition audit, inversion, holdout validation, 4-stage evidence qualification, discrepancy-propagated optimization (`dominance_mode`), optional OED, optional `skip_lean` gate (`blocked_pending_lean_certification`), Lean certification, and Lab JSON emission |
| 4 | `formalchemgen/io_spec.py` | 682 | Exact token-level AST formula compiler (`compile_formula`, recursive derived `discrepancy_propagation`), strict JSON/CSV project loader (`load_project`, `run_project`), and starter project scaffolder (`init_project` with `minimal`, `electrochem` and `thermal_meoh` templates) |
| 4 | `formalchemgen/report.py` | 2681 | Pure-stdlib deterministic offline interactive HTML (`report.html`, CSP-hardened, SVG interval chart, filterable/sortable paginated explorer), Markdown (`report.md`), and concise terminal summary (`format_terminal_summary`) |
| 4 | `formalchemgen/cli.py` | 94 | CLI entry points: `doctor`, `init-project`, `run`, `demo-nature2024`, `demo-co2rr2021`, `demo-meoh2025`, `validate-lab-contract` (supporting `--skip-lean`, `--summary`/`--json`, and automatic report emission) |
| 4 | `formalchemgen/__main__.py` | 4 | `python -m formalchemgen` dispatcher |
| 4 | `formalchemgen/__init__.py` | 6 | Package version and public API facade (`__version__`, `evaluate_paired_gain`, `compile_formula`, `init_project`, `load_project`, `run_project`) |

Verification, documentation, and example artifacts:
- `benchmarks/v2_core_benchmark.py` (262 lines): deterministic end-to-end verification suite covering P1–P3 invariants, paired dominance checks, Lean certification, and process-isolated `FormalChemLab` round-trip.
- `benchmarks/v2_co2rr_benchmark.py` (128 lines): cross-domain CO₂RR verification suite covering non-monotone volcano inversion, 3 same-electrode holdouts, native paired dominance on `j_C2H4_avg`, salt-solubility and cross-cathode counterfactuals, Lean 4 CO₂RR stoichiometry and `paired_dominance_certified`, and `FormalChemLab` dual-potential `pulsed_chronoamperometry` round-trip.
- `benchmarks/v2_thermal_meoh_benchmark.py` (141 lines): non-electrochemical fixed-bed thermal CO₂-to-methanol verification suite covering neutral gas-phase Lean 4 stoichiometry, converged 4D SIVIA with 4× GHSV holdout, Cu-sintering bed-temperature safety wall, cross-calcination audit rejection, and `FormalChemLab` `reactor_thermal` fixed-bed round-trip with `CuMn_Al2O3::SO2` sulfur-poisoning counterfactual.
- `benchmarks/v2_usability_benchmark.py` (205 lines): Lean-free verification suite covering exact token-level formula compilation, recursive discrepancy propagation parity against Li-NRR and thermal MeOH, strict JSON/CSV rejection diagnostics, `--skip-lean` trust boundary, `init-project` + `run` CLI workflows, and deterministic XSS-escaped `report.html` / `report.md` generation.
- `examples/nature2024_li_nrr_v2/run_case.py` (421 lines): continuous-flow Li-NRR two-stage case (Li, S. et al., *Nature* 629, 92–97, 2024, `10.1038/s41586-024-07276-5`) with external ceiling comparisons, simulated `experiment_observation@2` calibration round-trip, dynamic candidate protocol reconciliation, and optional `live_openalex` / `skip_lean` arguments (exposed via `formalchemgen demo-nature2024`).
- `examples/xu2021_co2rr_v2/run_case.py` (372 lines): pulsed anti-salt-precipitation CO₂RR MEA case (Xu, Y. et al., *ACS Energy Lett.* 6, 809–815, 2021, `10.1021/acsenergylett.0c02401`) with Huang 2021 / She 2024 external ceilings, native `dominance_mode="paired"` optimization on `j_C2H4_avg`, `FormalChemLab` `pulsed_chronoamperometry` round-trip, and optional `skip_lean` (exposed via `formalchemgen demo-co2rr2021`).
- `examples/cma2025_thermal_meoh_v2/run_case.py` (431 lines): non-electrochemical fixed-bed thermal CO₂ hydrogenation to methanol case (`CMA 400` `CuMn/Al2O3`, *ACS Omega* `10.1021/acsomega.5c11195`, `PMC12902845`) with `CMA 600` / Wang 2017 external ceilings, `FormalChemLab` `reactor_thermal` fixed-bed round-trip, and optional `skip_lean` (exposed via `formalchemgen demo-meoh2025`).
- `docs/quickstart_custom_system.md` (224 lines): custom-system onboarding guide covering both the zero-Python JSON/CSV workflow with the `minimal`, `electrochem` and `thermal_meoh` templates and full Python + Lean `v4.36.0` integration.
- `docs/worked_cases.md` (74 lines): end-to-end reference for the Li-NRR, pulsed CO₂RR and fixed-bed thermal methanol worked cases, preserving exact rational results, DOIs, holdout intervals, Lean theorem counts and `FormalChemLab` round-trip details.
- `docs/README.md` (65 lines): Diátaxis documentation hub indexing tutorials, worked examples, architecture and contract references, governance documents, and the preserved `v0.1`–`v1.1` architecture archives.

---

## 3. Mathematical Soundness & Evidence Invariants

### 3.1 Zero-Overestimation Monotone Enclosure & HC4 Contraction (`model.py`, `inversion.py`)
- Naive natural interval arithmetic overestimates rational expressions when a parameter appears multiple times (the interval dependency problem).
- `ObservableSpec.enclose(box, u)` first checks `monotonic_signs`: whenever every parameter in `box` has a declared constant partial-derivative sign in `{-1, 0, +1}`, `monotone_enclosure` evaluates the exact lower/upper extremal corners in two exact `Fraction` evaluations—eliminating dependency overestimation completely. Otherwise it falls back to `evaluate_interval(box, u)`.
- Before classification and bisection, `invert_parameters` iterates any provided `contract_box(box, u, admissible)` contractor to fixed point and enforces **inclusion preservation** (`box[k].contains(updated[k])` for every parameter, raising `ValueError` if a contractor attempts to expand or alter the domain).

### 3.2 Condition Comparability Audit & Strict 3-State SIVIA (`audit.py`, `inversion.py`)
- Before inversion begins, `audit_experiment_conditions` inspects every key in `Observation.conditions_meta` across training and holdout observations:
  - If any unmodeled metadata key varies across training observations or contains `"unknown"`, `run_v2_pipeline` rejects mixed inversion (`ValueError`).
  - Holdout observations whose unmodeled metadata differs from the training regime are excluded from in-regime holdout checks (`excluded_holdout_ids`) rather than silently mixed.
  - Observations sharing a `batch_id` are flagged in `shared_batch_groups`; external references with multiple simultaneous changes are preserved in `confounded_references`.
- Model discrepancy $\delta$ (`discrepancy_delta`) is supplied as a constant `RatInterval` per observable across all operating points (never tuned per condition).
- For an observation $Y_\text{obs}(u)$, the admissible model-output set is $Y_\text{adm}(u) = Y_\text{obs}(u) - \delta$ (so $\exists d \in \delta$ with $y(\theta, u) + d \in Y_\text{obs}(u)$).
- `FeasibleParameterSet.status` enforces strict three-state semantics:
  - `"feasible"` iff `len(inner) > 0`;
  - `"indeterminate"` iff `len(inner) == 0` and `len(boundary) > 0`;
  - `"falsified"` **only** when `len(inner) == 0` and `len(boundary) == 0` (100% pruned), explicitly reporting `falsified_object = ("model_structure", "discrepancy_delta", "prior_box")`.
- Reports `max_depth_reached`, `stop_reason` (`"converged"` when every remaining boundary box reached `min_width_ratio` or the cover completed without exhausting leaf/depth/time/bit caps; `"budget_exhausted"` when a resource cap stopped splitting; `"falsified"` when both `inner` and `boundary` are empty), `inner_volume_ratio`, `outer_volume_ratio`, and `pruned_volume_ratio`.

### 3.3 Z3 Screening, Discrepancy Propagation & OED Soundness (`constraints.py`, `optimize.py`)
- Z3 (`QF_LRA`, `unsat_core=True`) screens exact linear variable bounds, `model.linear_constraints`, and optional linear outer relaxations over a parameter box. Z3 `unsat` is a sound infeasibility certificate (shrunk by deletion to a subset-minimal `unsat_core`); Z3 `sat` **never** certifies nonlinear safety.
- `evaluate_robust` computes both `model_intervals` (exact outer cover over `feasible_set.outer`) and `intervals` (**propagating `discrepancy_delta`** via each observable's `discrepancy_propagation` hook or additive `delta[name]`).
- Every `SafetySpec` bound, `extra_min_bounds`, strict dominance check (`"uncoupled"` `J_worst(u) > J_best(u_baseline)` or `"paired"` `evaluate_paired_gain` over shared parameter boxes $\theta$ with independent worst-case discrepancies $\delta_u, \delta_0 \in \Delta$, without any `[0, 0]` self-comparison special case), kinetic failure control (`obs_hi(u) < failure_threshold`), and OED separation (`gap(Y_A(u), Y_B(u))`) is evaluated on the **discrepancy-propagated `intervals`**.
- `design_discriminating_experiment` returns `discriminating = False` and `recommended_point = None` whenever no jointly admissible point achieves `max_gap > 0` after discrepancy propagation; downstream `export_discrimination_task_v2` rejects non-discriminating results and `cert.py` omits `oed_separation_certified`.

### 3.4 Four-Stage Evidence Qualification & Out-of-Sample Validation (`workflow.py`, `inversion.py`)
- `run_v2_pipeline` enforces disjoint observation IDs between training and holdout sets. `validate_out_of_sample` requires the exact same `discrepancy_delta` used in inversion; its `consistent` flag is **necessary-only** (not falsified by the outer cover, not a positive proof of parameter validity).
- Evidence qualification classifies every feasible run into one of four stages:
  - `"local_validation_failed"` (`recommendation_status = "blocked_holdout_mismatch"`): any in-regime holdout observation is inconsistent.
  - `"literature_only"` (`recommendation_status = "blocked_pending_local_validation"`): all training observations are `evidence_tier == "literature"`.
  - `"needs_local_calibration"` (`recommendation_status = "blocked_pending_local_validation"`): missing qualified local replicate/blank training data, missing independent local holdout (`evidence_tier == "wet_lab_local"` with a non-empty `batch_id` distinct from all training batches), or non-empty unresolved model assumptions (`unmodeled_gaps`, `default_fallbacks`, `dropped_declarations`).
  - `"recommendation_candidate"` (`recommendation_status = "certified_recommendation"` if a dominating candidate exists and Lean verification ran, `"blocked_no_dominating_candidate"` if no candidate dominates, or `"blocked_pending_lean_certification"` when `skip_lean=True`): qualified local replicate/blank calibration + independent holdout pass + zero unresolved model assumptions.
- Only `"certified_recommendation"` populates `recommended_operating_point`; all blocked stages set `recommended_operating_point = None`, record `evidence_block` into `system_ref@2.assumption_discharge.unmodeled_gaps` (keeping `claim_scope = "partial_model_only"`), and emit `next_calibration_experiments` (empty when the sole blocker is `blocked_pending_lean_certification`).

---

## 4. Lean `v4.36.0` Certificate Architecture (`cert.py`)

`certify_v2_run` generates three immutable files in `out_dir`:

1. `<Prefix>Statement.lean`: Pure proposition definitions (`def ... : Prop := ...`) over `Chemlib.Foundations.Stoichiometry` (for `ElementBalanced`) and `Mathlib.Tactic.NormNum` (`ℚ` inequalities).
2. `<Prefix>Proof.lean`: Proves each required theorem (`stoichiometry_balanced`, and when applicable `hardware_bounds_satisfied` for an admissible target, `robust_dominance_certified` in `"uncoupled"` mode or `paired_dominance_certified` in `"paired"` mode, `failure_control_certified`, and `oed_separation_certified` when `oed.discriminating`) referencing the statement definitions.
3. `certificate_manifest.json`: Anchors `system_sha256`, `statement_sha256`, `proof_sha256`, `lean_toolchain`, `core_olean_sha256`, `lake_manifest_sha256`, `imported_module_olean_sha256`, and `required_theorems`.

Verification (`verify_certificate`) enforces symlink rejection (`O_NOFOLLOW`), canonical statement regeneration, lexical safety guarding (`check_proof_source_safety`), isolated Lean `v4.36.0` compilation (`-DautoImplicit=false -DrelaxedAutoImplicit=false`), kernel `Lean.Util.CollectAxioms` auditing (`{propext, Classical.choice, Quot.sound}` only), and zero warnings under `-Dweak.linter.mathlibStandardSet=true`.

> **Trust Boundary:** Lean certifies the exact stoichiometric balance and the emitted rational theorem statements; it does not formally verify the Python SIVIA loop itself. Likewise, `MechanisticModel.canonical_sha256()` (and thus `system_sha256` in `system_ref@2` and `certificate_manifest.json`) binds each observable's canonical `equation` string and `monotonic_signs` declaration rather than the Python callable bytecode of `evaluate_point`, `contract_box`, or `discrepancy_propagation`.

---

## 5. `FormalChemLab` JSON Contract Surface (`lab_bridge.py`)

Interoperability with `FormalChemLab` is strictly file/JSON-based with zero Python import coupling:

- **`system_ref@2` (16-key extended format):** Emitted by `export_system_ref_v2`, including sorted `material_ids` and `compartments`, multi-term `barrier_requirements` (`is_barrier=True`, `len(terms) >= 2` enforced by both exporter and validator), 5-key `assumption_discharge`, and `claim_scope` (`"candidate_for_lab_protocol_review"` only when `cert_status == "certificate_verified"` and all three unresolved-assumption lists—including any `evidence_block`—are empty; otherwise `"partial_model_only"`).
- **`experiment_observation@2`:** Validated by `validate_lab_contract` against the full 18-field `FormalChemLab` v2 schema (`exact_rational` `{num, den}`, `provenance_tier`, `evidence_strength`, `anomaly_preserved`, `data_sha256`), exported via `export_experiment_observation_v2`, and ingested back into exact `Observation` records via `import_experiment_observation_v2` (rejecting `anomaly_preserved=False` and optionally checking `expected_data_sha256`).
- **`parameter_interval@1`, `observable_observation@1`, `model_discrepancy_cert@1`, `discrimination_task@1`, `discrimination_result@1`:** Preserved with identical schema fields and `lab_canonical_sha256` input digests.
- **`discovery_feedback@2`:** Validated and ingested by `ingest_discovery_feedback_v2` without mutating mathematical certificates and without ever emitting a boolean `verified_compatible` status.
