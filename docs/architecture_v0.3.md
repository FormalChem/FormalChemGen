# FormalChemGen `v0.3` Architecture, Composition Certificates & `FormalChemLab` Bridge Specification

This document specifies the public architecture, Lean `v4.36.0` composition-certificate upgrade, multiscale modeling contract, exact rational interval propagation, and bidirectional `FormalChemLab` `@1` contract bridge for **FormalChemGen `v0.3.0`**.

Earlier specifications remain available for historical reference and preserved `v0.1`/`v0.2` interfaces:
- [architecture_v0.2.md](architecture_v0.2.md) — `v0.2.0` multi-domain models (`her_surface`, `oer_surface`, `catalytic_reactor`), Pareto discovery, and sandboxed proof-repair security model.
- [architecture_v0.1.md](architecture_v0.1.md) — `v0.1` HER microkinetics specification and 16-case fault-injection matrix.

---

## 1. Repository Layering, `ChemPaperLib.Composition` Provenance & Theorem Attribution

FormalChemGen `v0.3.0` preserves strict zero-overlap separation across the three-repository ecosystem:

- **`FormalChem / ChemPaperLib` (Pure Lean 4 Foundation, Lean `v4.36.0`):** Owns reusable chemical laws, stoichiometry, electrochemistry, reactor theory, and Petri-net / open-network / wiring-diagram composition modules. FormalChemGen consumes prebuilt `.olean` artifacts strictly read-only via `resolve_formalchem_root()` and never invokes `lake` or writes into `FormalChem`.
- **`FormalChemGen` (`v0.3.0`, Python Discovery, Certification & Interval Engine):** Constructs, mutates, screens, certifies (21 Lean theorems across 3 families), repairs proofs for, simulates, propagates exact rational intervals with model discrepancy $\delta$ through, and exports/ingests `@1` contract artifacts for candidate chemical mechanisms.
- **`FormalChemLab` (Experimental Data, Uncertainty & OED Companion):** Exchanges immutable JSON `@1` sidecars (`mechanism_ref@1`, `parameter_interval@1`, `observable_observation@1`, `model_discrepancy_cert@1`, `discrimination_task@1`, `discrimination_result@1`) with FormalChemGen over content-addressed digests with zero direct Python import coupling.

### 1.1 Read-Only `ChemPaperLib` Modules Consumed in `v0.3`

In addition to the 8 prebuilt `ChemPaperLib` foundation modules imported in `v0.2` (`Foundations.Units`, `Foundations.Stoichiometry`, `SurfaceAndCatalysis.Simplex`, `SurfaceAndCatalysis.LangmuirIsotherm`, `Kinetics.ArrheniusLaw`, `Electrochemistry.ButlerVolmer`, `Electrochemistry.NernstEquation`, `ChemicalEngineering.Reactors`), `v0.3` imports **5 prebuilt `ChemPaperLib.Composition` `.olean` modules** read-only (13 `ChemPaperLib` modules in total):

| `ChemPaperLib.Composition` Module | Symbols Consumed | Mechanism Families |
| --- | --- | --- |
| `ChemPaperLib.Composition.PetriNet` | `Net`, `IsPInvariant`, `Reachable`, `weightedMass` | `her_surface`, `oer_surface`, `catalytic_reactor` |
| `ChemPaperLib.Composition.PlaceInvariants` | `IsConservative`, `IsLeftKernel`, `isLeftKernel_intCast_iff`, `isLeftKernel_iff_conserved` | `her_surface`, `oer_surface`, `catalytic_reactor` |
| `ChemPaperLib.Composition.TInvariants` | `CyclicallyRealizable`, `cyclicallyRealizable_iff` | `her_surface`, `oer_surface`, `catalytic_reactor` |
| `ChemPaperLib.Composition.OpenNetworks` | `Side`, `Network`, `compose`, `compose_stoich`, `leftPlace`, `rightPlace`, `glue_boundary` | `oer_surface` |
| `ChemPaperLib.Composition.WiringDiagrams` | `Interface`, `Diagram`, `Assignment`, `System`, `singleWire`, `eval`, `substitute`, `paste`, `eval_substitute`, `eval_identity`, `RelCat.Hom.ext` | `catalytic_reactor` |

Only precompiled `.olean` modules present in the pinned `FormalChem` baseline are imported; no uncompiled upstream composition modules are referenced.

### 1.2 Surface-Projection Modeling Assumption (`H0_surface_projection_reservoir`)

Every generated `<Prefix>Statement.lean` file explicitly declares the surface-projection hypothesis at the top of the file and mirrors it in node `derived_constraints` as `H0_surface_projection_reservoir`:

- **Places ($P$):** `graph.surface_species` (`("vac", "H_ads")` for HER, `("vac", "OH_ads", "O_ads", "OOH_ads")` for OER, `("vac", "A_ads", "I_ads")` for CatalyticReactor).
- **Transitions ($T$):** `graph.all_reactions()` in canonical order, with `Net.input p t = reactant_map(t).get(p, 0)` and `Net.output p t = product_map(t).get(p, 0)`.
- **Reservoir Projection Boundary:** Non-surface species (gas, aqueous, electron) are treated as external reservoirs at constant chemical potential **solely within the surface-projected `PetriNet`**. Full-species conservation of elements, sites, and electric charge across all species remains proved separately by Theorem 1 (`ElementBalanced elemMatrix stoichMatrix`).

### 1.3 Three-Family 21-Theorem Certificate Specification (7 Theorems per Family)

`required_theorems_for_mechanism(graph)` upgrades each mechanism family from 5 to **7 mandatory Lean `v4.36.0` theorems** (21 theorems across the 3 families). All certificates remain dual-file (`<Prefix>Statement.lean` locked by SHA-256 + canonical regeneration, `<Prefix>Proof.lean` audited with zero `sorry`, zero `axiom`/`opaque` declarations, exact `Expr.const` kernel type binding, and `CollectAxioms` restricted to `{propext, Classical.choice, Quot.sound}`).

