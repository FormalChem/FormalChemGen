# Multiscale OED Bridge & Domain Catalog Expansion Roadmap

- **Status:** `planned` (building directly on the `v1.0.0` `system_ref@2` bridge, $n$-D Krawczyk engine, and 50-morphism `chemlib@v0.5.0` catalog)
- **Target Scope:** Live integration with `FormalChemLab` Modules 2–5, richer registered `IntervalEvaluatorBackend` / `SimulationBackend` plugins, and expansion of declarative YAML catalogs across additional `chemlib@v0.5.0` modules.

---

## 1. Current Baseline (`v1.0.0`)

FormalChemGen `v1.0.0` already provides:
- **Open Cross-Disciplinary Catalog (`catalog.py`, `catalogs/chemlib_v05_core.yaml`):** 50 typed chemical morphisms (36 primary laws + 14 connectors/specializations) spanning 16 `chemlib@v0.5.0` subdomains and 36 compiled modules, validated directly against all 136 discovered `chemlib` modules.
- **Pure-`Fraction` Interval & General $n$-D Krawczyk Engine (`intervals.py`, `krawczyk.py`):** Shared `Budget` work limits, relative-scaled negative-exponent `exp_rat_bounds`, `sqrt_interval`, `log_rat_bounds`, and arbitrary-$n$ `solve_krawczyk` with Gauss-Jordan exact preconditioners and Neumann-series implicit parameter sensitivities.
- **Pluggable Evaluation & Discovery (`backends.py`, `discover.py`):** `RegistryEvaluatorBackend` dispatching numeric simulations (`semantics_ref`) and interval residuals/observables (`IntervalResidualSpec.evaluator_ref`), alongside `RuleBasedProposer` and `LLMProposer`.
- **Complete `FormalChemLab` Sidecar Bridge (`lab_bridge.py`):** Strict validation of `system_ref@2` (plus read-only backward compatibility for archived `mechanism_ref@1` sidecars), `parameter_interval@1`, `observable_observation@1`, `model_discrepancy_cert@1`, `discrimination_task@1`, and `discrimination_result@1` with verbatim non-normalized external rational digests (`lab_canonical_sha256`), `export_competing_ensemble` OED separation matrices, and read-only `EmpiricalDiscoveryOverlay` (`certificates_untouched=True`, verified in `benchmarks/v1_lab_interval_benchmark.py`).

---

## 2. Track A — Live Integration with `FormalChemLab` Modules 2–5

All cross-repository exchanges preserve **zero runtime import coupling**, communicating strictly through canonical SHA-256-verified JSON bundles (`system_ref@2` + `@1` sidecars):

1. **Module 2 (Experimental Uncertainty & Observation Curation):** Ingest live `observable_observation@1` bundles produced by `FormalChemLab` with verbatim `lab_canonical_sha256` digests (preserving original external rational strings without normalization) and optional `domain_validator` hooks for experiment-specific protocol predicates.
2. **Module 3 (Contrapositive Falsification):** Exchange `model_discrepancy_cert@1` and `discrimination_result@1` bundles bidirectionally while maintaining the strict three-way epistemic boundary (`falsified_hard_bound` vs. `inconsistent_at_coverage` vs. `claimed_falsified_unverified`), prohibiting `python_interval` from claiming `proof_status="verified"`, and keeping all Lean certificates untouched (`certificates_untouched=True`).
3. **Module 4 (Protocol Safety Compilation):** Consume safety-feasible `condition_domain` envelopes from `FormalChemLab` so `export_competing_ensemble` evaluates OED separation grids strictly inside safety-approved operating bounds.
4. **Module 5 (Online Safety Guardrails & Sequential OED):** Support closed-loop OED iteration where updated safe operating boxes and newly audited observations update `EmpiricalDiscoveryOverlay` and trigger fresh `discrimination_task@1` exports without mutating verified `DiscoveryRun` or Lean certificate bytes.

---

## 3. Track B — Registered Interval/Krawczyk & Vector-Field Discrepancy Backends

1. **Multi-Domain Registered Evaluators:** Expand reference plugins for `RegistryEvaluatorBackend` (`SimulationBackend` and `IntervalEvaluatorBackend`) covering coupled electrochemistry, mass-transport, and binding kinetics so discovered `ComposedSystem` topologies can be evaluated with certified `solve_krawczyk` boxes and `IntervalPrediction` bounds end-to-end.
2. **Vector-Field Discrepancy Propagation:** Build reference interval propagators utilizing the already-validated `delta_semantics="vector_field_bound"` five-field contract (`initial_bound_d0`, `trajectory_bound_dX`, `input_bound_dU`, `lipschitz_Lx`, `lipschitz_Lu`) for transient ODE discrimination problems.
3. **Optional Lean Disjointness Witnesses:** Provide reusable `ProofBundle` helpers certifying rational interval endpoint separation in Lean `v4.36.0` (standard axioms only) while keeping Python interval enclosure premises explicitly declared and separated from kernel proofs.

---

## 4. Track C — Declarative Catalog Coverage Across All 136 `chemlib@v0.5.0` Modules

Expand declarative YAML catalogs (under `formalchemgen/catalogs/` or user-supplied `MorphismCatalog.load_yaml` files) beyond the initial 36-module core catalog toward broader coverage of the 136 compiled `chemlib@v0.5.0` modules:

- **Priority Expansion Areas:**
  - Additional electrocatalysis and surface-coverage laws (`ButlerVolmer`, `Simplex`, `TemkinIsotherm`, `MarsVanKrevelen`, `ActivityCoefficients`);
  - Reaction engineering and non-isothermal reactor networks (`Reactors`, `OpenNetworks`, `PetriNet`, `PlaceInvariants`, `TInvariants`);
  - Photochemistry, spectroscopy, and kinetic isotope effect laws (`KineticIsotopeEffect`, multi-state binding/quenching networks).
- **Mandatory Acceptance Criteria:** Every catalog addition or evaluator plugin must:
  1. Pass `catalog.validate_against_backend(backend)` against compiled `chemlib@v0.5.0` with zero duplicate YAML keys and exact 7D SI `Dimension7D` port signatures;
  2. Supply honest `MonotoneEdgeSpec` domain/codomain metadata and `CalibratedParameterSpec` basis/provenance annotations;
  3. Preserve zero domain-specific branching in `compose.py`, `screen.py`, `backends.py`, and `discover.py`;
  4. Pass all four adversarial rubrics in [`review/rubrics/`](../review/rubrics/README.md) and deterministic benchmark verification.
