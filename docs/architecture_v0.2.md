# FormalChemGen `v0.2` Architecture, Multi-Domain Specification & API Contract

This document specifies the public architecture, theorem attribution boundary, mathematical models for all three chemical mechanism families, sandboxed proof-repair security model, automated Pareto discovery pipeline, Python API contracts, and benchmark matrix for **FormalChemGen `v0.2.0`**.

For the original `v0.1` HER microkinetics specification and 16-case HER fault-injection matrix (both preserved intact in `v0.2.0`), see [architecture_v0.1.md](architecture_v0.1.md).

---

## 1. Repository Layering, `ChemPaperLib` Provenance & Theorem Attribution

FormalChemGen and [**FormalChem/FormalChem**](https://github.com/FormalChem/FormalChem) (`ChemPaperLib`, pinned to Lean `v4.36.0`) maintain a strict zero-overlap layering boundary:

- **`FormalChem` (Pure Lean 4 Foundation):** Owns reusable chemical definitions, physical laws, and foundation theorems. It carries zero Python, Z3, SciPy, or diagram dependencies and is never modified or built by `FormalChemGen` at runtime.
- **`FormalChemGen` (Python Discovery & Verification Engine):** Consumes prebuilt `ChemPaperLib` `.olean` artifacts strictly read-only via `resolve_formalchem_root()` (explicit `formalchem_root` argument → `FORMALCHEM_ROOT` environment variable → sibling `../FormalChem` fallback) to compose, mutate, screen, certify, repair proofs for, visualize, simulate, and rank candidate chemical mechanisms.

### 1.1 Read-Only `ChemPaperLib` Modules Consumed in `v0.2`

Across the three mechanism families (`her_surface`, `oer_surface`, `catalytic_reactor`), generated certificates import eight prebuilt `ChemPaperLib` modules (plus standard Mathlib modules `Mathlib.Analysis.Real.Sqrt`, `Mathlib.Algebra.BigOperators.Group.Finset.Basic`, `Mathlib.Data.Fin.VecNotation`, and tactic modules `FinCases`, `FieldSimp`, `Linarith`, `LinearCombination`, `Positivity`):

| `ChemPaperLib` Module | Symbols Consumed | Mechanism Families |
| --- | --- | --- |
| `ChemPaperLib.Foundations.Units` | `BaseDimension`, `Dimension`, `base` | `her_surface`, `oer_surface`, `catalytic_reactor` |
| `ChemPaperLib.Foundations.Stoichiometry` | `ElementMatrix`, `StoichMatrix`, `ElementBalanced` | `her_surface`, `oer_surface`, `catalytic_reactor` |
| `ChemPaperLib.SurfaceAndCatalysis.Simplex` | `ClosedSimplex`, `OpenSimplex`, `withVacancy`, `withVacancy_closed_iff`, `vacancy` | `her_surface`, `oer_surface` |
| `ChemPaperLib.Electrochemistry.ButlerVolmer` | `bvForward`, `bvReverse`, `bvForward_pos`, `bvReverse_pos`, `bv_ratio` | `her_surface`, `oer_surface` |
| `ChemPaperLib.Electrochemistry.NernstEquation` | `nernst`, `nernstSlope`, `NernstEquation.nernst_slope_pos` | `oer_surface` |
| `ChemPaperLib.Kinetics.ArrheniusLaw` | `arrhenius`, `arrhenius_pos`, `arrhenius_lt_preExp` | `oer_surface`, `catalytic_reactor` |
| `ChemPaperLib.SurfaceAndCatalysis.LangmuirIsotherm` | `competitiveCoverage`, `competitiveCoverage_sum_lt_one` | `catalytic_reactor` |
| `ChemPaperLib.ChemicalEngineering.Reactors` | `tauPFRFirstOrder`, `tauNCSTRFirstOrder`, `tauPFRFirstOrder_lt_tauNCSTRFirstOrder`, `semenovCrit`, `semenovResidual`, `semenov_mul_exp_le`, `semenov_no_steady_of_gt`, `semenov_unique_steady_of_eq`, `semenov_two_steady_of_lt` | `catalytic_reactor` |

### 1.2 Strict Attribution: Reused `ChemPaperLib` Theorems vs. `FormalChemGen`-Constructed Proofs

To keep formal claims transparent and auditable, every certificate separates pre-proved foundation theorems imported from `ChemPaperLib` from new proofs constructed by `FormalChemGen` for each candidate `MechanismGraph`:

| Certificate Obligation Layer | Reused from `ChemPaperLib` (`FormalChem`) | Newly Constructed by `FormalChemGen` (in Generated `<Prefix>{Statement,Proof}.lean`) |
| --- | --- | --- |
| **Stoichiometric Conservation** | Type definitions `ElementMatrix`, `StoichMatrix`, and predicate `ElementBalanced` | Concrete graph-derived integer matrices `elemMatrix` ($3\times 5$ HER, $4\times 8$ OER, $4\times 6$ Reactor) and `stoichMatrix`, plus finite kernel proofs (`fin_cases e <;> fin_cases r <;> decide`) |
| **7D SI Dimensional Consistency** | `BaseDimension`, `Dimension`, `base` | All wire-endpoint 7D dimension equalities derived from `graph.wires`, plus **cross-dimensional physical bridge identities** proved coordinate-wise over all 7 SI exponents: $[F\cdot E] = [\mathrm{J/mol}]$ and $[R\cdot T] = [\mathrm{J/mol}]$ (OER); $[K_i\cdot p_i] = 1$, $[k_{\mathrm{eff}}\cdot \tau] = 1$, and $[R\cdot T] = [\mathrm{J/mol}]$ (Reactor) |
| **HER Kinetics & Steady State** | `bvForward_pos`, `bvReverse_pos`, `bv_ratio`, `ClosedSimplex`, `withVacancy_closed_iff` | `vhtRHS`, `vhtSteady`, inward-boundary proof (`simplex_inward_boundary`), and quadratic root existence/uniqueness proof (`root_formula`, `steady_state_in_simplex_and_root`) |
| **OER Cross-Domain Rate Bridge & 4D King–Altman** | `NernstEquation.nernst_slope_pos`, `arrhenius_pos`, `bvForward_pos`, `bvReverse_pos`, `bv_ratio`, `OpenSimplex`, `ClosedSimplex` | Cross-domain composition `oer_nernst_arrhenius_bv_pos`; **4D King–Altman spanning-tree formulation and full uniqueness proof on `ClosedSimplex (Fin 4)`** (`oerTreeWeight`, `oerDenom`, `oerSteady`, `oerEdgeFlux`, `oerVF`, `oerNetFlux`, `tree_pos`, `denom_pos`, `edge_numerator`, cofactor identity `stationary_tree_identity`, `oer_king_altman_simplex_and_steady`, and `oer_equilibrium_zero_flux`) |
| **Catalytic Reactor Cross-Domain Bridge & Regimes** | `arrhenius_pos`, `arrhenius_lt_preExp`, `competitiveCoverage_sum_lt_one` ($p_i > 0$), `tauPFRFirstOrder_lt_tauNCSTRFirstOrder`, `semenov_{mul_exp_le, no_steady_of_gt, unique_steady_of_eq, two_steady_of_lt}` | Boundary extension of competitive Langmuir coverage sum $< 1$ to nonnegative pressures $0 \le p_i$ (`reactor_arrhenius_langmuir_bounds`); cross-domain effective rate constant `reactorKEff` positivity proof bridging Arrhenius + Langmuir into PFR/$N$-CSTR ordering (`reactor_pfr_beats_ncstr`); unified Semenov regime obligation (`reactor_semenov_runaway_boundary`) |

### 1.3 Packaging & Compatibility Changes (`v0.1.0` $\to$ `v0.2.0`)

- **Full `v0.1` Backward Compatibility:** All `v0.1` HER data models, functions, status constants, check IDs, `examples/her_composition/run_her_mvp.py`, `benchmarks/connection_screen.py`, and `benchmarks/mutation_benchmark.py` remain unchanged in behavior.
- **Removal of Unused `graphviz` Extra:** `pyproject.toml` in `v0.2.0` removes the unused `[project.optional-dependencies] graphviz` extra that appeared in `v0.1`. `formalchemgen/diagram.py` has always rendered canonical JSON, Graphviz DOT text, and native SVG using only the Python standard library and `formalchemgen.schema` with zero external dependencies.
- **Isolated `lean` Compilation Timeout:** `_lean_run` in `formalchemgen/certificate.py` uses a `180 s` subprocess timeout (increased from `60 s` in `v0.1`) to accommodate multi-domain Mathlib/ChemPaperLib imports during isolated fresh compilation.
- **Planned `ChemPaperLib.Composition.{Static, Dynamics}` Interoperability:** As documented in [architecture_v0.1.md](architecture_v0.1.md), once categorical `StaticFamily` and `DynMorC` modules freeze in `FormalChem`, FormalChemGen's typed ports (`Port`), wire equalities (`Wire`), and graph operators (`addition`, `substitution`, `crossover`) are structured to bind directly to them without breaking `v0.2` Python contracts.

---

## 2. Multi-Domain Mathematical Specifications

### 2.1 Electrocatalytic HER Surface Microkinetics (`her_surface`)

Preserved verbatim from `v0.1` (`formalchemgen/her_models.py`, `formalchemgen/certificate.py`, `formalchemgen/simulate.py`):

- **Species (5):** `vac`, `H_ads`, `H_plus`, `e_minus`, `H2` (`surface_species = ("vac", "H_ads")`); conservation matrix $E \in \mathbb{Z}^{3 \times 5}$ with rows `(H, sites, charge)`.
- **Elementary Steps (3):** reversible `volmer`, `heyrovsky` (`butler_volmer`), and `tafel` (`mass_action_surface`).
- **Required Lean Theorems (5):** `element_charge_balanced`, `port_dimensions_consistent`, `bv_rates_positive_and_ratio`, `simplex_inward_boundary`, `steady_state_in_simplex_and_root`.
- **Numerical Validation:** Independent 2D stiff `Radau` ODE over $(\theta_{\text{vac}}, \theta_H)$ with analytical Jacobian, 4 analytical/directional anchors, two-tier tolerance retry `(1e-9, 1e-12) → (1e-12, 1e-14)`, and cathodic polarization sweep.

See [architecture_v0.1.md §2](architecture_v0.1.md) for the complete HER equations and relaxed rate hypothesis set.

---

### 2.2 Four-Step Electrocatalytic OER Surface Microkinetics (`oer_surface`)

#### Species Inventory & Conservation Matrix $E$

`formalchemgen/oer_models.py` defines eight species (`OER_SPECIES`) modeling the four-step adsorbate-evolution Oxygen Evolution Reaction (OER) cycle:

| Species (`name`) | Phase | Composition | `sites` | `charge` |
| --- | --- | --- | ---: | ---: |
| `vac` | `surface` | `()` | `1` | `0` |
| `OH_ads` | `surface` | `(("H", 1), ("O", 1))` | `1` | `0` |
| `O_ads` | `surface` | `(("O", 1),)` | `1` | `0` |
| `OOH_ads` | `surface` | `(("H", 1), ("O", 2))` | `1` | `0` |
| `H2O` | `aqueous` | `(("H", 2), ("O", 1))` | `0` | `0` |
| `H_plus` | `aqueous` | `(("H", 1),)` | `0` | `+1` |
| `e_minus` | `electron` | `()` | `0` | `-1` |
| `O2` | `gas` | `(("O", 2),)` | `0` | `0` |

`surface_species = ("vac", "OH_ads", "O_ads", "OOH_ads")`. Both `screen.py` and `certificate.py` assemble $E \in \mathbb{Z}^{4 \times 8}$ with rows ordered `(H, O, sites, charge)`.

#### Graph Topology & Four Reversible PCET Steps

`build_oer_parent` constructs a 3-node directed graph:

1. `nernst_thermo` (`kind="drive"`): maps `(E0, Q_quotient, n_electrons, R_gas, T_temp, F_faraday)` $\to$ `E_eq` (`ELECTRIC_POTENTIAL`).
2. `arrhenius_bv_drive` (`kind="drive"`): maps `(E_eq, E_app, R_gas, T_temp, F_faraday, A_fwd_0..3, Ea_fwd_0..3, A_rev_0..3, Ea_rev_0..3, alpha_0..3)` $\to$ eight positive first-order rate outputs `u_0..3`, `v_0..3` (`FIRST_ORDER_RATE`).
3. `oer_cycle` (`kind="network"`): consumes `u_0..3`, `v_0..3`, exposes `theta_vac`, `theta_OH_ads`, `theta_O_ads`, `theta_OOH_ads` (`DIMENSIONLESS`, `[0, 1]`), and owns four reversible `butler_volmer` PCET steps:

| Step | Reaction Equation |
| --- | --- |
| `oer_step1` | $\mathrm{vac} + \mathrm{H_2O} \rightleftharpoons \mathrm{OH_{ads}} + \mathrm{H^+} + \mathrm{e^-}$ |
| `oer_step2` | $\mathrm{OH_{ads}} \rightleftharpoons \mathrm{O_{ads}} + \mathrm{H^+} + \mathrm{e^-}$ |
| `oer_step3` | $\mathrm{O_{ads}} + \mathrm{H_2O} \rightleftharpoons \mathrm{OOH_{ads}} + \mathrm{H^+} + \mathrm{e^-}$ |
| `oer_step4` | $\mathrm{OOH_{ads}} \rightleftharpoons \mathrm{vac} + \mathrm{O_2} + \mathrm{H^+} + \mathrm{e^-}$ |

Summing all four columns of $S \in \mathbb{Z}^{8 \times 4}$ yields the overall 4-electron water oxidation stoichiometry $2\,\mathrm{H_2O} \rightleftharpoons \mathrm{O_2} + 4\,\mathrm{H^+} + 4\,\mathrm{e^-}$. `screen.py` explicitly verifies both $E S = 0$ and that total cycle electron transfer equals `kinetic_spec.n_electrons` (with `n_electrons` bound locked to `LinearBound(4, 4)`).

#### Nernst–Arrhenius–Butler–Volmer Rate Laws & Wegscheider Balance

With exact rational parameters in `OERKineticSpec` (baseline: $E_0 = 123/100\;\mathrm{V}$, $R = 8314/1000\;\mathrm{J/(mol\cdot K)}$, $T = 298\;\mathrm{K}$, $n = 4$, $F = 96485\;\mathrm{C/mol}$, $Q = 1$, $E_{\text{app}} = 128/100\;\mathrm{V}$, $A_{\text{fwd},i} = A_{\text{rev},i} = 10^6\;\mathrm{s}^{-1}$, $E_{a,\text{fwd}} = (35000, 38000, 40000, 37000)\;\mathrm{J/mol}$, $E_{a,\text{rev}} = (38000, 37000, 35000, 40000)\;\mathrm{J/mol}$, $\alpha_i = 1/2$):

$$
E_{\text{eq}} = E_0 - \frac{R T}{n F}\ln Q, \qquad
\eta = E_{\text{app}} - E_{\text{eq}}, \qquad
f = \frac{F}{R T},
$$

$$
u_i = A_{\text{fwd},i}\exp\!\left(-\frac{E_{a,\text{fwd},i}}{RT} + \alpha_i f\eta\right), \qquad
v_i = A_{\text{rev},i}\exp\!\left(-\frac{E_{a,\text{rev},i}}{RT} - (1 - \alpha_i) f\eta\right).
$$

**Wegscheider Thermodynamic Cycle-Balance Invariant (`OERKineticSpec.is_wegscheider_balanced`):**

$$
\prod_{i=0}^{3} A_{\text{fwd},i} = \prod_{i=0}^{3} A_{\text{rev},i}
\qquad \land \qquad
\sum_{i=0}^{3} E_{a,\text{fwd},i} = \sum_{i=0}^{3} E_{a,\text{rev},i}.
$$

Under this invariant, the cycle affinity simplifies identically to $\ln\!\left(\prod_i u_i / \prod_i v_i\right) = 4 f \eta$, ensuring zero net flux at equilibrium ($\eta = 0$). It is enforced both at mutation time (`spec_with_updates` rejects unbalanced updates with `ValueError`; `build_oer_catalyst_variant` shifts `Ea_fwd_i` and `Ea_rev_i` identically by `delta_ea`) and during screening (`screen.py` under `screen:param_bounds`).

#### 4D King–Altman `ClosedSimplex (Fin 4)` Proof & Steady-State Uniqueness

For positive rates $u, v : \mathrm{Fin}\;4 \to \mathbb{R}_{>0}$ with periodic indexing on $\mathrm{Fin}\;4$, `cert_multidomain.py` constructs the four directed spanning-tree weights pointing into state $i$:

$$
W_i(u, v) = u_{i+1} u_{i+2} u_{i+3} + v_i u_{i+2} u_{i+3} + v_i v_{i+1} u_{i+3} + v_i v_{i+1} v_{i+2}, \qquad
D(u, v) = \sum_{i \in \mathrm{Fin}\;4} W_i(u, v),
$$

$$
\pi_i(u, v) = \frac{W_i(u, v)}{D(u, v)}, \qquad
J_i(u, v, \theta) = u_i \theta_i - v_i \theta_{i+1}, \qquad
\mathrm{oerVF}_i(u, v, \theta) = J_{i-1}(u, v, \theta) - J_i(u, v, \theta), \qquad
J_{\text{net}}(u, v) = \frac{\prod_j u_j - \prod_j v_j}{D(u, v)}.
$$

In `<Prefix>Proof.lean`, `FormalChemGen` proves from first principles:
1. `edge_numerator`: $u_i W_i - v_i W_{i+1} = \prod_j u_j - \prod_j v_j$ for every $i \in \mathrm{Fin}\;4$.
2. `stationary_tree_identity`: for any $z : \mathrm{Fin}\;4 \to \mathbb{R}$ satisfying $\mathrm{oerVF}(u, v, z) = 0$, an explicit cofactor linear combination of the three adjacent balance equations $\mathrm{oerVF}_{i+1}, \mathrm{oerVF}_{i+2}, \mathrm{oerVF}_{i+3}$ proves $z_i D(u, v) = \left(\sum_j z_j\right) W_i(u, v)$.
3. `oer_king_altman_simplex_and_steady`: $\pi \in \mathrm{OpenSimplex}(\mathrm{Fin}\;4)$, $\pi \in \mathrm{ClosedSimplex}(\mathrm{Fin}\;4)$, $J_i(u, v, \pi) = J_{\text{net}}(u, v)$ for all $i$, $\mathrm{oerVF}(u, v, \pi) = 0$, and **for every $z \in \mathrm{ClosedSimplex}(\mathrm{Fin}\;4)$ with $\mathrm{oerVF}(u, v, z) = 0$, $z = \pi$**.
4. `oer_equilibrium_zero_flux`: $\prod u_i = \prod v_i \implies J_{\text{net}} = 0$, and $\prod v_i < \prod u_i \implies J_{\text{net}} > 0$.

#### Required OER Lean Theorems (5)

`oer_element_charge_balanced`, `oer_port_dimensions_consistent`, `oer_nernst_arrhenius_bv_pos`, `oer_king_altman_simplex_and_steady`, `oer_equilibrium_zero_flux`.

#### OER 4D Numerical Validation (`simulate_oer_mechanism`)

- **Analytic Anchor (`simulate:analytic_anchor`):** Verifies $|J_{\text{eq}}| < 10^{-12}$ and $|\sum \pi_{\text{eq}} - 1| \le 10^{-12}$ at $E_{\text{eq}}$, positive anodic current $I_{4e} = 4 J_{\text{net}} > 0$ and positive slope $dI_{4e}/dE > 0$ at $E_{\text{eq}} + 0.10\;\mathrm{V}$, and strictly increasing Arrhenius rates under $T \to T + 20\;\mathrm{K}$ evaluated at each temperature's own Nernst potential.
- **Stiff 4D Integration:** Uses exact constant Jacobian $M$ (built column-wise from basis vectors with `rhs_sign`), transforms $M$ into conserved coordinates $(\theta_{\text{vac}}, \theta_{\text{OH}}, \theta_{\text{O}}, \sum \theta)$ to accurately extract the smallest nonzero relaxation rate $\gamma_{\text{eig}}$ without roundoff masking, sets $t_{\text{end}} = \min(\max(50/\gamma_{\text{eig}}, 10), 10^4)$ (requiring $\gamma_{\text{eig}} \ge 10^{-6}$), and integrates via `Radau` with terminal simplex-exit event `min(y) + 1e-9` from 3 initial 4-simplex states: `(0.70, 0.10, 0.10, 0.10)`, `(0.10, 0.40, 0.30, 0.20)`, and `(0.10, 0.10, 0.20, 0.60)`.
- **Tolerance & Numerical Stabilization:** Uses `expm1` in `OERKineticSpec.analytic_steady` when Wegscheider-balanced to avoid catastrophic cancellation near $\eta = 0$; enforces two-tier stiff retry `(1e-9, 1e-12) → (1e-12, 1e-14)`, strict nonnegativity `min_coverage >= 0`, `max_simplex_sum_err <= 1e-9`, mixed tolerance `1e-6 + 1e-6 * |pred|` on all 4 coverages and $I_{4e}$, and multi-init terminal spread $\le 10^{-6}$.

---

### 2.3 Catalytic Reactor Chain (`catalytic_reactor`)

#### Species Inventory & Conservation Matrix $E$

`formalchemgen/reactor_models.py` defines six species (`REACTOR_SPECIES`) modeling competitive adsorption of reactant $A$ and inert/inhibitor $I$ followed by surface isomerization $A^* \rightleftharpoons B + *$:

| Species (`name`) | Phase | Composition | `sites` | `charge` |
| --- | --- | --- | ---: | ---: |
| `vac` | `surface` | `()` | `1` | `0` |
| `A_ads` | `surface` | `(("C", 1), ("H", 4))` | `1` | `0` |
| `I_ads` | `surface` | `(("N", 2),)` | `1` | `0` |
| `A_gas` | `gas` | `(("C", 1), ("H", 4))` | `0` | `0` |
| `B_gas` | `gas` | `(("C", 1), ("H", 4))` | `0` | `0` |
| `I_gas` | `gas` | `(("N", 2),)` | `0` | `0` |

`surface_species = ("vac", "A_ads", "I_ads")`. The Lean certificate builds $E \in \mathbb{Z}^{4 \times 6}$ with rows `(C, H, N, sites)` (`include_charge=False` because all reactor species are neutral; `screen.py` additionally checks the zero `charge` row).

#### Four-Node Reactor Train & Effective Kinetics

`build_catalytic_reactor_parent` wires four sequential nodes:

1. `arrhenius_kinetics` (`kind="drive"`): `(A0, Ea, R_gas, T_temp)` $\to$ `k_surf` (`FIRST_ORDER_RATE`).
2. `langmuir_competitive_adsorption` (`kind="network"`): `(k_surf, K_A, K_I, p_A, p_I, p_ref)` $\to$ `k_eff` (`FIRST_ORDER_RATE`), `(theta_vac, theta_A_ads, theta_I_ads)` (`DIMENSIONLESS`); owns three `mass_action_surface` steps (`adsorb_A`, `adsorb_I`, `surface_isom`).
3. `reactor_sizing` (`kind="network"`): `(k_eff, conversion_X, n_cstr_stages)` $\to$ `(tau_pfr, tau_ncstr)` (`TIME_DIM`).
4. `semenov_thermal_safety` (`kind="network"`): `(tau_pfr, tau_ncstr, semenov_psi)` $\to$ `thermal_margin` (`DIMENSIONLESS`).

With baseline exact parameters ($A_0 = 10^6\;\mathrm{s}^{-1}$, $E_a = 45000\;\mathrm{J/mol}$, $R = 8314/1000\;\mathrm{J/(mol\cdot K)}$, $T = 450\;\mathrm{K}$, $K_A = 2$, $K_I = 1$, $p_A = 1$, $p_I = 1/2$, $p_{\text{ref}} = 1$, $X = 4/5$, $N = 3$, $\psi = 3/10$):

$$
k_{\text{surf}} = A_0 \exp\!\left(-\frac{E_a}{R T}\right), \qquad
\theta_A = \frac{K_A p_A}{1 + K_A p_A + K_I p_I}, \qquad
\theta_I = \frac{K_I p_I}{1 + K_A p_A + K_I p_I}, \qquad
\theta_{\text{vac}} = \frac{1}{1 + K_A p_A + K_I p_I},
$$

$$
k_{\text{eff}} = k_{\text{surf}} \frac{K_A p_{\text{ref}}}{1 + K_A p_A + K_I p_I}, \qquad
\tau_{\text{PFR}} = \frac{-\ln(1 - X)}{k_{\text{eff}}}, \qquad
\tau_{N\text{-CSTR}} = \frac{N \left((1 - X)^{-1/N} - 1\right)}{k_{\text{eff}}},
$$

$$
\psi_{\text{crit}} = e^{-1}, \qquad \mathrm{thermal\_margin} = e^{-1} - \psi.
$$

`ReactorKineticSpec.thermal_regime(crit_tol=1e-12)` classifies `"safe"` ($e^{-1} - \psi > 10^{-12}$), `"critical"` ($|e^{-1} - \psi| \le 10^{-12}$), and `"runaway"` ($e^{-1} - \psi < -10^{-12}$).

#### Required Catalytic Reactor Lean Theorems (5)

`reactor_element_site_balanced`, `reactor_port_dimensions_consistent`, `reactor_arrhenius_langmuir_bounds`, `reactor_pfr_beats_ncstr`, `reactor_semenov_runaway_boundary`.

- `reactor_arrhenius_langmuir_bounds` proves $0 < k_{\text{surf}} < A_0$ and $\sum_{i \in \mathrm{Fin}\;2} \mathrm{competitiveCoverage}(K, p, i) < 1$ for all $K_i > 0$ and $p_i \ge 0$ (extending `ChemPaperLib`'s positive-pressure lemma across the $p_i = 0$ boundary).
- `reactor_pfr_beats_ncstr` proves $0 < k_{\text{eff}}$ and $\tau_{\text{PFR}}(k_{\text{eff}}, X) < \tau_{N\text{-CSTR}}(k_{\text{eff}}, N, X)$ for all $X \in (0, 1)$ and $N \ge 1$.
- `reactor_semenov_runaway_boundary` certifies all four Semenov regimes for $\mathrm{semenovResidual}(\psi, \theta) = \psi e^\theta - \theta$: global bound $\theta e^{-\theta} \le e^{-1}$, supercritical runaway ($\psi > e^{-1} \implies \forall \theta,\; \theta < \psi e^\theta$), critical tangency ($\psi = e^{-1} \implies \theta = 1$ is the unique steady state with zero derivative), and subcritical bistability ($0 < \psi < e^{-1} \implies \exists \theta_{\text{lo}} \in (0, 1),\; \theta_{\text{hi}} > 1$ with sign structure).

#### Reactor Numerical Validation (`simulate_reactor_mechanism`)

1. **`simulate:analytic_anchor`:** Checks $\theta_A + \theta_I < 1$, $|\sum \theta - 1| \le 10^{-12}$, $0 < k_{\text{surf}} < A_0$, and $\tau_{\text{PFR}} < \tau_{N\text{-CSTR}}$.
2. **`simulate:simplex_invariance`:** Verifies both:
   - Linear adsorption simplex balance and off-diagonal inwardness at all 3 vertices (scaled by `rhs_sign`), and
   - Semenov residual physics per regime: in `safe`, locates $\theta_{\text{lo}} \in (0, 1)$ via `scipy.optimize.brentq` and checks $|r(\theta_{\text{lo}})| < 10^{-10}$ with stabilizing sign flip $r(\theta_{\text{lo}} - \delta) > 0 > r(\theta_{\text{lo}} + \delta)$; in `critical`, checks $|r(1)| < 10^{-10}$ and nonnegativity across an interior grid on $(0, 2)$; in `runaway`, checks $r(1) > 0$ and exact global minimum $1 + \ln\psi > 0$.
3. **`simulate:steady_state_mismatch`:** Independently integrates $\tau_{\text{quad}} = \int_{1-X}^{1} \frac{dc}{k_{\text{eff}} c}$ with `scipy.integrate.quad` against $\tau_{\text{PFR}}$ and verifies the algebraic $N$-stage CSTR outlet recurrence $c_N = (1 + k_{\text{eff}}\tau_{N\text{-CSTR}}/N)^{-N}$ against $1 - X$ within $10^{-6}$.
4. **`simulate:multi_init_convergence`:** Integrates the $N$-stage linear transient CSTR cascade ODE with sparse bidiagonal Jacobian (`scipy.sparse.diags`, `Radau`) from three uniform initial fills (`0.0`, `0.5`, `1.0`) over $t_{\text{end}} = (50 + 2N) / \gamma$ where $\gamma = N/\tau_{N\text{-CSTR}} + k_{\text{eff}}$, verifying terminal spread $< 10^{-6}$ and outlet agreement with $1 - X$ within $10^{-6}$.

---

## 3. Automated Compositional Discovery & Deterministic Pareto Ranking

`formalchemgen/discover.py` orchestrates candidate screening, formal certification, numerical evaluation, and multi-objective Pareto ranking over any single mechanism family:

1. **Family Homogeneity & Canonical Deduplication:** Rejects empty or mixed-family batches and deduplicates candidates by `graph.canonical_sha256()`, keeping the first-seen `MechanismGraph` per unique digest.
2. **Staged Filtering Pipeline:**
   - `screen_mechanism(graph)` prunes structurally invalid candidates (`pruned_by_screen`).
   - If `verify_certificates=True`, generates and verifies a canonical Lean `v4.36.0` certificate in an isolated temporary directory (`certificate_module_prefix(graph)` + `candidate_artifact_dirname(graph)`), counting `cert_verified_count`.
   - For certified candidates (or all screen-feasible candidates when `verify_certificates=False`), runs `simulate_mechanism(graph)` and evaluates `objectives_fn(graph, simulation)` on `STATUS_SIM_PASSED` candidates. All passing candidates must return identical objective keys with finite real values.
3. **Deterministic Lexicographic & Pareto Extraction:**
   - Orients every objective coordinate toward minimization (`-value` for keys in `maximize_keys`, `+value` otherwise), ordered as `(primary_key, *sorted_other_keys)`.
   - Sorts eligible candidates deterministically by `(oriented_vector, graph_sha256)`.
   - Scans the sorted eligible list in a single pass: any strict dominator sorts strictly earlier, so a candidate is marked `pareto_optimal=True` iff no already-accepted frontier point `p != vector` satisfies `all(a <= b for a, b in zip(p, vector))`. Equal objective vectors are both retained as nondominated.
   - Optionally writes `diagram.{json,dot,svg}` into `Path(diagram_dir) / candidate_artifact_dirname(graph)` for each Pareto-optimal candidate.
   - Appends rejected candidates sorted deterministically by `(_failed_stage, name, graph_sha256)` (`0`: screen failure, `1`: certificate failure, `2`: simulation failure).

### Built-In Generators & Objectives

| Family | Built-In Generator | Built-In Objectives Function | Objective Directions |
| --- | --- | --- | --- |
| `her_surface` | `generate_her_candidates()` (7 inputs → 6 unique: `VolmerHeyrovsky`, `VHT`, `VH_Asymmetric`, `VT`, `VH_LowDrive`, plus pruned `VH_Unbalanced`) | `her_objectives` | `abs_current` (`maximize`), `abs_eta` (`minimize`) |
| `oer_surface` | `generate_oer_candidates()` (4 unique: `OER`, `OER_LowDrive`, `OER_LowBarrier`, plus pruned `OER_ThreeElectrons`) | `oer_objectives` | `oer_current` (`maximize`), `overpotential` (`minimize`) |
| `catalytic_reactor` | `generate_reactor_candidates()` (4 unique: `CatalyticReactor`, `Reactor_Cool`, `Reactor_Hot`, plus pruned `Reactor_NegativeAdsorption`) | `reactor_objectives` | `effective_rate` (`maximize`), `thermal_safety_margin` (`maximize`) |

---

## 4. Certificate Verification & Sandboxed Proof-Repair Security Model

### 4.1 6-Stage Lean `v4.36.0` Verification Pipeline

`formalchemgen/certificate.py` enforces the same 6-stage tamper-resistant pipeline across all three mechanism families (full table in [architecture_v0.1.md §4](architecture_v0.1.md)):

1. **Preflight & Provenance (`certificate:preflight`):** Lean `4.36.0`, `ChemPaperLib.olean`, identifier syntax, exact type-checked match of all 5 baseline provenance fields (`formalchem_commit`, `formalchem_dirty`, `lean_toolchain`, `lake_manifest_sha256`, `chempaperlib_olean_sha256`), `axiom_profile == "standard_only"`. Zero `lake` invocation.
2. **Graph & Spec Fingerprint (`certificate:graph_fingerprint_mismatch`):** Exact SHA-256 match for `expected_graph` and `expected_graph.kinetic_spec`.
3. **Required Theorem Bindings (`certificate:required_theorem_missing`):** Exact ordered `(theorem, stmt)` pairs from `required_theorems_for_mechanism(expected_graph)`.
4. **Statement Hash Lock & Non-Bypassable Canonical Regeneration (`certificate:statement_hash_mismatch`):** UTF-8 raw byte SHA-256 lock plus byte-for-byte regeneration from `render_statement_lean(expected_graph, prefix)`. Setting `verify_canonical_regeneration=False` allows downstream diagnostic inspection only; `verify_certificate` still rejects with `rejected_by_hash_lock`, and `VerificationResult.__post_init__` raises `ValueError` if `certificate_verified` is constructed with `canonical_regeneration_verified=False`.
5. **Isolated Fresh Compilation (`certificate:compile_failed`):** Copies the inspected statement and proof bytes into a private `tempfile.TemporaryDirectory(prefix="formalchemgen-lean-")` and runs `lean -R <tmp> -o <Module>.olean <Module>.lean` (180 s timeout) with `LEAN_PATH` placing `ChemPaperLib` and Lake packages ahead of `<tmp>` to prevent module shadowing.
6. **Kernel Metaprogram Audit (`lean --json --stdin`):**
   - **6a (`certificate:forbidden_statement_decl`):** Rejects any `.axiomInfo` or `.opaqueInfo` in either `<Prefix>Statement` or `<Prefix>Proof`.
   - **6b (`certificate:type_binding_mismatch`):** Verifies module ownership (`<Prefix>Statement` for `sn : Prop`, `<Prefix>Proof` for theorem `n`) and exact kernel type equality `info.type == Expr.const sn []`.
   - **6c (`certificate:axiom_audit_failed`):** Runs `Lean.collectAxioms` on every local declaration in both modules and restricts all axioms to `{propext, Classical.choice, Quot.sound}`.

### 4.2 Sandboxed Proof-Repair Loop (`formalchemgen/repair.py`)

`run_proof_repair_loop` operationalizes [AI-POLICY.md](../AI-POLICY.md) Rule 1 and Rule 2:

```text
generate_certificate(graph, sandbox, M<sha12>)
   ├── lock statement bytes & manifest bytes in memory
   ├── atomic _write_proof(initial_proof_source) → verify attempt 0
   └── for attempt = 1 .. max_attempts:
         1. candidate = strategy(locked_stmt_text, current_proof, diagnostics, attempt)
         2. verify locked_inputs() (exact byte match + not symlink on statement & manifest)
              └─ mismatch → re-verify, record attempt, return STATUS_REPAIR_TAMPER_REJECTED
         3. atomic _write_proof(candidate) via staging dir + Path.replace()
         4. ver = verify_certificate(..., verify_canonical_regeneration=True)
         5. verify locked_inputs() again & record RepairAttemptRecord (diagnostics ≤ 2000 chars)
         6. if ver.status == certificate_verified and canonical_regeneration_verified:
              return STATUS_REPAIR_VERIFIED
       return STATUS_REPAIR_EXHAUSTED
```

- **Symlink & Side-Effect Defense:** `_read_source` refuses symlinks (`path.is_symlink()`), and `_write_proof` stages the candidate proof inside a sibling temporary directory and commits via `Path.replace()`, ensuring a strategy cannot redirect writes through a symlink.
- **Honest Scope of `DiagnosticProofRepairer`:** `DiagnosticProofRepairer` is an **offline deterministic oracle reference strategy**, not a general automated theorem prover or LLM prover. It pre-renders the canonical proof blocks for `required_theorems_for_mechanism(graph)`, parses Lean diagnostics for line numbers (`Proof.lean:<line>:<col>`), theorem/statement identifiers (`\b<name>(?:_stmt)?\b`), or unlocated `sorry`/`sorryAx` errors, and replaces **one** mismatched theorem block per attempt while preserving imports, separators, and private helper lemmas. External symbolic provers or LLM-backed proof strategies can be plugged directly into the same `RepairStrategy` signature without weakening any sandbox or kernel invariant.

---

## 5. Public Python API Contract Reference (`v0.2.0`)

All schema records are `@dataclass(frozen=True, slots=True)` inheriting deterministic canonical JSON serialization (`to_canonical_json()`) and SHA-256 hashing (`canonical_sha256()`).

### 5.1 Top-Level Package Exports (`formalchemgen/__init__.py`)

- **`__version__`:** `"0.2.0"`
- **Direct schema re-exports (22 immutable types):**
  - `v0.1` (16): `CheckResult`, `DiagramArtifacts`, `Dimension7D`, `KineticModelSpec`, `LinearBound`, `Lineage`, `MechanismGraph`, `MechanismNode`, `Port`, `ReactionStep`, `ScreenReport`, `SimulationResult`, `SimulationTrajectoryResult`, `Species`, `VerificationResult`, `Wire`
  - Added in `v0.2` (6): `OERKineticSpec`, `ReactorKineticSpec`, `DiscoveryCandidate`, `DiscoveryReport`, `RepairAttemptRecord`, `RepairReport`
- **Lazy PEP 562 (`__getattr__`) exports (12 operations & reference strategy):**
  - `v0.1` (9): `screen_mechanism`, `addition`, `substitution`, `crossover`, `generate_certificate`, `verify_certificate`, `render_diagram`, `simulate_mechanism`, `polarization_sweep`
  - Added in `v0.2` (3): `run_discovery` (`formalchemgen.discover`), `run_proof_repair_loop` (`formalchemgen.repair`), `DiagnosticProofRepairer` (`formalchemgen.repair`)

### 5.2 `formalchemgen.schema`

- **Kinetic Specifications & Union:**
  - `KineticModelSpec` (`family="her_surface"`): unchanged from `v0.1`.
  - `OERKineticSpec(family="oer_surface", E0=123/100, R_gas=8314/1000, T_temp=298, n_electrons=4, F_faraday=96485, Q_quotient=1, E_app=128/100, A_fwd=(10^6,)*4, Ea_fwd=(35000,38000,40000,37000), A_rev=(10^6,)*4, Ea_rev=(38000,37000,35000,40000), alpha=(1/2,)*4)` — methods: `nernst_potential()`, `overpotential(e_app_override=None)`, `effective_rates(e_app_override=None)`, `is_wegscheider_balanced()`, `surface_rhs_4d(theta, *, e_app_override=None, rhs_sign=1)`, `net_current(theta, *, e_app_override=None)`, `analytic_steady(e_app_override=None)`.
  - `ReactorKineticSpec(family="catalytic_reactor", A0=10^6, Ea=45000, R_gas=8314/1000, T_temp=450, K_A=2, K_I=1, p_A=1, p_I=1/2, p_ref=1, conversion_X=4/5, n_cstr_stages=3, semenov_psi=3/10)` — methods: `thermal_regime(crit_tol=1e-12)`, `analytic_metrics()`.
  - `KineticSpec = KineticModelSpec | OERKineticSpec | ReactorKineticSpec`.
- **Additional `v0.2` Data Contracts:**
  - `SimulationResult(..., extra_metrics: tuple[tuple[str, float], ...] = ())` — adds backward-compatible `extra_metrics` for multi-domain telemetry (`pi_0..3`, `net_flux`, `current_4e`, `overpotential_V`, `gamma_eig`, `current_num`, `k_surf`, `theta_A`, `theta_I`, `theta_vac`, `k_eff`, `tau_pfr`, `tau_ncstr`, `semenov_crit`, `thermal_margin`, `semenov_theta_lo`, etc.).
  - `RepairAttemptRecord(attempt, proof_sha256, statement_sha256_unchanged, manifest_sha256_unchanged, verification_status, failed_check_id, diagnostic_excerpt)`
  - `RepairReport(status, statement_sha256, attempts, final_verification)`
  - `DiscoveryCandidate(name, family, operator, parents, graph_sha256, screen_status, cert_status, sim_status, objectives, pareto_optimal)`
  - `DiscoveryReport(family, total_generated, pruned_by_screen, cert_verified_count, sim_passed_count, primary_key, objective_directions, candidates, pareto_front)`
- **Helpers (module-level in `formalchemgen.schema`):**
  - `frozen_items`, `items_view`, `spec_parameters(spec: KineticSpec)`, `spec_with_updates(spec: KineticSpec, updates: Mapping[str, Fraction])` (enforces `OERKineticSpec.is_wegscheider_balanced()`), `required_theorems_for_mechanism(graph)`, `certificate_module_prefix(graph)` (`f"M{graph.canonical_sha256()[:12]}"`), `candidate_artifact_dirname(graph)`.
- **Predefined `Dimension7D` Constants (15):**
  - `v0.1` (10): `DIMENSIONLESS`, `ELECTRIC_POTENTIAL`, `TEMPERATURE`, `FIRST_ORDER_RATE`, `CONCENTRATION`, `SECOND_ORDER_RATE`, `MOLAR_ENERGY`, `CURRENT_DENSITY`, `REACTION_RATE`, `SURFACE_COVERAGE`
  - Added in `v0.2` (5): `MOLAR_ENTROPY`, `MOLAR_CHARGE`, `PRESSURE`, `RECIPROCAL_PRESSURE`, `TIME_DIM`
- **Status Constants (17):**
  - All 14 `v0.1` `STATUS_*` constants, plus 3 repair statuses:
    - `STATUS_REPAIR_VERIFIED = "repaired_verified"`
    - `STATUS_REPAIR_EXHAUSTED = "repair_exhausted"`
    - `STATUS_REPAIR_TAMPER_REJECTED = "rejected_statement_tamper"`
- **Check ID Constants (17 + 2 aliases):**
  - All 17 `v0.1` `CHECK_*` constants (`5 screen + 8 certificate + 4 simulate`), plus convenience aliases `CHECK_STOICHIOMETRY = CHECK_SCREEN_STOICHIOMETRY` and `CHECK_PARAM_BOUNDS = CHECK_SCREEN_PARAM_BOUNDS`.

### 5.3 Domain Model Builders

- **`formalchemgen.her_models`:** `HER_SPECIES`, `DEFAULT_ETA`, `BASELINE_SPEC`, `build_asymmetric_bv_drive_node`, `build_tafel_branch_node`, `build_volmer_heyrovsky_parent`, `build_langmuir_tafel_parent`.
- **`formalchemgen.oer_models`:**
  - `OER_SPECIES: tuple[Species, ...]`
  - `build_oer_parent(e_app=Fraction(128, 100), t_temp=Fraction(298)) -> MechanismGraph`
  - `build_oer_catalyst_variant(base, step_index, *, delta_ea: Fraction, alpha_i=None, e_app=None, t_temp=None, name=None) -> MechanismGraph` — symmetric barrier shift on step `step_index ∈ {0, 1, 2, 3}` preserving Wegscheider balance via `substitution`.
- **`formalchemgen.reactor_models`:**
  - `REACTOR_SPECIES: tuple[Species, ...]`
  - `build_catalytic_reactor_parent(*, t_temp=450, n_cstr_stages=3, semenov_psi=Fraction(3, 10), a0=10**6, ea=45000, r_gas=Fraction(8314, 1000), k_a=2, k_i=1, p_a=1, p_i=Fraction(1, 2), p_ref=1, conversion_x=Fraction(4, 5)) -> MechanismGraph`
  - `build_reactor_variant(base, *, param_updates, name=None) -> MechanismGraph` — validates bounds and attributes `substitution` to the first node whose physical input changes.

### 5.4 Screening, Mutation, Certification, Repair, Simulation & Discovery Modules

| Module | Key Public Exports | `v0.2` Highlights |
| --- | --- | --- |
| `formalchemgen.screen` | `screen_mechanism(graph)` | Adds OER 4-electron stoichiometry balance check (`screen:stoichiometry`), OER `n_electrons` `[4, 4]` lock & Wegscheider balance check (`screen:param_bounds`), and reactor `n_cstr_stages >= 1` domain check |
| `formalchemgen.mutate` | `addition`, `substitution`, `crossover`, `compose_vht_by_addition`, `mutate_vh_asymmetric_by_substitution`, `compose_vt_by_crossover` | Synchronizes `MechanismGraph.parameters` and `KineticSpec` across all 3 families via `spec_parameters` / `spec_with_updates` |
| `formalchemgen.certificate` | `resolve_formalchem_root`, `preflight_lean_env`, `render_statement_lean`, `render_proof_lean`, `generate_certificate`, `verify_certificate` | Dispatches `oer_surface` and `catalytic_reactor` rendering to `cert_multidomain`; 180 s isolated `lean` build timeout |
| `formalchemgen.cert_multidomain` | `render_statement(graph, matrices, wires)`, `render_proof(graph, module_prefix)` | Generates 5 OER and 5 catalytic reactor locked statements and proofs |
| `formalchemgen.repair` | `RepairStrategy`, `DiagnosticProofRepairer`, `run_proof_repair_loop` | Sandboxed tamper-checked repair loop + offline deterministic oracle reference strategy |
| `formalchemgen.diagram` | `format_dimension`, `to_json`, `to_dot`, `to_svg`, `render_diagram` | Zero-external-dependency pure-Python JSON/DOT/SVG renderer across all 3 families |
| `formalchemgen.simulate` | `check_analytic_anchors`, `simulate_mechanism(graph, *, eta_override=None, prediction_override=None, rhs_sign=1, initial_coverages=(0.05, 0.50, 0.95), e_app_override=None)`, `polarization_sweep(graph, etas=None, *, e_apps=None)` | Unified family dispatcher; supports HER `etas` and OER `e_apps` or `etas` (relative to $E_{\text{eq}}$) polarization sweeps |
| `formalchemgen.sim_multidomain` | `simulate_oer_mechanism`, `simulate_reactor_mechanism` | 4D OER stiff `Radau` + King–Altman check; reactor adsorption simplex, Semenov `brentq`/regime check, PFR `quad`, and $N$-CSTR transient sparse `Radau` |
| `formalchemgen.discover` | `ObjectivesFn`, `run_discovery`, `her_objectives`, `oer_objectives`, `reactor_objectives`, `generate_her_candidates`, `generate_oer_candidates`, `generate_reactor_candidates` | End-to-end deduplication, Z3 pruning, Lean verification, SciPy scoring, deterministic Pareto front, and diagram export |

---

## 6. CLI Entry Points & Benchmark Specifications (`v0.2.0`)

### 6.1 Multi-Domain Discovery & Proof-Repair Demo (`examples/multidomain_discovery/run_v02_discovery.py`)

Runs automated compositional discovery across all three mechanism families (`her_surface`, `oer_surface`, `catalytic_reactor`)—covering Z3 pruning, Lean `v4.36.0` certificate auditing, SciPy validation and scoring, deterministic Pareto front extraction, and string diagram export—followed by a sandboxed OER proof-repair demonstration.

- **CLI Flags:**
  - `--output-dir <DIR>` — persist reports, Pareto diagrams, and summary artifacts
  - `--formalchem-root <PATH>` — override prebuilt `FormalChem` baseline location
  - `--skip-certificates` — run Z3 screening, SciPy validation, and Pareto ranking without invoking Lean
  - `--json` — print structured JSON summary to stdout

### 6.2 12-Case Multi-Domain Benchmark (`benchmarks/v02_multidomain_benchmark.py`)

Exercises OER verification and fault detection, catalytic reactor sizing and all three Semenov thermal regimes, and sandboxed proof-repair verification, budget exhaustion, and statement-tamper rejection.

- **CLI Flags:**
  - `--formalchem-root <PATH>` — override prebuilt `FormalChem` baseline location
  - `--json` — print structured JSON benchmark report to stdout

- **Exact 12-Case Benchmark Matrix (Fixed Order):**

| # | Case ID | Domain / Subsystem | Verification Target | `expected_status` | `expected_failed_check_id` |
| ---: | --- | --- | --- | --- | --- |
| 1 | `oer_baseline_verified` | OER (full pipeline) | Baseline `build_oer_parent()` passes Z3 screen, Lean `v4.36.0` certificate (5 OER theorems), and 4D `Radau` simulation | `PASS` | `None` |
| 2 | `oer_low_barrier_verified` | OER (full pipeline) | Wegscheider-preserving `build_oer_catalyst_variant` with lowered barrier passes full pipeline | `PASS` | `None` |
| 3 | `oer_fault_three_electrons` | OER (screen) | Invalid 3-electron OER spec rejected by cycle electron balance | `rejected_by_screen` | `screen:stoichiometry` |
| 4 | `oer_fault_wegscheider_violation` | OER (invariant) | Wegscheider cycle-balance violation rejected by the thermodynamic balance invariant guard (`spec_with_updates` / `is_wegscheider_balanced()`; also independently caught by `screen_mechanism` on raw unbalanced specs) | `rejected_by_invariant` | `invariant:wegscheider` |
| 5 | `oer_fault_outward_rhs_sim` | OER (simulation) | Reversed 4D simplex vector field (`rhs_sign=-1`) rejected during `Radau` integration | `rejected_by_simulation` | `simulate:simplex_invariance` |
| 6 | `reactor_baseline_safe_verified` | Reactor (full pipeline) | Baseline 3-stage safe reactor ($\psi = 3/10 < e^{-1}$) passes Z3 screen, Lean `v4.36.0` certificate (5 reactor theorems), and numerical validation | `PASS` | `None` |
| 7 | `reactor_cstr5_verified` | Reactor (full pipeline) | 5-stage CSTR variant (`n_cstr_stages=5`) passes full pipeline including 5-stage transient `Radau` cascade | `PASS` | `None` |
| 8 | `reactor_semenov_critical_verified` | Reactor (simulation) | Critical Semenov parameter ($\psi \approx e^{-1}$) verified numerically in the `critical` tangency regime | `simulation_passed` | `None` |
| 9 | `reactor_semenov_runaway_verified` | Reactor (simulation) | Supercritical Semenov parameter ($\psi > e^{-1}$) verified numerically in the `runaway` regime | `simulation_passed` | `None` |
| 10 | `repair_oer_two_theorems_verified` | Proof repair (OER) | `DiagnosticProofRepairer` repairs two broken OER theorems within budget against locked statement/manifest | `repaired_verified` | `None` |
| 11 | `repair_oer_budget_exhausted` | Proof repair (OER) | Repair budget exhausted before all `sorry` placeholders are resolved; kernel axiom audit fails | `repair_exhausted` | `certificate:axiom_audit_failed` |
| 12 | `repair_statement_tamper_rejected` | Proof repair (security) | Strategy attempting to tamper with locked `<Prefix>Statement.lean` is halted immediately | `rejected_statement_tamper` | `certificate:statement_hash_mismatch` |

### 6.3 Backward-Compatible `v0.1` Entry Points

All `v0.1` CLI scripts remain supported without signature changes:
- `examples/her_composition/run_her_mvp.py` (`--output-dir`, `--formalchem-root`, `--json`)
- `benchmarks/connection_screen.py` (`--json`) — 6-case typed-port & Z3 linear-domain benchmark
- `benchmarks/mutation_benchmark.py` (`--formalchem-root`, `--json`) — 16-case HER baseline + 14 single-point faults + 1 equivalent proof-rewrite control benchmark