#### Family 1: `her_surface` (`formalchemgen/certificate.py`)

1–5. Preserved unchanged from `v0.1`/`v0.2`: `element_charge_balanced`, `port_dimensions_consistent`, `bv_rates_positive_and_ratio`, `simplex_inward_boundary`, `steady_state_in_simplex_and_root`.
6. **`her_surface_site_conservation`** (`PetriNet`, `PlaceInvariants`): For the graph-derived surface net `herSurfaceNet : Net (Fin nP) (Fin nT)`, proves `IsPInvariant herSurfaceNet (fun _ => 1)`, `IsConservative herSurfaceNet`, and `∀ m n, Reachable herSurfaceNet m n → weightedMass (fun _ => 1) n = weightedMass (fun _ => 1) m`.
7. **`her_surface_cycle_realizable`** (`TInvariants`): Dynamically computes all componentwise minimal nonzero natural vectors in the surface stoichiometric kernel via `surface_cycle_vectors(graph)` (using `z3.Optimize` over integer transition counts):
   - `VolmerHeyrovsky` / `VH_Asymmetric` (`[volmer, heyrovsky]`): proves `CyclicallyRealizable herSurfaceNet ![1, 1]`.
   - `VT` (`[volmer, tafel]`): proves `CyclicallyRealizable herSurfaceNet ![2, 1]`.
   - `VHT` (`[volmer, heyrovsky, tafel]`): proves the conjunction of both independent catalytic cycles `CyclicallyRealizable herSurfaceNet ![1, 1, 0] ∧ CyclicallyRealizable herSurfaceNet ![2, 0, 1]`.
   - **Boundary rejection:** If a `her_surface` graph admits no nonzero nonnegative surface T-invariant (for example, the `LangmuirTafel` donor graph whose forward surface projection contains only the single `tafel` transition `2 H_ads → 2 vac + H2`), `render_statement_lean` (and therefore `generate_certificate`) raises `ValueError("<name>: no nonzero nonnegative surface T-invariant")` rather than emitting a vacuous claim.

#### Family 2: `oer_surface` (`formalchemgen/cert_multidomain.py`)

1–5. Preserved unchanged from `v0.2`: `oer_element_charge_balanced`, `oer_port_dimensions_consistent`, `oer_nernst_arrhenius_bv_pos`, `oer_king_altman_simplex_and_steady`, `oer_equilibrium_zero_flux`.
6. **`oer_surface_site_conservation`** (`PetriNet`, `PlaceInvariants`): Proves unit-weight `IsPInvariant`, `IsConservative`, and `Reachable` surface-site conservation on `oerSurfaceNet : Net (Fin 4) (Fin 4)`.
7. **`oer_open_network_composition_and_cycle`** (`OpenNetworks`, `TInvariants`):
   - Partitions the 4-step OER surface cycle into two 2-step open subnetworks `oerFirstHalf := oerHalf 0` (`vac → OH_ads → O_ads`) and `oerSecondHalf := oerHalf 2` (`O_ads → OOH_ads → vac`), each with `Place := Fin 4`, `Transition := Fin 2`, and identity boundary embeddings `Function.Embedding.refl _`.
   - Forms `oerJoined := OpenNetworks.compose oerFirstHalf oerSecondHalf` and proves via `OpenNetworks.compose_stoich` and `glue_boundary` that for every `s : Side`, `t : Fin 2 ⊕ Fin 2`, and `p : Fin 4`, `oerJoined.stoich s t (leftPlace oerFirstHalf oerSecondHalf p)` recovers the exact 4-step surface coefficient `oerCoeff s ... p`.
   - Conjoins `CyclicallyRealizable oerSurfaceNet ![1, 1, 1, 1]`.
   - **Explicit Formal Scope Boundary:** The open-network stoichiometry recovery and the Petri-net cyclic realizability are stated as a **parallel conjunction** of two independently proved properties. Because `ChemPaperLib.Composition` does not currently provide a generic bridge theorem identifying `OpenNetworks.Network` with `PetriNet.Net`, this theorem makes **no claim of formal equivalence** between the two formalisms.

#### Family 3: `catalytic_reactor` (`formalchemgen/cert_multidomain.py`)

1–5. Preserved unchanged from `v0.2`: `reactor_element_site_balanced`, `reactor_port_dimensions_consistent`, `reactor_arrhenius_langmuir_bounds`, `reactor_pfr_beats_ncstr`, `reactor_semenov_runaway_boundary`.
6. **`reactor_surface_site_conservation_and_cycle`** (`PetriNet`, `PlaceInvariants`, `TInvariants`):
   - Proves unit-weight `IsPInvariant`, `IsConservative`, and `Reachable` surface-site conservation on `reactorSurfaceNet : Net (Fin 3) (Fin 3)` (`vac, A_ads, I_ads` × `adsorb_A, adsorb_I, surface_isom`).
   - Conjoins `CyclicallyRealizable reactorSurfaceNet ![1, 0, 1]`, certifying the active catalytic turnover loop (`adsorb_A` + `surface_isom`). Because the forward surface projection contains no return transition from the inhibited `I_ads` state reached by `adsorb_I`, `CyclicallyRealizable` (rather than full-transition `Consistent`) is the exact applicable property.
