# Multiscale OED Bridge & Mechanism Family Expansion Roadmap

- **Status:** `planned` (building directly on `v0.3.0` `@1` contract bridge and `v0.4.1` NH3 falsification/OED suite)
- **Target Scope:** Live integration with `FormalChemLab` Modules 2–5, hardening of the NH3 synthesis suite, and onboarding of new catalytic and electrochemical mechanism families.

---

## 1. Current Baseline (`v0.4.1`)

FormalChemGen `v0.4.1` already provides:
- **Five verified mechanism families** (`her_surface`, `oer_surface`, `catalytic_reactor`, `nh3_thermal`, `nh3_electro`), each backed by 7 locked Lean `v4.36.0` certificate theorems (35 total) and exact rational interval evaluators.
- **Complete `@1` sidecar exchange (`lab_bridge.py`):** Bidirectional validation of `mechanism_ref@1`, `parameter_interval@1`, `observable_observation@1`, `model_discrepancy_cert@1`, `discrimination_task@1`, and `discrimination_result@1`, plus the `FormalChemGen`-produced `formalchemgen.competing_mechanism_ensemble@1` sidecar and read-only `EmpiricalDiscoveryOverlay` (`certificates_untouched=True`).
- **NH3 Synthesis Falsification & OED Suite (`examples/nh3_falsification/run_nh3_falsification.py`):**
  - 8 thermal candidate kinds (`NH3_PureDissociative`, `NH3_HAssisted_NNH`, `NH3_AssociativeDistal`, `NH3_AssociativeAlternating`, `NH3_MvK_DirectSplit`, `NH3_MvK_DistalVacancy`, `NH3_Electride_HStorage`, `NH3_MvK_PreReduced_Transient`, plus `NH3_ParallelCleavage`) and 4 electrochemical candidate kinds (`NH3_Aqueous_CHE_Dissociative`, `NH3_Aqueous_CHE_Associative`, `NH3_LiSEI_BulkMetal`, `NH3_LiSEI_UnderpotentialAlloy`, plus `NH3_LiSEI_LiHCompeting`);
  - Pure-`Fraction` Frumkin isotherm, Peng–Robinson non-ideal gas fugacity, and 2D Krawczyk surface coverage enclosures (`krawczyk_interval.py`);
  - 16 audited observations across 10 source groups with strict `hard_bound` vs. `expanded_uncertainty` / `standard_uncertainty` separation, optional Tier B Lean rational disjointness witness (`verify_disjointness_lean_witness`), and 3 competing-mechanism OED campaigns (`ru_frumkin_vs_h_assisted`, `mvk_high_precision_gamma`, `mvk_prereduced_transient_nier`).

---

## 2. Track A — Live Integration with `FormalChemLab` Modules 2–5

All cross-repository exchanges preserve **zero runtime import coupling**, communicating strictly through canonical SHA-256-verified `@1` JSON bundles:

1. **Downstream Family Enum Registration:** Coordinate registration of `nh3_thermal` and `nh3_electro` in `FormalChemLab`'s `mechanism_ref@1` validator (explicitly flagged via `family_extension.downstream_enum_update_required: true` in `falsification_scorecard.json`) without altering `v0.3.0` default references (`FormalChemGen@0.3.0`) on legacy families.
2. **Module 2 (Experimental Uncertainty & Observation Curation):** Ingest live `observable_observation@1` bundles produced by `FormalChemLab` with verbatim `lab_canonical_sha256` digests, enforcing exact quantity/unit matching and protocol-predicate validation (such as `charge_min`, `above_bulk_equilibrium`, `HOR_anode`, `diglyme`, `nanoparticle`, `P_total`) without silently dropping discrete protocol flags.
3. **Module 3 (Contrapositive Falsification):** Exchange `model_discrepancy_cert@1` and `discrimination_result@1` bundles bidirectionally while maintaining the strict three-way epistemic boundary (`falsified_hard_bound` vs. `inconsistent_at_coverage` vs. `claimed_falsified_unverified`) and zero mutation of Lean certificates (`certificates_untouched=True`).
4. **Module 4 (Protocol Safety Compilation):** Consume safety-feasible condition domains from `FormalChemLab` so `export_competing_ensemble` evaluates OED separation grids strictly inside safety-approved operating envelopes (temperature, pressure, potential, gas-composition, and flammability/hydrolysis limits).
5. **Module 5 (Online Safety Guardrails):** Support closed-loop OED iteration where updated safe operating boxes and newly audited experimental observations refine the `EmpiricalDiscoveryOverlay` and trigger fresh `discrimination_task@1` exports without re-entering or mutating verified Lean statements.

