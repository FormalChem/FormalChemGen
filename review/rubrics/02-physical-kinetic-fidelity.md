# Rubric 02 — Physical, Stoichiometric & Kinetic Fidelity

**Applies to:** `formalchemgen/schema.py`, `formalchemgen/screen.py`, `formalchemgen/mutate.py`, `formalchemgen/her_models.py`, `formalchemgen/oer_models.py`, `formalchemgen/reactor_models.py`, `formalchemgen/nh3_thermal_models.py`, `formalchemgen/nh3_electro_models.py`, `formalchemgen/simulate.py`, `formalchemgen/sim_multidomain.py`, and corresponding Lean certificate statements.

---

## P0 Hard Blockers (Immediate Short-Circuit Reject)

### `02-P0-1`: Exact Integer Conservation ($E \cdot S = 0$) & Disjoint Site-Pool Accounting
- Every elementary `ReactionStep` must conserve:
  1. Every chemical element symbol (validated against IUPAC symbols in `Species`);
  2. Active surface site counts;
  3. Net electrical charge (for electrochemical and charged-species families).
- For multi-pool mechanisms (`metal_lattice_mvk`, `metal_cage_electride`, `alloy_sei`), `site_pools(graph)` must partition `surface_species` into nonempty, pairwise-disjoint pools, and **each pool** must be conserved independently across every step (swapping a metal vacancy for a lattice vacancy while keeping total sites constant must be rejected by `CHECK_SCREEN_SIMPLEX_STRUCTURE`).
- **Fail (P0)** if any reaction violates element, site-pool, or charge balance, or if mutation operators (`addition`, `substitution`, `crossover`) allow unassigned surface species.

### `02-P0-2`: 7D SI Dimensional Consistency (`Dimension7D`)
- Every wire in `MechanismGraph.wires` must match exact `(L, M, T, I, Theta, N, J)` rational exponents, `quantity_kind`, and `carrier` between source output and target input ports, with at most one driver per input port and every required input driven.
- Family physical bridge identities (such as `MOLAR_ENTROPY + TEMPERATURE = MOLAR_ENERGY`, `MOLAR_CHARGE + ELECTRIC_POTENTIAL = MOLAR_ENERGY`, `RECIPROCAL_PRESSURE + PRESSURE = DIMENSIONLESS`, `FIRST_ORDER_RATE + TIME_DIM = DIMENSIONLESS`) must hold identically in both screening and Lean certificates.
- **Fail (P0)** if unit mismatches, silent unit conversions, or dimensionless-for-convenience hacks bypass `Dimension7D`.

### `02-P0-3`: Thermodynamic Cycle Consistency & Synthesis Regime Bounds
- **Reversible Cycles (Wegscheider Balance):** In `oer_surface`, `OERKineticSpec.is_wegscheider_balanced()` must enforce exact rational $\prod A_{\text{fwd}} = \prod A_{\text{rev}}$ and $\sum E_{a,\text{fwd}} = \sum E_{a,\text{rev}}$ across all variants and updates (`spec_with_updates`); equilibrium ($\prod u_i = \prod v_i$) must yield identically zero net cycle flux.
- **NH3 Thermal Synthesis Regime:** Steady-state thermal synthesis models must compute the equilibrium approach $Q / K_p$ (using NIST Shomate `equilibrium_kp` and fugacities when `use_pr=True`) and refuse synthesis claims (`thermodynamic_regime = "decomposition_or_equilibrium"`, empty `observables`) whenever $Q / K_p \ge 1$ (including exact boundary contact).
- **Fail (P0)** if a cycle violates detailed balance/Wegscheider consistency or emits positive synthesis observables in an equilibrium or decomposition regime.

### `02-P0-4`: Explicit Surface-Projection Reservoir Premise (`H0_surface_projection_reservoir`)
- Surface-projected `PetriNet` conservation and cycle-realizability theorems treat external non-surface species (gas, aqueous, electron) as constant-chemical-potential reservoirs.
- Every mechanism using surface-projected Petri-net theorems must explicitly attach `H0_surface_projection_reservoir` (`SURFACE_PROJECTION`) in `derived_constraints` and prove full-species stoichiometry conservation separately via `ElementBalanced`.
- For NH3 families, full-species stoichiometry balance of the main ammonia cycle (`N2 + 3 H2 -> 2 NH3` for thermal; `N2 + 6 H+ + 6 e- -> 2 NH3` with exact 6-electron accounting for electro) must be proved on `fullNet` in addition to surface `internalNet` invariants (so HER-only cycles cannot masquerade as ammonia synthesis).
- **Fail (P0)** if a surface projection hides external-species imbalance or omits `H0_surface_projection_reservoir`.

### `02-P0-5`: Honest Proxy & Scope Boundaries Across All Families
Verify that reduced-order proxies and structural theorems never overclaim beyond what is proved:
- **OER Theorem 7 (`oer_open_network_composition_and_cycle`):** Stated strictly as a parallel conjunction of `OpenNetworks.compose` stoichiometry recovery and `CyclicallyRealizable oerSurfaceNet ![1, 1, 1, 1]`; must never claim an unproved formal isomorphism between `OpenNetworks.Network` and `PetriNet.Net`.
- **CatalyticReactor Theorem 7 (`reactor_wiring_reachability`) & Semenov Proxy (`H4_lumped_semenov_proxy`):** Explicitly scoped to fixed `sizingInterface` (`k_eff -> {tau_pfr, tau_ncstr}`) port reachability and lumped thermal runaway balance, not spatially distributed heat/mass transport.
- **NH3 Reduced Models (`H1_*`–`H7_*`):**
  - Weak-nitrogen order ceilings (`weakNBeta`) apply strictly under the `weak_nitrogen=True` dilute-N projection and must never be claimed as universal over the full 2D `(theta_H, theta_N)` system.
  - Pre-reduced transient MvK (`vacancy_pinned=True`) must explicitly declare pinned vacancies (`H5_prereduced_pinned_vacancy`) and attachment to its parent MvK graph.
  - Li-SEI electrochemical models must explicitly declare loss-ratio (`eta_loss`), proton-throttling (`H6_sei_proton_throttle`), and underpotential alloy (`H7_underpotential_alloy_activity`) assumptions; empirical rejections under point or conditional assumptions must never be labeled `mechanism_family_unconditional`.
- **Fail (P0)** if proxy boundaries are erased, overstated in docstrings/comments/scorecards, or omitted from `derived_constraints`.

---

## P1 Material Risks (Fix Before Merge)

### `02-P1-1`: Honest Calibration Basis & Multiscale Metadata
- Built-in illustrative parameters must be labeled `basis="assumed"`, reserving `basis="literature"` or `basis="fitted"` strictly for documented, sourced values.
- Every `MechanismNode` must declare a valid `scale_layer` (`electronic_dft`, `elementary_surface`, `microkinetic_network`, `reactor_continuum`) and unique `constraint_id` values.

### `02-P1-2`: Independent Numerical Cross-Check
- Steady-state and ODE simulation adapters (`simulate.py`, `sim_multidomain.py`) must verify simplex invariance, analytic anchor agreement, and multi-initialization convergence independently of the rational interval code path.

---

## P2 Quality Checks
- Reaction step names, species ordering, and parameter names stay consistent between `MechanismGraph`, `KineticSpec`, and `OPERATING_CONDITION_PARAMS`.