7. **`reactor_wiring_reachability`** (`WiringDiagrams`):
   - At statement-render time, verifies that the input `MechanismGraph` actually wires a `k_eff` carrier into a node exposing outputs `tau_pfr` and `tau_ncstr` (raising `ValueError` if that connection is absent).
   - Models the fixed sizing interface `sizingInterface : Interface := ⟨1, 2⟩` (`k_eff → {tau_pfr, tau_ncstr}`) as `sizingShell`, `sizingBranches`, `sizingSystems`, and `shellSystems`, and proves via `WiringDiagrams.eval_substitute` and `eval_identity` that the substituted expansion `expandedSizing` equals `WiringDiagrams.eval sizingShell shellSystems` and preserves boolean port reachability `∀ y : Fin 2, ((0 : Fin 1), y) ∈ expandedSizing.rel`.
   - **Explicit Formal Scope Boundary:** This theorem certifies **only** port-reachability preservation over the fixed `sizingInterface` (`k_eff → {tau_pfr, tau_ncstr}`) under wiring substitution. It does **not** replace dimensional consistency (Theorem 2, `reactor_port_dimensions_consistent`) or Semenov thermal runaway analysis (Theorem 5, `reactor_semenov_runaway_boundary`), and its Lean statement does not dynamically change when unrelated (non-`k_eff`) reactor topology elements are added or removed.

#### Attribution Summary: `ChemPaperLib.Composition` vs. `FormalChemGen`-Constructed Proofs