---

## 3. Track B — NH3 Synthesis Suite Hardening

1. **Vector-Field Discrepancy Bounds:** Extend NH3 interval predictions beyond additive `observable_residual` allowances (`delta_space="linear"`) to support certified `vector_field_bound` discrepancy propagation (`initial_bound_d0`, `trajectory_bound_dX`, `input_bound_dU`, `lipschitz_Lx`, `lipschitz_Lu`) where transient ODE trajectories govern discrimination (e.g., pre-reduced MvK lattice isotope exchange).
2. **Upstream Reserved Module Activation:** Once `FormalChem` `v0.5` finalizes the three NH3-reserved modules (`SurfaceAndCatalysis.TemkinIsotherm`, `OrganicAndInorganic.KineticIsotopeEffect`, `Thermodynamics.ActivityCoefficients`), upgrade NH3 kinetic isotope effect (`kie_H2_D2`) and non-ideal activity calculations to bind directly to kernel-verified Lean theorems while preserving the 16-module NH3 narrow guard.
3. **Tier B Witness Expansion:** Generalize `verify_disjointness_lean_witness` for multi-cell Krawczyk covers while keeping Tier A `python_interval` premises (`cover`, `enclose`) explicitly separated from Lean-verified rational endpoint separation (`B_rational_disjointness_witness`).

---

## 4. Track C — New Catalytic & Electrochemical Mechanism Families

Future mechanism families will follow the verified **Tier B** onboarding contract defined in [GOVERNANCE.md](../GOVERNANCE.md) and [DECISION_MAKING.md](../DECISION_MAKING.md):

- **Candidate Target Domains:**
  - **Electrocatalytic CO2 Reduction (CO2RR) / C–C Coupling:** Competing C1 (CO/formate) vs. C2 (C–C dimerization) proton-coupled electron-transfer pathways with explicit Faradaic efficiency and carbonate/pH mass-transport proxy boundaries.
  - **Oxygen Reduction Reaction (ORR) 2e⁻ vs. 4e⁻ Selectivity:** Competing H2O2 vs. H2O cycles extending the 4-step OER PCET surface formalism and Wegscheider cycle balance.
  - **Coupled Non-Isothermal Reactor Networks:** Multi-bed or recycle reactor trains generalizing `catalytic_reactor` beyond single-lumped Semenov proxies once upstream `FormalChem` reactor theorems expand.
- **Mandatory Promotion Gate:** Every candidate family must provide:
  1. Frozen `MechanismGraph` factory with honest `scale_layer`, `AssumedConstraint`, and `CalibratedParameterSpec` metadata;
  2. Complete 7-theorem (or explicitly scoped RFC-approved) Lean `v4.36.0` certificate pair with zero `sorry`, zero `native_decide`, standard axioms only, and zero `weak.linter.mathlibStandardSet` warnings on generated `Proof.lean`;
  3. Pure-`Fraction` outward-rounded interval evaluator with explicit $\delta$ decomposition and independent numerical cross-check;
  4. Deterministic positive and fault-injection benchmarks;
  5. Full pass across all four adversarial rubrics in [`review/rubrics/`](../review/rubrics/README.md).