| Certificate Layer (`v0.3` Additions) | Reused Read-Only from `ChemPaperLib.Composition` | Constructed by `FormalChemGen` per Candidate Graph |
| --- | --- | --- |
| **Surface Site Conservation** (HER #6, OER #6, Reactor #6a) | `PetriNet.{Net, IsPInvariant, Reachable, weightedMass}`, `PlaceInvariants.{IsConservative, IsLeftKernel, isLeftKernel_intCast_iff, isLeftKernel_iff_conserved}` | Graph-derived surface net definitions (`herSurfaceNet`, `oerSurfaceNet`, `reactorSurfaceNet`) and finite kernel proofs (`fin_cases t <;> decide`) |
| **Surface Catalytic Cycles** (HER #7, OER #7b, Reactor #6b) | `TInvariants.{CyclicallyRealizable, cyclicallyRealizable_iff}` | Z3-computed minimal cycle vectors for HER (`surface_cycle_vectors`), fixed cycle witnesses for OER (`![1, 1, 1, 1]`) and Reactor (`![1, 0, 1]`), and finite kernel proofs (`fin_cases p <;> decide`) |
| **OER Open-Network Gluing** (OER #7a) | `OpenNetworks.{Side, Network, compose, compose_stoich, leftPlace, rightPlace, glue_boundary}` | Half-cycle decomposition (`oerHalf`, `oerFirstHalf`, `oerSecondHalf`, `oerJoined`) and per-side/per-transition/per-place stoichiometry recovery proof |
| **Reactor Sizing Wiring** (Reactor #7) | `WiringDiagrams.{Interface, Diagram, Assignment, System, singleWire, eval, substitute, paste, eval_substitute, eval_identity, RelCat.Hom.ext}` | Render-time graph port binding check (`k_eff → {tau_pfr, tau_ncstr}`), fixed `sizingInterface`/`sizingShell`/`sizingBranches` definitions, and substitution/reachability proof |

### 1.4 Compatibility & Digest Baseline Changes (`v0.2.0` $\to$ `v0.3.0`)

- **Preserved `v0.1` & `v0.2` Interfaces:** All `v0.1` and `v0.2` CLI entry points, benchmarks, schema types, and the 5 screening `check_id` values remain backward-compatible.
- **Expected `graph_sha256` Upgrade vs. Unchanged `spec_sha256`:** Adding `scale_layer`, `derived_constraints`, and `calibrated_params` to `MechanismNode` changes the canonical JSON serialization of every `MechanismGraph`. Consequently, `graph.canonical_sha256()` (`graph_sha256`) transitions to a new `v0.3` baseline relative to `v0.2`, whereas `graph.kinetic_spec.canonical_sha256()` (`spec_sha256`) is strictly unchanged.

---

## 2. Multiscale Assumptions, Canonical Units & Structural Fingerprinting

### 2.1 Multiscale Schema Extensions (`formalchemgen/schema.py`)

To make modeling scale, physical assumptions, and parameter calibration provenance explicit on every node without breaking callers that omit them, `schema.py` introduces three immutable contracts and extends `MechanismNode` with backward-compatible defaults:

- **`ScaleLayer`:** `Literal["electronic_dft", "elementary_surface", "microkinetic_network", "reactor_continuum"]`.
- **`AssumedConstraint(constraint_id, description, source_kind, reference)`:**
  - `source_kind: Literal["derived_theorem", "modeling_assumption", "conservation_law"]`.
  - All four text fields must be nonempty.
  - Shared module constants: `SURFACE_PROJECTION` (`H0_surface_projection_reservoir`), `MEAN_FIELD_COVERAGE` (`H1_mean_field_coverage`), and `BV_RATIO` (`H2_butler_volmer_ratio`).
- **`CalibratedParameterSpec(parameter, unit, basis, provenance, lower=None, upper=None)`:**
  - `basis: Literal["literature", "fitted", "assumed"]`.
  - Optional `lower`/`upper` bounds are exact `Fraction` values validated to satisfy `lower <= upper` when both are provided.
  - Helper `assumed_parameters(parameters)` builds tuples of `CalibratedParameterSpec` with `basis="assumed"` and `provenance="Nominal input to the illustrative mechanism."`.
- **`MechanismNode` new fields:**
  - `scale_layer: ScaleLayer = "elementary_surface"`
  - `derived_constraints: tuple[AssumedConstraint, ...] = ()`
  - `calibrated_params: tuple[CalibratedParameterSpec, ...] = ()`

### 2.2 Built-In Model Factory Annotations (`her_models.py`, `oer_models.py`, `reactor_models.py`)

Every built-in mechanism factory annotates its nodes with explicit scale layers, named assumptions, and calibrated parameter declarations. All nominal example parameters in the built-in factories are recorded honestly with **`basis="assumed"`**—never mislabeled as experimental `"literature"` values:

| Family | Node ID | `scale_layer` | Named `derived_constraints` | `calibrated_params` Basis |
| --- | --- | --- | --- | --- |
| `her_surface` | `bv_drive` | `microkinetic_network` | `H2_butler_volmer_ratio` | `assumed` |
| `her_surface` | `volmer_step`, `heyrovsky_step`, `tafel_recombination` | `elementary_surface` | `H0_surface_projection_reservoir`, `H1_mean_field_coverage` | `assumed` |
| `her_surface` | `thermal_drive` | `elementary_surface` | `H0_surface_projection_reservoir` | `assumed` |
| `her_surface` | `langmuir_adsorption` | `microkinetic_network` | `H0_surface_projection_reservoir`, `H1_mean_field_coverage` | `assumed` |
| `oer_surface` | `nernst_thermo` | `microkinetic_network` | `H0_surface_projection_reservoir`, `H1_nernst_reference` | `assumed` |
| `oer_surface` | `arrhenius_bv_drive` | `elementary_surface` | `H2_butler_volmer_ratio`, `H2_wegscheider_cycle_balance` | `assumed` |
| `oer_surface` | `oer_cycle` | `microkinetic_network` | `H0_surface_projection_reservoir`, `H1_mean_field_coverage`, `H2_wegscheider_cycle_balance` | `assumed` |
| `catalytic_reactor` | `arrhenius_kinetics` | `elementary_surface` | `H1_arrhenius_positivity` | `assumed` |
| `catalytic_reactor` | `langmuir_competitive_adsorption` | `microkinetic_network` | `H0_surface_projection_reservoir`, `H1_mean_field_coverage`, `H2_competitive_adsorption` | `assumed` |
| `catalytic_reactor` | `reactor_sizing` | `reactor_continuum` | `H3_first_order_plug_cstr_sizing` | `assumed` |
| `catalytic_reactor` | `semenov_thermal_safety` | `reactor_continuum` | `H4_lumped_semenov_proxy` | `assumed` |

### 2.3 Canonical SI Unit Mapping (`dimension_to_si_unit`)

`dimension_to_si_unit(dim: Dimension7D) -> str` provides a single deterministic mapping from 7D SI exponents to canonical SI unit strings (`DIMENSIONLESS -> "1"`, `ELECTRIC_POTENTIAL -> "V"`, `TEMPERATURE -> "K"`, `FIRST_ORDER_RATE -> "s^-1"`, `CONCENTRATION -> "mol/m^3"`, `SECOND_ORDER_RATE -> "m^3/(mol*s)"`, `MOLAR_ENERGY -> "J/mol"`, `CURRENT_DENSITY -> "A/m^2"`, `REACTION_RATE -> "mol/(m^3*s)"`, `MOLAR_ENTROPY -> "J/(mol*K)"`, `MOLAR_CHARGE -> "C/mol"`, `PRESSURE -> "Pa"`, `RECIPROCAL_PRESSURE -> "Pa^-1"`, `TIME_DIM -> "s"`), falling back to a deterministic `"*"`-joined power string over `("m", "kg", "s", "A", "K", "mol", "cd")` for composite dimensions such as `DIMENSIONLESS - ELECTRIC_POTENTIAL` (`f_factor`).

### 2.4 Structural Fingerprinting vs. Operating Conditions

`schema.py` separates mechanism topology from operating conditions and continuous parameter values:

- **`OPERATING_CONDITION_PARAMS`:**
  - `her_surface`: `("eta",)`
  - `oer_surface`: `("E_app", "T_temp", "Q_quotient")`
  - `catalytic_reactor`: `("T_temp", "p_A", "p_I", "conversion_X", "n_cstr_stages", "semenov_psi")`
- **`structural_sha256(graph: MechanismGraph) -> str`:** Hashes canonical JSON over:
  - `family`, `species`, `wires`, `surface_species`,
  - per-node `(node_id, label, kind, inputs, outputs, reactions, scale_layer, derived_constraints, calibrated_param_schema=((parameter, unit), ...))` (stripping numeric `lower`/`upper` bounds and provenance text), and
  - `discrete_switches`: `(has_volmer, has_heyrovsky, has_tafel, reversible)` for `her_surface`, `(n_electrons,)` for `oer_surface`, and `()` for `catalytic_reactor`.
  - As a result, pure continuous parameter or operating-condition variants (such as `VH_Asymmetric` changing `alpha_V` or `VH_LowDrive` changing `eta`) share the same `structural_sha256` as their parent while remaining uniquely distinguished by `spec_sha256` and `graph.canonical_sha256()`.
- **`collect_multiscale_assumptions(graph: MechanismGraph) -> dict`:** Aggregates ordered unique `scale_layers`, plus `node_id`-sorted `derived_constraints` and `calibrated_params` (with exact rational strings for any non-`None` `lower`/`upper`).

### 2.5 Mutation Propagation & Screening Integration (`mutate.py`, `screen.py`)

- **`mutate.py`:** `addition`, `substitution`, and `crossover` preserve node multiscale fields automatically. `_node_content` hashes `(node.kind, _signature(node.inputs), _signature(node.outputs), node.reactions)`, so descriptive metadata or multiscale declarations alone do not count as a kinetic mutation. `mutate_vh_asymmetric_by_substitution` copies the parent node's `label`, `scale_layer`, `derived_constraints`, and `calibrated_params` so `VH_Asymmetric` retains the parent's `structural_sha256`.
- **`screen.py`:** Preserves the exact 5 `check_id` values (`screen:port_type`, `screen:stoichiometry`, `screen:simplex_structure`, `screen:param_bounds`, `screen:z3_linear_feasibility`):
  - Duplicate `constraint_id` declarations on any node fail `screen:port_type`.
  - Duplicate or undeclared `calibrated_params` parameter names, reversed intervals (`lower > upper`), or calibration endpoints outside `graph.parameter_bounds` fail `screen:param_bounds`.

---

## 3. Exact Rational Interval Arithmetic & Model Discrepancy Propagation

### 3.1 Pure-`Fraction` Interval Kernel (`formalchemgen/intervals.py`)

`formalchemgen/intervals.py` depends solely on Python's standard library (`fractions.Fraction`) with zero floating-point operations and zero randomness:

- **`RatInterval(lower: Fraction, upper: Fraction)`:** Immutable closed interval enforcing `lower <= upper`, with `from_point`, `+`, `-`, unary `-`, `*`, `/` (raising `ZeroDivisionError` if the divisor contains `0`), `pow_int`, `hull`, `intersect`, `is_disjoint`, `separation`, `width`, and `contains`.
- **Strict Outward Rounding (`outward_round(iv, max_den=10**12)`):** Projects `lower` downward (`floor`) and `upper` upward (`ceil`) onto the uniform rational grid `1 / max_den`, guaranteeing `iv ⊆ outward_round(iv)` while preventing denominator explosion during chained multiplications.
- **Certified Rational Exponential (`exp_rat_bounds`, `exp_interval`):**
  - Uses range reduction $|x| = 2^k r$ with $r \in [0, 1/2]$, evaluates the Taylor partial sum $S_N(r) = \sum_{j=0}^{N} r^j / j!$ (default `terms=18`) with exact rational upper remainder bound $\frac{r^{N+1}}{(N+1)!\,(1 - r/(N+2))}$, applies $k$ outward-rounded squarings (short-circuiting to `[0, 1/max_den]` for negative `x` once the positive reciprocal already fits within one grid cell), and takes the exact reciprocal for $x < 0$.
  - Because $\exp$ is strictly increasing, `exp_interval(iv)` encloses `[exp(iv.lower), exp(iv.upper)]` from endpoint bounds.
- **Certified Rational Logarithm (`log_rat_bounds`, `log_interval`):**
  - Strictly requires positive arguments (`ValueError` when `x <= 0` or `iv.lower <= 0`).
  - Reduces $x = 2^m y$ with $y \in (3/4, 3/2]$ (`t = (y - 1) / (y + 1)`), evaluates the odd-power series $2\sum_{j=0}^{N} t^{2j+1}/(2j+1)$ with exact geometric tail bound $\frac{2 t^{2N+3}}{(2N+3)(1 - t^2)}$, adds $m \cdot \ln 2$ via the same series at $y = 2$ ($t = 1/3$), and applies `outward_round`.
- **Rational Serialization:** `parse_rat(text)` validates exact `-?[0-9]+(/[1-9][0-9]*)?` strings; `format_rat(value)` emits reduced `str(Fraction)`.

### 3.2 Discrepancy Specification & Interval Decomposition (`formalchemgen/uncertainty.py`)

`uncertainty.py` defines three immutable canonical contracts:

- **`ParameterIntervalSpec(parameter, lower, upper, unit, basis, provenance)`:** Exact rational box specification for a single mechanism parameter (`lower <= upper`, `basis ∈ {"literature", "fitted", "assumed"}`).
- **`ModelDiscrepancySpec(...)`:**
  - Required fields: `delta_bound: Fraction` ($\ge 0$), `delta_semantics: Literal["observable_residual", "vector_field_bound"]`, `delta_space: Literal["linear", "log"]`, `observable_quantity`, `observable_unit`, `domain_note`.
  - Five optional nonnegative `Fraction` fields: `initial_bound_d0`, `trajectory_bound_dX`, `input_bound_dU`, `lipschitz_Lx`, `lipschitz_Lu`. Mirroring `FormalChemLab`'s `model_discrepancy_cert@1` invariant, all five **must** be supplied iff `delta_semantics == "vector_field_bound"` and **must** all be `None` iff `delta_semantics == "observable_residual"`.
- **`IntervalPrediction(...)`:** Explicitly separates parameter-box uncertainty from model discrepancy:
  - `model_lower`, `model_upper` ($\delta = 0$ parameter-box envelope),
  - `total_lower`, `total_upper` (envelope after applying $\delta$),
  - `parameter_box_width = model_upper - model_lower`,
  - `discrepancy_width_increment = (total_upper - total_lower) - parameter_box_width`,
  - `operating_condition` (frozen `(name, RatInterval)` tuple over `OPERATING_CONDITION_PARAMS[family]`), `observable_quantity`, `observable_unit`, `delta_bound`, `delta_semantics`, `delta_space`.

**Discrepancy Composition (`apply_discrepancy`):**
- `linear`: $[L_{\text{model}} - \delta,\; H_{\text{model}} + \delta]$.
- `log`: Requires $L_{\text{model}} > 0$ (raising `ValueError` otherwise), then computes `outward_round(model_iv * RatInterval(exp_rat_bounds(-delta).lower, exp_rat_bounds(delta).upper))`.

### 3.3 Multi-Domain Interval Evaluators (`predict_interval`)

`predict_interval(graph, *, param_intervals=(), operating_conditions=None, discrepancy=None, observable=None)` validates parameter names, operating-condition names (rejecting duplicates between `param_intervals` and `operating_conditions`), physical domain admissibility against `graph.parameter_bounds`, and integer endpoints for `n_cstr_stages`. All exponential divisions use `_positive_exp` (preserving strict positivity even when a fixed grid could touch zero), and every model enclosure is outward-rounded onto a deterministic binary grid with at least 40 significant bits (`_dyadic_enclosure`) independent of floating-point simulation.

| Family | Supported Observables (Default First) | Canonical Units | Exact Propagation Method |
| --- | --- | --- | --- |
| `her_surface` | `net_current`, `theta_H` | `s^-1`, `1` | Monotone residual bracketing via 60-step exact `Fraction` bisection on $f_{\text{lo}}(h), f_{\text{hi}}(h)$ over $[0, 1]$; encloses $h^* \in [h_{\text{lo}}, h_{\text{hi}}]$, then evaluates $j = (k_V(1-h) - k_{-V}h) + (k_H h - k_{-H}(1-h))$. |
| `oer_surface` | `oer_current`, `overpotential` | `s^-1`, `V` | Analytical Wegscheider elimination on free axes (`A_rev_3`, `Ea_rev_3`) + manifold-closure check; exact Nernst `log_interval` and Arrhenius/BV `_positive_exp`; King–Altman denominator $D > 0$; sign-aware tight overpotential flux enclosure. |
| `catalytic_reactor` | `k_eff`, `tau_pfr`, `tau_ncstr`, `thermal_margin`, `theta_A` | `s^-1`, `s`, `s`, `1`, `1` | Exact rational Langmuir denominator $1 + K_A p_A + K_I p_I$; `exp_interval` for $k_{\text{surf}}$; `log_interval` for $\tau_{\text{PFR}}$ and $\tau_{N\text{-CSTR}}$; `exp_interval(RatInterval(-1, -1))` rational enclosure of $e^{-1}$ for `thermal_margin`. |

#### OER Wegscheider Manifold Closure

In `_oer`, the reverse step-4 parameters are analytically eliminated on the Wegscheider equilibrium manifold:

$$
A_{\text{rev},3} = \frac{\prod_{i=0}^{3} A_{\text{fwd},i}}{\prod_{i=0}^{2} A_{\text{rev},i}},
\qquad
E_{a,\text{rev},3} = \sum_{i=0}^{3} E_{a,\text{fwd},i} - \sum_{i=0}^{2} E_{a,\text{rev},i}.
$$

If either derived lower bound is $\le 0$, or if the caller explicitly supplies an `A_rev_3` or `Ea_rev_3` interval that does **not** completely contain the derived interval (`given.lower > derived.lower` or `given.upper < derived.upper`), `predict_interval` raises `ValueError("OER parameter box violates Wegscheider manifold closure")`. Once closure holds, the flux numerator uses sign-aware enclosures:
- When $\eta_{\min} \ge 0$: $\prod u \cdot (1 - \exp(-4 F\eta / RT))$;
- When $\eta_{\max} \le 0$: $-\prod v \cdot (1 - \exp(4 F\eta / RT))$;
- When $\eta$ straddles $0$: general rational interval $\prod u - \prod v$.

#### Catalytic Reactor `thermal_margin`

`thermal_margin` is computed purely in `Fraction` as `exp_interval(RatInterval(-1, -1)) - box["semenov_psi"]`, enclosing the irrational critical point $e^{-1}$ with certified outward rational bounds instead of floating-point `math.exp(-1.0)`.

### 3.4 Nominal Simulation Cross-Check

`check_interval_encloses_nominal(graph, prediction, sim_result=None) -> bool` converts the nominal floating-point simulation observable to an exact `Fraction` and checks `prediction.model_lower <= Fraction(value) <= prediction.model_upper`. It is strictly a diagnostic sanity check and **never** alters or overrides any rational interval bound.

---

## 4. `FormalChemLab` `@1` Bidirectional Bridge, Competing-Mechanism OED & Falsification Overlay

### 4.1 Core `@1` Contract Alignment (`formalchemgen/lab_bridge.py`)

`formalchemgen/lab_bridge.py` implements pure-Python validation and export/ingestion aligned with the six `FormalChemLab` `@1` schemas:

| Schema Discriminator | Direction | Key Structural Invariants Enforced by `validate_lab_contract` / `validate_lab_bundle` |
| --- | --- | --- |
| `mechanism_ref@1` | Export / Validate | Exact 13 fields; `source_type="formalchemgen"` requires `graph_sha256`, `spec_sha256`, `module_prefix == "M" + graph_sha256[:12]`, `equation_sha256=None`, and a list of theorem-name strings in `required_theorems` (`export_mechanism_ref` populates all 7 theorems and sets `mechanism_ref_id = f"fcg:{graph_sha256}"`). |
| `parameter_interval@1` | Export / Validate | Exact 9 fields; `RAT` bounds with `lower <= upper`; unique parameter names per mechanism; matching `mechanism_ref_id` and `graph_sha256`. |
| `observable_observation@1` | Ingest / Validate | Exact 14 fields; `RAT` interval `value_lower <= value_upper`; `bound_interpretation ∈ {"hard_bound", "expanded_uncertainty", "standard_uncertainty"}`; `coverage_factor` must be `None` iff `bound_interpretation == "hard_bound"` and positive rational (`PRAT`) otherwise; `data_sha256` (`HEX64`). |
| `model_discrepancy_cert@1` | Export / Validate | Exact 20 fields; `input_digests` over exact 3 SHA-256 keys (`mechanism_ref_sha256`, `parameter_intervals_sha256`, `observations_sha256`); exact 5 vector-field terms present iff `delta_semantics == "vector_field_bound"`; `observation_ids` empty iff `empirical_verdict == "not_evaluated"`; recomputed verdict matches `evaluate_empirical_verdict`. |
| `discrimination_task@1` | Export / Validate | Exact 4 fields; $\ge 2$ distinct `candidate_ref_ids`; valid `condition_domain`; `criterion ∈ {"set_disjointness", "max_interval_separation", "cost_weighted_separation"}`. |
| `discrimination_result@1` | Ingest / Validate | Exact 6 fields; `falsified_ref_ids ⊆ candidate_ref_ids`; `witness_conditions` enclosed inside `condition_domain` with matching units. |

**Verbatim Digest Preservation:** `lab_canonical_sha256(obj)` hashes `json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")`. External records passed into `validate_lab_contract`, `validate_lab_bundle`, `export_model_discrepancy_cert`, or `apply_falsification_feedback` are hashed **as received**—non-reduced rational strings (e.g., `"2/4"`) are never rewritten before computing `input_digests`. Only `FormalChemGen`-generated records emit reduced `format_rat` strings.

### 4.2 Trust-Level Honesty (`export_model_discrepancy_cert`)

`export_model_discrepancy_cert` enforces strict separation between Python interval arithmetic and Lean kernel proofs:

- When `checker_backend == "python_interval"`, `proof_status` defaults to `"not_run"`.
- Passing `proof_status="verified"` is rejected with `ValueError` unless `checker_backend != "python_interval"` (i.e., `"lean4_rat"` or `"lean4_floatlib"`) **and** `lean_certificate_path` points to an existing `.lean` file on disk.
- Every exported certificate is immediately cross-checked through `validate_lab_bundle(mechanism_ref, parameter_intervals, observations, record)` before returning.

### 4.3 Competing-Mechanism OED Ensemble (`export_competing_ensemble`)

Given $\ge 2$ same-family `MechanismGraph` candidates and a nonempty `condition_grid` inside `condition_domain`, `export_competing_ensemble` returns `{"discrimination_task": task, "ensemble": ensemble}`:

- **`discrimination_task` (`discrimination_task@1`):** Conforms strictly to the `FormalChemLab` core `@1` schema.
- **`ensemble` (`formalchemgen.competing_mechanism_ensemble@1`):** Explicitly marked `"producer": "FormalChemGen"` with a schema note declaring that it is a **`FormalChemGen`-produced sidecar** for experimental-design consumers and **not** a `FormalChemLab` core `@1` schema. It records:
  - per-candidate `mechanism_ref`, `structural_sha256`, `multiscale_assumptions`, `parameter_intervals`, `discrepancy_spec`, and per-grid-point canonical `IntervalPrediction` payloads;
  - exact rational `pairwise_separation` matrices (`left.separation(right)`), `min_nonzero_separation`, and `total_separation` at each grid point;
  - deterministic recommendation by `recommendation_metric = ["min_nonzero_separation", "total_separation"]` (first index wins ties), yielding `recommended_grid_index` and `recommended_witness_condition`;
  - **`degenerate_separation: bool`**, set to `True` whenever the best grid point achieves `(0, 0)` separation (all candidate total envelopes overlap at every grid point).
- When `output_dir` is supplied, atomically writes `<graph_sha256>.graph.json` (self-checked against `graph.canonical_sha256()`), `discrimination_task.json`, and `competing_ensemble.json`.

### 4.4 Read-Only Contrapositive Falsification Feedback (`apply_falsification_feedback`)

`apply_falsification_feedback(report, *, discrimination_result, observations=(), discrepancy_certs=(), mechanism_refs=(), parameter_intervals_by_ref=None)` ingests empirical discrimination outputs into an immutable **`EmpiricalDiscoveryOverlay`** while strictly upholding **Formal Proof $\neq$ Empirical Truth**:

1. **Full Re-Verification:** Validates `discrimination_result@1`, every `observable_observation@1`, every optional `mechanism_ref@1` and `parameter_interval@1`, and every `model_discrepancy_cert@1` (including `input_digests` against the exact subset of observations referenced by `cert["observation_ids"]` and recomputation of `evaluate_empirical_verdict`).
2. **Strict Five-State Precedence (`EmpiricalCandidateStatus.status`):**
   - **`falsified_hard_bound`:** Assigned whenever any independently re-verified `model_discrepancy_cert@1` has `empirical_verdict == "falsified_hard_bound"` (disjoint from a `hard_bound` observation)—**regardless of whether `discrimination_result["falsified_ref_ids"]` listed or omitted that candidate**.
   - **`inconsistent_at_coverage`:** Assigned when no hard-bound falsification holds, but at least one re-verified certificate is disjoint from a statistical coverage observation (`expanded_uncertainty` or `standard_uncertainty`). Coverage inconsistency is **never** promoted to `falsified_hard_bound`.
   - **`claimed_falsified_unverified`:** Assigned when a candidate appears in `discrimination_result["falsified_ref_ids"]` without any independently re-verified `falsified_hard_bound` or `inconsistent_at_coverage` certificate backing the claim.
   - **`consistent`:** Assigned when re-verified certificate evidence exists and every observation intersects the candidate's total envelope.
   - **`not_evaluated`:** Assigned when no certificate evidence and no falsification claim apply.
3. **Immutable Proof Isolation:** Returns a fresh `EmpiricalDiscoveryOverlay` with `certificates_untouched=True`, preserving each candidate's original `cert_status` verbatim. Neither `DiscoveryReport` nor any Lean certificate file or `VerificationResult` is ever mutated.

### 4.5 Discovery Certificate Persistence (`formalchemgen/discover.py`)

`run_discovery(...)` adds an optional keyword argument `cert_dir: Path | str | None = None`:
- When `cert_dir is None` (default), certificates are built and audited in a temporary directory, preserving `v0.2` behavior verbatim.
- When `cert_dir` is provided, each verified candidate's certificate artifacts are retained under `<cert_dir>/<candidate_artifact_dirname(graph)>/`, and portable relative symlinks (`Statement.lean`, `Proof.lean`, `manifest.json`) are atomically published to the prefixed files only after `verify_certificate(..., verify_canonical_regeneration=True)` succeeds.

---

## 5. Public Python API Reference (`v0.3.0`)

Package version is **`0.3.0`** (`pyproject.toml`, `CITATION.cff`). All immutable records inherit `_Canonical` (`to_canonical_json()`, `canonical_sha256()`).

| Module | New / Updated Public Symbols in `v0.3.0` | Role |
| --- | --- | --- |
| `formalchemgen.schema` | `ScaleLayer`, `AssumedConstraint`, `CalibratedParameterSpec`, `assumed_parameters`, `SURFACE_PROJECTION`, `MEAN_FIELD_COVERAGE`, `BV_RATIO`, `dimension_to_si_unit`, `OPERATING_CONDITION_PARAMS`, `structural_sha256`, `collect_multiscale_assumptions`, `EmpiricalCandidateStatus`, `EmpiricalDiscoveryOverlay`; updated `MechanismNode` & `required_theorems_for_mechanism` (7 per family) | Multiscale metadata, canonical SI units, topology fingerprinting, 21-theorem registry, read-only empirical overlay contracts |
| `formalchemgen.intervals` | `RatInterval`, `outward_round`, `exp_rat_bounds`, `exp_interval`, `log_rat_bounds`, `log_interval`, `parse_rat`, `format_rat` | Pure-`Fraction` closed interval arithmetic and outward-rounded rational `exp`/`log` |
| `formalchemgen.uncertainty` | `ParameterIntervalSpec`, `ModelDiscrepancySpec`, `IntervalPrediction`, `apply_discrepancy`, `predict_interval`, `check_interval_encloses_nominal` | Multi-domain exact rational interval propagation, $\delta$ composition, OER Wegscheider manifold enforcement, nominal cross-check |
| `formalchemgen.lab_bridge` | `RAT`, `NNRAT`, `PRAT`, `HEX64`, `MODULE_PREFIX`, `lab_canonical_sha256`, `validate_lab_contract`, `validate_lab_bundle`, `evaluate_empirical_verdict`, `export_mechanism_ref`, `export_parameter_intervals`, `export_model_discrepancy_cert`, `export_competing_ensemble`, `apply_falsification_feedback` | Bidirectional `FormalChemLab` `@1` validation/export, `formalchemgen.competing_mechanism_ensemble@1` OED sidecar, read-only falsification feedback |
| `formalchemgen.certificate` | `surface_cycle_vectors`; updated `render_statement_lean`, `render_proof_lean` (HER theorems 6–7) | Dynamic Z3 surface T-invariant enumeration, HER `PetriNet`/`PlaceInvariants`/`TInvariants` certificate generation, zero-cycle rejection |
| `formalchemgen.cert_multidomain` | Updated `render_statement`, `render_proof` (OER theorems 6–7, Reactor theorems 6–7) | OER `PetriNet`/`OpenNetworks`/`TInvariants` & Reactor `PetriNet`/`TInvariants`/`WiringDiagrams` certificate generation |
| `formalchemgen.discover` | `run_discovery(..., cert_dir=None)` | Optional certificate persistence with post-verification relative symlinks |
| `formalchemgen.her_models`, `oer_models`, `reactor_models` | Updated built-in factories | Node `scale_layer`, named `derived_constraints` (`H0`–`H4`), and honest `basis="assumed"` `calibrated_params` |
| `formalchemgen.mutate`, `screen` | Multiscale propagation & screening checks | Preserves multiscale metadata through edits; validates unique `constraint_id` (`screen:port_type`) and calibrated parameter bounds (`screen:param_bounds`) without changing the 5 `check_id` contract |

---

## 6. CLI Entry Points & Benchmark Suite (`v0.3.0`)

### 6.1 `v0.3` End-to-End Composition & `FormalChemLab` Bridge Demo

- **Script:** `examples/v03_lab_bridge/run_v03_demo.py`
- **CLI Flags:**
  - `--formalchem-root <PATH>` — path to prebuilt `FormalChem` checkout (default: `resolve_formalchem_root()`)
  - `--output-dir <DIR>` — persist generated certificates, `@1` contracts, competing ensemble sidecars, and overlay summaries
  - `--skip-certificates` — run screening, multiscale inspection, rational interval propagation, OED ensemble export, and falsification overlay without invoking Lean
  - `--json` — emit structured JSON summary to stdout

### 6.2 `v0.3` 14-Case Composition & Lab-Bridge Benchmark

- **Script:** `benchmarks/v03_composition_lab_benchmark.py`
- **CLI Flags:**
  - `--formalchem-root <PATH>` — override prebuilt `FormalChem` baseline location
  - `--json` — emit structured JSON benchmark report to stdout
- **Scope (14 Deterministic Cases):** Covers the primary `v0.3` screening, 7-theorem certificate, rational interval / `observable_residual` $\delta$, `@1` bridge/OED, and read-only falsification overlay paths (while `vector_field_bound` and the `lean4_rat` `proof_status="verified"` acceptance path are enforced in `uncertainty.py` and `lab_bridge.py` rather than exercised as separate benchmark cases):
  - 7-theorem `ChemPaperLib.Composition` certification and boundary rejection (including HER/OER/Reactor composition theorems and zero-cycle rejection),
  - multiscale metadata validation and `structural_sha256` invariance across parameter/operating-condition variants,
  - pure-`Fraction` interval outward rounding, $\delta$ linear/log sensitivity, OER Wegscheider manifold-closure rejection, and Reactor `thermal_margin` rational $e^{-1}$ bounding,
  - `FormalChemLab` `@1` contract and bundle validation, `python_interval` `proof_status` honesty enforcement, `formalchemgen.competing_mechanism_ensemble@1` witness selection and `degenerate_separation`, and read-only `EmpiricalDiscoveryOverlay` handling of `falsified_hard_bound`, `inconsistent_at_coverage`, and `claimed_falsified_unverified` without altering Lean certificates.

### 6.3 Preserved `v0.1` and `v0.2` Entry Points

All prior entry points and deterministic benchmarks remain supported without breaking CLI signatures:
- `benchmarks/connection_screen.py` (`--json`) — 6-case typed-port & Z3 linear-domain screening benchmark
- `examples/her_composition/run_her_mvp.py` (`--output-dir`, `--formalchem-root`, `--json`) — 4-case end-to-end HER compositional verification demo
- `benchmarks/mutation_benchmark.py` (`--formalchem-root`, `--json`) — 16-case HER fault-injection & equivalent proof-rewrite benchmark
- `examples/multidomain_discovery/run_v02_discovery.py` (`--output-dir`, `--formalchem-root`, `--skip-certificates`, `--json`) — `v0.2` multi-domain discovery, Pareto ranking, and OER proof-repair demo
- `benchmarks/v02_multidomain_benchmark.py` (`--formalchem-root`, `--json`) — 12-case OER, catalytic reactor, and sandboxed proof-repair benchmark
