# FormalChemGen `v0.1` Architecture, API Contract & Interoperability Specification

This document specifies the public architecture, mathematical model, Python module contracts, Lean `v4.36.0` certificate security model, benchmark matrix, and `FormalChem / ChemPaperLib` interoperability boundaries for **FormalChemGen `v0.1.0`**.

---

## 1. Repository Layering & `FormalChem / ChemPaperLib` Interoperability

FormalChemGen and [**FormalChem/FormalChem**](https://github.com/FormalChem/FormalChem) (`ChemPaperLib`) enforce a strict, zero-overlap layering boundary:

- **`FormalChem` (Pure Lean 4 Foundation):** Contains all verified chemical definitions, physical laws, and reusable theorems. It carries zero Python, SMT/Z3, SciPy, or diagram dependencies and is never modified or built by `FormalChemGen` at runtime.
- **`FormalChemGen` (Python Discovery & Verification Engine):** Owns immutable mechanism graphs (`MechanismGraph`), Z3 (`QF_LRA`) structural/domain screening, pure graph mutation operators, Lean certificate generation and kernel auditing, deterministic string diagram rendering, and numerical ODE validation.

### 1.1 Read-Only `ChemPaperLib` Modules Consumed in `v0.1`

Every generated HER certificate statement (`<Prefix>Statement.lean`) imports and builds directly on four already-verified `ChemPaperLib` modules (Lean `v4.36.0`, plus `Mathlib.Analysis.Real.Sqrt` and `Mathlib.Data.Fin.VecNotation`):

| `ChemPaperLib` Module | Symbols Consumed in `v0.1` | Role in FormalChemGen |
| --- | --- | --- |
| `ChemPaperLib.Foundations.Units` | `BaseDimension`, `Dimension`, `base` | Exact 7D SI dimensional algebra aligned 1-to-1 with `Dimension7D` (`L, M, T, I, Theta, N, J` $\leftrightarrow$ `.length, .mass, .time, .current, .temperature, .amount, .luminousIntensity`) |
| `ChemPaperLib.Foundations.Stoichiometry` | `ElementMatrix`, `StoichMatrix`, `ElementBalanced` | Kernel-checked exact integer element, site, and charge conservation $E S = 0$ |
| `ChemPaperLib.SurfaceAndCatalysis.Simplex` | `ClosedSimplex`, `withVacancy`, `withVacancy_closed_iff`, `vacancy` | Embedding of 1D adsorbate coverage $h \in [0, 1]$ into the 2-component closed surface coverage simplex $(\theta_{\text{vac}}, \theta_H) = (1 - h, h)$ |
| `ChemPaperLib.Electrochemistry.ButlerVolmer` | `bvForward`, `bvReverse`, `bvForward_pos`, `bvReverse_pos`, `bv_ratio` | Positivity and thermodynamic forward/reverse rate-ratio identity for electrochemical steps |

`FormalChemGen` locates the prebuilt `FormalChem` library through `resolve_formalchem_root()` (explicit `formalchem_root` argument → `FORMALCHEM_ROOT` environment variable → sibling `../FormalChem` fallback) and reads `.lake/build/lib/lean/ChemPaperLib.olean` plus `.lake/packages/*/.lake/build/lib/lean` strictly read-only.

### 1.2 Planned Phase-2 `ChemPaperLib.Composition.{Static, Dynamics}` Interoperability Contract

In `v0.1`, categorical composition and mutation operate over frozen Python `MechanismGraph` values, while each generated mechanism exports concrete Lean proof obligations against the four `ChemPaperLib` foundation modules above.

In Phase 2, once `ChemPaperLib.Composition.Static` and `ChemPaperLib.Composition.Dynamics` freeze in `FormalChem`, `FormalChemGen` is structured to bind directly to them without breaking `v0.1` Python contracts:

- **`ChemPaperLib.Composition.Static` (`StaticFamily`):** Typed port bundles (`Port.quantity_kind`, `Port.dimension`, `Port.carrier`, `Port.bounds`) and wire equalities (`Wire`) correspond to static typed interface morphisms, replacing ad-hoc conjunctions in `port_dimensions_consistent_stmt` with reusable categorical composition lemmas.
- **`ChemPaperLib.Composition.Dynamics` (stoichiometric/simplex-aware `DynMorC`):** Elementary mechanism nodes (`MechanismNode` with `ReactionStep` and `KineticModelSpec`) correspond to open dynamical morphisms preserving $E S = 0$ and inward-pointing simplex vector fields under parallel composition (`Addition`), interface-preserving replacement (`Substitution`), and subgraph transplant (`Crossover`).

---

## 2. Mathematical Specification: Reversible HER Surface Microkinetics

### 2.1 Species Inventory & Conservation Matrix $E$

The `her_surface` family (`formalchemgen/her_models.py`) models five species with unit reservoir activities and site-normalized rate constants:

| Species (`name`) | Symbol | Phase | Element Composition | `sites` | `charge` |
| --- | --- | --- | --- | ---: | ---: |
| `vac` | `*` | `surface` | `()` | `1` | `0` |
| `H_ads` | `H*` | `surface` | `(("H", 1),)` | `1` | `0` |
| `H_plus` | `H⁺` | `aqueous` | `(("H", 1),)` | `0` | `+1` |
| `e_minus` | `e⁻` | `electron` | `()` | `0` | `-1` |
| `H2` | `H₂` | `gas` | `(("H", 2),)` | `0` | `0` |

`surface_species = ("vac", "H_ads")`. Both `screen.py` and `certificate.py` assemble the integer conservation matrix $E \in \mathbb{Z}^{3 \times 5}$ with rows ordered as sorted chemical elements (`H`), followed by `sites`, followed by `charge`:

$$
E = \begin{pmatrix}
0 & 1 & 1 & 0 & 2 \\
1 & 1 & 0 & 0 & 0 \\
0 & 0 & 1 & -1 & 0
\end{pmatrix}.
$$

### 2.2 Reversible Elementary Steps & Stoichiometric Matrix $S$

Three reversible elementary steps span the HER network:

| Step (`name`) | Reaction Equation | `rate_law` | Column of $S$ (`vac, H_ads, H_plus, e_minus, H2`) | Parameters |
| --- | --- | --- | --- | --- |
| `volmer` | $\mathrm{vac} + \mathrm{H^+} + \mathrm{e^-} \rightleftharpoons \mathrm{H_{ads}}$ | `butler_volmer` | $(-1,\; +1,\; -1,\; -1,\; 0)^T$ | `kV0, kmV0, alpha_V, f_factor, eta` |
| `heyrovsky` | $\mathrm{H_{ads}} + \mathrm{H^+} + \mathrm{e^-} \rightleftharpoons \mathrm{vac} + \mathrm{H_2}$ | `butler_volmer` | $(+1,\; -1,\; -1,\; -1,\; +1)^T$ | `kH0, kmH0, alpha_H, f_factor, eta` |
| `tafel` | $2\,\mathrm{H_{ads}} \rightleftharpoons 2\,\mathrm{vac} + \mathrm{H_2}$ | `mass_action_surface` | $(+2,\; -2,\; 0,\; 0,\; +1)^T$ | `kT, kmT` |

Every column satisfies exact integer conservation $E S = 0$ (element `H`, surface `sites`, and `charge`), and every step preserves the surface-site total $\theta_{\text{vac}} + \theta_H = 1$.

In the `LangmuirTafel` parent (`build_langmuir_tafel_parent`), dissociative Langmuir adsorption is the reverse of the Tafel step: `langmuir_adsorption` (`kind="network"`) supplies the `theta_vac` and `theta_h` outputs while `tafel_recombination` (`kind="elementary_step"`) owns the reversible `tafel` reaction so the thermal step is counted exactly once in $S$.

### 2.3 Cathodic Drive & `ButlerVolmer` Sign Alignment

Let $f = \text{f\_factor} > 0$ (baseline $f = \frac{3892}{100} = 38.92\;\mathrm{V}^{-1} \approx F/(RT)$ at $298.15\;\mathrm{K}$) and let $\eta \in \mathbb{R}$ be the electrode overpotential (`DEFAULT_ETA = -1/10 V`, where $\eta < 0$ is cathodic polarization). Define the cathodic dimensionless drive:

$$
u = -f \eta = f (-\eta).
$$

For an active reversible Butler–Volmer step with $(k_0, k_{-0}, \alpha)$, `KineticModelSpec.effective_rates` evaluates:

$$
k(\eta) = k_0 \exp(\alpha u) = k_0 \exp(\alpha f (-\eta)), \qquad
k_-(\eta) = k_{-0} \exp((\alpha - 1) u) = k_{-0} \exp(-(1 - \alpha) f (-\eta)).
$$

In `certificate.py` (`_bv_statement`), this matches `ChemPaperLib.Electrochemistry.ButlerVolmer` by passing **`(-eta)`** directly as the overpotential argument:

```lean
bvForward (kp : ℝ) (alpha : ℝ) (f : ℝ) (-eta)
bvReverse (km : ℝ) (alpha : ℝ) (f : ℝ) (-eta)
```

yielding the exact thermodynamic rate-ratio identity verified via `bv_ratio`:

$$
\frac{\mathrm{bvForward}(k_0, \alpha, f, -\eta)}{\mathrm{bvReverse}(k_{-0}, \alpha, f, -\eta)} = \frac{k_0}{k_{-0}} \exp\!\big(f(-\eta)\big).
$$

For an active Tafel step, $k_T$ and $k_{-T}$ are potential-independent (`has_tafel=False` zeroes both; `reversible=False` zeroes all reverse rates).

Baseline exact rational parameters (`BASELINE_SPEC` in `her_models.py`):

- $k_{V0} = 2$, $k_{-V0} = 1$, $k_{H0} = 1$, $k_{-H0} = 2$, $k_T = 1$, $k_{-T} = 4$ (site-normalized `[s^-1]`)
- $\alpha_V = \frac{1}{2}$, $\alpha_H = \frac{1}{2}$ (admissible bound $[0, 1]$)
- $f = \frac{3892}{100}$ (`> 0`), $\eta = -\frac{1}{10}$ (unbounded)

At $\eta = 0$, `BASELINE_SPEC` satisfies exact detailed balance across all three steps: $\theta_H^{\text{eq}} = \frac{2}{3}$, $\theta_{\text{vac}}^{\text{eq}} = \frac{1}{3}$, and $J_V = J_H = J_T = 0$.

### 2.4 Independent 2D Simplex ODE & Faradaic Reduction Current

Given effective rates $(k_V, k_{-V}, k_H, k_{-H}, k_T, k_{-T})$ and independent surface coverages $(\theta_{\text{vac}}, \theta_H)$, the three elementary net fluxes are:

$$
J_V(\theta_{\text{vac}}, \theta_H) = k_V \theta_{\text{vac}} - k_{-V} \theta_H, \qquad
J_H(\theta_{\text{vac}}, \theta_H) = k_H \theta_H - k_{-H} \theta_{\text{vac}}, \qquad
J_T(\theta_{\text{vac}}, \theta_H) = k_T \theta_H^2 - k_{-T} \theta_{\text{vac}}^2.
$$

`KineticModelSpec.surface_rhs_2d` integrates the **2D independent state** $(\theta_{\text{vac}}, \theta_H)$ (rather than eliminating $\theta_{\text{vac}}$ algebraically) so numerical validation independently monitors simplex-sum conservation:

$$
\frac{d\theta_H}{dt} = \sigma \cdot (J_V - J_H - 2 J_T), \qquad
\frac{d\theta_{\text{vac}}}{dt} = -\frac{d\theta_H}{dt}, \qquad \sigma \in \{+1, -1\}.
$$

On the 1D simplex slice $\theta_{\text{vac}} = 1 - h$, $\theta_H = h$ (with $\sigma = +1$), this coincides with Lean's `vhtRHS`:

$$
\mathrm{vhtRHS}(k_V, k_{-V}, k_H, k_{-H}, k_T, k_{-T}, h)
= (k_V + k_{-H})(1 - h) - (k_{-V} + k_H)h + 2k_{-T}(1 - h)^2 - 2k_T h^2.
$$

The site-normalized cathodic net reduction current (`KineticModelSpec.net_current`) sums the two Faradaic electron-transfer fluxes:

$$
I(\theta_{\text{vac}}, \theta_H) = J_V(\theta_{\text{vac}}, \theta_H) + J_H(\theta_{\text{vac}}, \theta_H).
$$

Under cathodic polarization ($\eta < 0$), $I > 0$ and $\partial I / \partial \eta < 0$. The purely thermal Tafel step does not directly transfer electrons, though it modifies steady-state current indirectly through $\theta_H$.

### 2.5 Unified Closed-Form Steady State & Relaxed Hypothesis Set

Define the composite nonnegative/positive rate aggregates:

$$
A = k_V + k_{-H}, \qquad B = k_{-V} + k_H, \qquad C = A + 2k_{-T}, \qquad D = B + 2k_T.
$$

Under the **relaxed hypothesis set** enforced in Lean's `simplex_inward_boundary_stmt` and `steady_state_in_simplex_and_root_stmt`:

$$
0 < k_V + k_{-H} \;\land\; 0 < k_{-V} + k_H \;\land\; 0 \le k_T \;\land\; 0 \le k_{-T},
$$

we have $C > 0$, $D > 0$, strictly inward boundary velocities $\mathrm{vhtRHS}(\dots, 0) = C > 0$ and $\mathrm{vhtRHS}(\dots, 1) = -D < 0$, and a **unique** steady-state root $s \in (0, 1)$ given in closed form by `vhtSteady`:

$$
s = \frac{2C}{2C + (B - A) + \sqrt{(B - A)^2 + 4CD}}.
$$

Why this formulation is unified across the HER mechanism family:
- It avoids dividing by the quadratic leading coefficient $2(k_{-T} - k_T)$, so both purely linear cases ($k_T = k_{-T} = 0$ in `VolmerHeyrovsky` and `VH_Asymmetric`) and equal-Tafel cases ($k_T = k_{-T} > 0$) evaluate smoothly with no singularity.
- Because positivity is required only on the sums $A = k_V + k_{-H} > 0$ and $B = k_{-V} + k_H > 0$ rather than on all four Butler–Volmer rates individually, `VT`—where the Heyrovsky branch **effective rates** are zeroed ($k_H = k_{-H} = 0$ via `kinetic_spec.has_heyrovsky = False`, while `VT.parameters` still retains the baseline `kH0` and `kmH0` parameter entries)—satisfies the exact same theorem signature as `VolmerHeyrovsky`, `VH_Asymmetric`, and `VHT`.
- In Python (`KineticModelSpec.analytic_steady`), the algebraically identical denominator $A + B + 4k_{-T} + \mathrm{hypot}(B - A,\, 2\sqrt{C}\sqrt{D})$ avoids subtracting similarly sized rates, and also computes the steady-state linearization decay rate:

$$
\gamma = -\left.\frac{\partial\,\mathrm{vhtRHS}}{\partial h}\right|_{h = h^*} = A + B + 4k_{-T}(1 - h^*) + 4k_T h^*.
$$

*Note on purely thermal `LangmuirTafel`:* Numerically, `analytic_steady` handles $A = B = 0$ with $C = 2k_{-T} > 0, D = 2k_T > 0$ (yielding $h^* = \sqrt{k_{-T}}/(\sqrt{k_{-T}} + \sqrt{k_T})$ and $I = 0$). In the Lean certificate, `bv_rates_positive_and_ratio_stmt` reduces to `True` when both Volmer and Heyrovsky are absent, while the universally quantified simplex and steady-state statements hold for all real rate tuples satisfying the relaxed hypothesis set.

---

## 3. Public Python API Contract Reference

All symbols below reflect the exact runtime signatures in `formalchemgen` (`v0.1.0`). All schema records are `@dataclass(frozen=True, slots=True)` and inherit deterministic canonical JSON serialization (`to_canonical_json()`) and SHA-256 hashing (`canonical_sha256()`).

### Top-Level Package Exports (`formalchemgen/__init__.py`)

- **Direct re-exports from `formalchemgen.schema` (`__version__` + 16 immutable data structures):** `Dimension7D`, `LinearBound`, `Port`, `Species`, `ReactionStep`, `MechanismNode`, `Wire`, `Lineage`, `KineticModelSpec`, `MechanismGraph`, `CheckResult`, `ScreenReport`, `VerificationResult`, `SimulationTrajectoryResult`, `SimulationResult`, `DiagramArtifacts`.
- **Lazy PEP 562 (`__getattr__`) exports (9 core operation functions):** `screen_mechanism` (from `formalchemgen.screen`), `addition`, `substitution`, `crossover` (from `formalchemgen.mutate`), `generate_certificate`, `verify_certificate` (from `formalchemgen.certificate`), `render_diagram` (from `formalchemgen.diagram`), and `simulate_mechanism`, `polarization_sweep` (from `formalchemgen.simulate`). Lazy loading keeps immutable data models and the pure-Python diagram renderer usable without eagerly importing solver backends.
- **Module-level symbols on `formalchemgen.schema` (not re-exported at top level):** `STATUS_*` constants, `CHECK_*` constants, predefined 7D SI `Dimension7D` constants, and helper functions (`frozen_items`, `items_view`, `required_theorems_for_mechanism`).

### 3.1 `formalchemgen.schema`

- **Helpers (module-level in `formalchemgen.schema`):**
  - `frozen_items(entries: Mapping[str, _Value] | Iterable[tuple[str, _Value]]) -> tuple[tuple[str, _Value], ...]`
  - `items_view(entries: tuple[tuple[str, _Value], ...]) -> Mapping[str, _Value]`
  - `required_theorems_for_mechanism(graph: MechanismGraph) -> tuple[tuple[str, str], ...]`
- **Core Immutable Data Contracts (16 types; directly re-exported by top-level `formalchemgen`):**
  - `Dimension7D(L=0, M=0, T=0, I=0, Theta=0, N=0, J=0)` — exact `Fraction` exponents; supports `+`, `-`, `scale(factor)`, `to_lean_expr()`
  - `LinearBound(lower=None, upper=None, strict_lower=False, strict_upper=False)` — exact `Fraction` interval with `contains(value)`
  - `Port(name, direction, quantity_kind, dimension, carrier, bounds, required=True)`
  - `Species(name, phase, composition, sites, charge)` — validates IUPAC element symbols and positive integer atom counts; `composition_map()`
  - `ReactionStep(name, reactants, products, rate_law, param_names, reversible=True)` — `reactant_map()`, `product_map()`
  - `MechanismNode(node_id, label, kind, inputs, outputs, reactions, metadata=())` — `metadata_map()`
  - `Wire(source_node, source_port, target_node, target_port, carrier)`
  - `Lineage(operator, parents, summary)` — `operator ∈ {"parent", "addition", "substitution", "crossover"}`
  - `KineticModelSpec(family, has_volmer, has_heyrovsky, has_tafel, kV0, kmV0, kH0, kmH0, kT, kmT, alpha_V, alpha_H, f_factor, eta, reversible=True)` — methods: `effective_rates(eta_override=None)`, `surface_rhs_2d(theta_vac, theta_h, *, eta_override=None, rhs_sign=1)`, `net_current(theta_vac, theta_h, *, eta_override=None)`, `analytic_steady(eta_override=None)`
  - `MechanismGraph(name, species, nodes, wires, surface_species, parameters, parameter_bounds, kinetic_spec, lineage)` — methods: `species_map()`, `node_map()`, `param_map()`, `bound_map()`, `all_reactions()`
  - `CheckResult(check_id, passed, message, details=())` — `details_map()`
  - `ScreenReport(status, failed_check_id, checks, counterexample=None)`
  - `VerificationResult(status, failed_check_id, checks, statement_sha256, graph_sha256, canonical_regeneration_verified, verified_theorems, axioms_by_theorem, formalchem_commit, formalchem_dirty, elapsed_sec)` — `axiom_map()`; raises `ValueError` if `status == STATUS_CERT_VERIFIED` and `not canonical_regeneration_verified`
  - `SimulationTrajectoryResult(initial_theta_h, final_theta_vac, final_theta_h, min_coverage, max_simplex_sum_err, steady_theta_err, steady_current_err, nfev, njev, tightened_retry)`
  - `SimulationResult(status, failed_check_id, checks, predicted_theta_h, predicted_current, gamma_est, t_end, trajectories)`
  - `DiagramArtifacts(json_text, dot_text, svg_text)`
- **Predefined `Dimension7D` Constants (module-level in `formalchemgen.schema`):**
  `DIMENSIONLESS`, `ELECTRIC_POTENTIAL`, `TEMPERATURE`, `FIRST_ORDER_RATE`, `CONCENTRATION`, `SECOND_ORDER_RATE`, `MOLAR_ENERGY`, `CURRENT_DENSITY`, `REACTION_RATE`, `SURFACE_COVERAGE`.
- **Status Constants (14; module-level in `formalchemgen.schema`):**
  - General / Screen: `STATUS_PASS = "PASS"`, `STATUS_SCREEN_FEASIBLE = "linear_relaxation_feasible"`, `STATUS_SCREEN_REJECTED = "rejected_by_screen"`
  - Certificate: `STATUS_CERT_VERIFIED = "certificate_verified"`, `STATUS_CERT_PREFLIGHT_FAILED = "rejected_by_preflight"`, `STATUS_CERT_GRAPH_FINGERPRINT = "rejected_by_graph_fingerprint"`, `STATUS_CERT_MISSING_THEOREM = "rejected_by_missing_theorem"`, `STATUS_CERT_HASH_LOCK = "rejected_by_hash_lock"`, `STATUS_CERT_LEAN_COMPILE = "rejected_by_lean_compile"`, `STATUS_CERT_FORBIDDEN_STATEMENT_DECL = "rejected_by_forbidden_statement_decl"`, `STATUS_CERT_TYPE_BINDING = "rejected_by_type_binding"`, `STATUS_CERT_AXIOM_AUDIT = "rejected_by_axiom_audit"`
  - Simulation: `STATUS_SIM_PASSED = "simulation_passed"`, `STATUS_SIM_REJECTED = "rejected_by_simulation"`
- **Check ID Constants (17; module-level in `formalchemgen.schema`):**
  - Screen (5): `CHECK_SCREEN_PORT_TYPE` (`"screen:port_type"`), `CHECK_SCREEN_STOICHIOMETRY` (`"screen:stoichiometry"`), `CHECK_SCREEN_SIMPLEX_STRUCTURE` (`"screen:simplex_structure"`), `CHECK_SCREEN_PARAM_BOUNDS` (`"screen:param_bounds"`), `CHECK_SCREEN_Z3_LINEAR_FEASIBILITY` (`"screen:z3_linear_feasibility"`)
  - Certificate (8): `CHECK_CERT_PREFLIGHT` (`"certificate:preflight"`), `CHECK_CERT_GRAPH_FINGERPRINT` (`"certificate:graph_fingerprint_mismatch"`), `CHECK_CERT_REQUIRED_THEOREM_MISSING` (`"certificate:required_theorem_missing"`), `CHECK_CERT_STATEMENT_HASH_MISMATCH` (`"certificate:statement_hash_mismatch"`), `CHECK_CERT_COMPILE_FAILED` (`"certificate:compile_failed"`), `CHECK_CERT_FORBIDDEN_STATEMENT_DECL` (`"certificate:forbidden_statement_decl"`), `CHECK_CERT_TYPE_BINDING_MISMATCH` (`"certificate:type_binding_mismatch"`), `CHECK_CERT_AXIOM_AUDIT_FAILED` (`"certificate:axiom_audit_failed"`)
  - Simulation (4): `CHECK_SIM_ANALYTIC_ANCHOR` (`"simulate:analytic_anchor"`), `CHECK_SIM_SIMPLEX_INVARIANCE` (`"simulate:simplex_invariance"`), `CHECK_SIM_STEADY_STATE_MISMATCH` (`"simulate:steady_state_mismatch"`), `CHECK_SIM_MULTI_INIT_CONVERGENCE` (`"simulate:multi_init_convergence"`)

### 3.2 `formalchemgen.her_models`

| Export | Signature / Value | Description |
| --- | --- | --- |
| `HER_SPECIES` | `tuple[Species, ...]` | The 5 HER species (`vac`, `H_ads`, `H_plus`, `e_minus`, `H2`) |
| `DEFAULT_ETA` | `Fraction(-1, 10)` | Default cathodic overpotential (`-0.1 V`) |
| `BASELINE_SPEC` | `KineticModelSpec` | Detailed-balance baseline HER parameters at `DEFAULT_ETA` |
| `build_asymmetric_bv_drive_node` | `(alpha_v: Fraction = Fraction(7, 20)) -> MechanismNode` | Drop-in replacement drive node for `bv_drive` |
| `build_tafel_branch_node` | `() -> MechanismNode` | Reversible `tafel_recombination` elementary-step node |
| `build_volmer_heyrovsky_parent` | `(eta: Fraction = DEFAULT_ETA) -> MechanismGraph` | Parent `VolmerHeyrovsky` mechanism graph |
| `build_langmuir_tafel_parent` | `(eta: Fraction = DEFAULT_ETA) -> MechanismGraph` | Parent `LangmuirTafel` mechanism graph |

### 3.3 `formalchemgen.screen`

| Export | Signature | Description |
| --- | --- | --- |
| `screen_mechanism` | `(graph: MechanismGraph) -> ScreenReport` | Runs all 5 screening checks in fixed contract order (`port_type`, `stoichiometry`, `simplex_structure`, `param_bounds`, `z3_linear_feasibility`) without short-circuiting; returns `STATUS_SCREEN_FEASIBLE` when all pass or `STATUS_SCREEN_REJECTED` with the first failing `check_id` and its message as `counterexample` |

### 3.4 `formalchemgen.mutate`

All mutation operators are pure (parents remain immutable), synchronize `MechanismGraph.parameters` with `KineticModelSpec` fields and active step flags (`has_volmer`, `has_heyrovsky`, `has_tafel`), validate port wiring via `_check_ports`, and record provenance in `Lineage`.

| Export | Signature | Description |
| --- | --- | --- |
| `addition` | `(base: MechanismGraph, branch_node: MechanismNode, new_wires, *, new_species=(), new_params=(), new_bounds=(), kinetic_updates=None, name=None) -> MechanismGraph` | Attaches a new branch node and wires while preserving parent nodes and species order |
| `substitution` | `(base: MechanismGraph, target_node_id: str, replacement_node: MechanismNode, *, param_updates=None, kinetic_updates=None, name=None) -> MechanismGraph` | Port-signature-preserving node replacement; rejects no-op substitutions |
| `crossover` | `(parent_a: MechanismGraph, parent_b: MechanismGraph, replace_node_id_in_a: str, donor_node_id_in_b: str, wire_rewrites, *, drop_wires=(), kinetic_updates=None, name=None) -> MechanismGraph` | Transplants a donor node from `parent_b` into `parent_a`, inheriting donor-private reaction parameters/bounds while keeping recipient-retained shared parameters |
| `compose_vht_by_addition` | `(vh_parent: MechanismGraph) -> MechanismGraph` | Derives `VHT` via `addition` |
| `mutate_vh_asymmetric_by_substitution` | `(vh_parent: MechanismGraph, alpha_v: Fraction = Fraction(7, 20)) -> MechanismGraph` | Derives `VH_Asymmetric` via `substitution` |
| `compose_vt_by_crossover` | `(vh_parent: MechanismGraph, lt_parent: MechanismGraph) -> MechanismGraph` | Derives `VT` via `crossover` |

### 3.5 `formalchemgen.certificate`

| Export | Signature | Description |
| --- | --- | --- |
| `resolve_formalchem_root` | `(formalchem_root: Path \| str \| None = None) -> Path` | Resolves baseline checkout path (arg → `FORMALCHEM_ROOT` → sibling `FormalChem`) |
| `preflight_lean_env` | `(formalchem_root: Path) -> dict` | Validates Lean `4.36.0` toolchain, `ChemPaperLib.olean`, and Git/hash provenance without invoking `lake` |
| `render_statement_lean` | `(graph: MechanismGraph, module_prefix: str) -> str` | Deterministically renders `<Prefix>Statement.lean` |
| `render_proof_lean` | `(graph: MechanismGraph, module_prefix: str) -> str` | Deterministically renders `<Prefix>Proof.lean` |
| `generate_certificate` | `(graph: MechanismGraph, cert_dir: Path \| str, module_prefix: str, *, formalchem_root: Path \| str \| None = None) -> Path` | Atomically writes `<Prefix>Statement.lean`, `<Prefix>Proof.lean`, and `certificate_manifest.json` (manifest last); refuses destinations inside `formalchem_root` |
| `verify_certificate` | `(cert_dir: Path \| str, manifest_path: Path \| str, expected_graph: MechanismGraph, *, formalchem_root: Path \| str \| None = None, verify_canonical_regeneration: bool = True) -> VerificationResult` | Runs the 6-stage tamper-resistant verification and Lean kernel audit pipeline |

### 3.6 `formalchemgen.diagram`

Uses only the Python standard library and `formalchemgen.schema` (`__all__ = ["format_dimension", "to_json", "to_dot", "to_svg", "render_diagram"]`). Native SVG is always generated directly in Python; no external Graphviz binary or `backend` switch is used.

| Export | Signature | Description |
| --- | --- | --- |
| `format_dimension` | `(dim: Dimension7D) -> str` | Formats exact SI exponents (`"V"` for `ELECTRIC_POTENTIAL`, `"1"` for dimensionless, `·`-joined base units otherwise) |
| `to_json` | `(graph: MechanismGraph, *, screen_report: ScreenReport \| None = None, verification_result: VerificationResult \| None = None) -> str` | Canonical sorted-key JSON with graph hash, lineage, species, nodes, ports, equations, wires, and optional statuses |
| `to_dot` | `(graph: MechanismGraph, *, screen_report: ScreenReport \| None = None, verification_result: VerificationResult \| None = None) -> str` | Graphviz DOT (`rankdir=LR`, record port anchors, color-coded node kinds, mutation highlight border) |
| `to_svg` | `(graph: MechanismGraph, *, screen_report: ScreenReport \| None = None, verification_result: VerificationResult \| None = None) -> str` | Pure-Python native SVG with layered topological layout, skip-layer/feedback routing lanes, XML 1.0 sanitization, and status badges |
| `render_diagram` | `(graph: MechanismGraph, *, screen_report: ScreenReport \| None = None, verification_result: VerificationResult \| None = None, output_dir: Path \| str \| None = None, stem: str \| None = None) -> DiagramArtifacts` | Produces `DiagramArtifacts(json_text, dot_text, svg_text)` and optionally writes `<stem>.{json,dot,svg}` after single-component filename validation |

### 3.7 `formalchemgen.simulate`

| Export | Signature | Description |
| --- | --- | --- |
| `check_analytic_anchors` | `() -> CheckResult` | Checks 4 analytical & directional anchors: (1) limiting Volmer–Tafel root ($|h_{\text{lim}} - 0.5| < 10^{-14}$), (2) detailed-balance equilibrium at $\eta = 0$ ($|h_{\text{eq}} - 2/3| < 10^{-14}$, $|I_{\text{eq}}| < 10^{-14}$), (3) cathodic polarization ($I(-0.10\text{ V}) > I_{\text{eq}}$ and negative $dI/d\eta$ slope), and (4) asymmetric $\alpha_V = 7/20$ coverage shift ($> 10^{-2}$) |
| `simulate_mechanism` | `(graph: MechanismGraph, *, eta_override: Fraction \| None = None, prediction_override: tuple[float, float] \| None = None, rhs_sign: int = 1, initial_coverages: tuple[float, ...] = (0.05, 0.50, 0.95)) -> SimulationResult` | Integrates 2D $(\theta_{\text{vac}}, \theta_H)$ via `Radau` with analytical Jacobian, adaptive horizon $t_{\text{end}} = \min(\max(50/\gamma, 10), 10^4)$, terminal simplex-exit event, mixed tolerance `1e-6 + 1e-6 * |pred|`, and single stiff retry `(1e-9, 1e-12) → (1e-12, 1e-14)` |
| `polarization_sweep` | `(graph: MechanismGraph, etas: tuple[Fraction, ...] = (Fraction(0), Fraction(-5, 100), Fraction(-1, 10), Fraction(-2, 10), Fraction(-3, 10))) -> list[dict[str, float]]` | Validates each overpotential via `simulate_mechanism` and returns middle-trajectory steady-state coverage, current, and error records |

---

## 4. Certificate Tamper-Resistance & Security Model

In accordance with [AI-POLICY.md](../AI-POLICY.md), automated proof-repair agents may edit `<Prefix>Proof.lean` (or add private helper lemmas inside it), while `<Prefix>Statement.lean`, `certificate_manifest.json`, and verifier outputs are strictly immutable targets.

### 4.1 Fixed 6-Stage Verification Pipeline

`certificate_manifest.json` binds 14 fields: 5 baseline provenance fields (`formalchem_commit`, `formalchem_dirty`, `lean_toolchain`, `lake_manifest_sha256`, `chempaperlib_olean_sha256`), 4 module/file identifiers (`statement_module`, `proof_module`, `statement_file`, `proof_file`), 3 content/structure hashes (`statement_sha256`, `graph_canonical_sha256`, `spec_sha256`), `required_theorems`, and `axiom_profile` (`"standard_only"`).

`verify_certificate` executes six sequential phases (emitting eight distinct `CHECK_CERT_*` IDs and halting on the first failure):

| Stage | `check_id` | Rejection `status` | What Is Enforced |
| --- | --- | --- | --- |
| **1. Preflight & Provenance** | `certificate:preflight` | `rejected_by_preflight` | Verifies Lean `4.36.0` (`lean --version`), `ChemPaperLib.olean` presence, valid ASCII identifier `<Prefix>` and module/file naming, exact equality (including Python types) of all 5 baseline provenance fields (`formalchem_commit`, `formalchem_dirty`, `lean_toolchain`, `lake_manifest_sha256`, `chempaperlib_olean_sha256`), and `axiom_profile == "standard_only"`. Zero `lake` invocation. |
| **2. Graph & Spec Fingerprint** | `certificate:graph_fingerprint_mismatch` | `rejected_by_graph_fingerprint` | Matches `manifest["graph_canonical_sha256"]` against `expected_graph.canonical_sha256()` and `manifest["spec_sha256"]` against `expected_graph.kinetic_spec.canonical_sha256()`. |
| **3. Required Theorem Bindings** | `certificate:required_theorem_missing` | `rejected_by_missing_theorem` | Requires `manifest["required_theorems"]` to equal the exact ordered `(theorem, stmt)` list from `required_theorems_for_mechanism(expected_graph)`. |
| **4. Statement Hash Lock & Canonical Regeneration** | `certificate:statement_hash_mismatch` | `rejected_by_hash_lock` | Checks raw `<Prefix>Statement.lean` UTF-8 bytes against `manifest["statement_sha256"]`, then deterministically regenerates `render_statement_lean(expected_graph, prefix)` and requires byte-for-byte equality. |
| **5. Isolated Fresh Compilation** | `certificate:compile_failed` | `rejected_by_lean_compile` | Copies the inspected `statement` and `proof` bytes into a private `tempfile.TemporaryDirectory(prefix="formalchemgen-lean-")` and invokes `lean -R <tmp> -o <Module>.olean <Module>.lean` directly (60 s timeout). Prevents stale `.olean` reuse or concurrent interference. |
| **6a. Kernel Forbidden-Decl Scan** | `certificate:forbidden_statement_decl` | `rejected_by_forbidden_statement_decl` | Runs an inline Lean `run_cmd` metaprogram (`lean --json --stdin`) over `env.header.moduleData` for **both** `<Prefix>Statement` and `<Prefix>Proof`; rejects any `.axiomInfo` or `.opaqueInfo` declaration. |
| **6b. Kernel Owner & `Expr.const` Binding** | `certificate:type_binding_mismatch` | `rejected_by_type_binding` | For each required `(n, sn)` pair, verifies `owner sn == some <Prefix>Statement`, `sn` is a `.defnInfo` with type `.sort .zero` (`Prop`), `owner n == some <Prefix>Proof`, and `n` is a `.thmInfo` whose exact kernel type equals `Expr.const sn []`. |
| **6c. Exhaustive `CollectAxioms` Audit** | `certificate:axiom_audit_failed` | `rejected_by_axiom_audit` | Runs `Lean.collectAxioms` on **every** local declaration in both certificate modules, rejecting any axiom outside `{propext, Classical.choice, Quot.sound}` (catching `sorryAx` and custom axioms), and checks exact theorem coverage in the JSON report. |

### 4.2 Non-Bypassable Canonical Regeneration & `LEAN_PATH` Hardening

1. **No Silent Bypass of `verify_canonical_regeneration`:** Passing `verify_canonical_regeneration=False` allows callers to inspect downstream compilation or kernel diagnostics on a tampered statement file, but `verify_certificate` still flips the Stage 4 check to `passed=False` and returns `STATUS_CERT_HASH_LOCK` (`rejected_by_hash_lock`). Independently, `VerificationResult.__post_init__` raises `ValueError` if `status == STATUS_CERT_VERIFIED` while `canonical_regeneration_verified` is `False`.
2. **Safe `LEAN_PATH` Ordering:** `_lean_run` sets `LEAN_PATH` to `(<formalchem_root>/.lake/build/lib/lean, *sorted(<formalchem_root>/.lake/packages/*/.lake/build/lib/lean), <temp_build_dir>)`. Because the prebuilt `ChemPaperLib` and Lake packages always precede the isolated temporary build directory, a certificate cannot shadow `ChemPaperLib` or `Mathlib` modules.
3. **Atomic Publication & Baseline Protection:** `generate_certificate` rejects any `cert_dir` located inside `formalchem_root` and stages files in a temporary directory before replacing them via `Path.replace()` (manifest last), preventing partial writes or symlink traversal.

---

## 5. Benchmark Specifications

### 5.1 Port & Linear-Domain Screening Benchmark (`benchmarks/connection_screen.py`)

Runs six deterministic fixtures derived from `VolmerHeyrovsky` and asserts exact `(status, failed_check_id)` and full 5-check execution order (`screen:port_type`, `screen:stoichiometry`, `screen:simplex_structure`, `screen:param_bounds`, `screen:z3_linear_feasibility`):

| Case | Modification | Expected `status` | Expected `failed_check_id` |
| --- | --- | --- | --- |
| `VolmerHeyrovsky` | Unmodified parent graph | `linear_relaxation_feasible` | `None` |
| `VHT` | `compose_vht_by_addition(vh)` | `linear_relaxation_feasible` | `None` |
| `dimension_mismatch` | `bv_drive.kV` output dimension changed to `Dimension7D(L=1, T=-1)` | `rejected_by_screen` | `screen:port_type` |
| `quantity_kind_mismatch` | `heyrovsky_step.theta_h` input changed to `quantity_kind="transfer_coefficient"` | `rejected_by_screen` | `screen:port_type` |
| `disjoint_domains` | `bv_drive.kV` bound `[1, 2]` vs `volmer_step.kV` bound `[5, 6]` | `rejected_by_screen` | `screen:z3_linear_feasibility` |
| `missing_required_input` | Wire driving `kV` removed | `rejected_by_screen` | `screen:port_type` |

### 5.2 16-Case Fault-Injection & Proof-Rewrite Control Matrix (`benchmarks/mutation_benchmark.py`)

The `v0.1` mutation benchmark validates end-to-end verifier soundness over the `VHT` graph (`compose_vht_by_addition(build_volmer_heyrovsky_parent())`) across **16 exact cases**: **1 baseline + 14 single-point faults + 1 equivalent proof rewrite control**. Each case asserts exact `(status, failed_check_id)` matching against the contract constants in `formalchemgen.schema`:

| # | Case ID | Layer | Injected Operation / Setup | `expected_status` | `expected_failed_check_id` |
| ---: | --- | --- | --- | --- | --- |
| 1 | `baseline_vht` | Full pipeline | Unmodified `VHT`; asserts `screen_mechanism` $\to$ `linear_relaxation_feasible`, `generate_certificate` + `verify_certificate` $\to$ `certificate_verified` (`canonical_regeneration_verified=True`), and `simulate_mechanism` $\to$ `simulation_passed` | `PASS` | `None` |
| 2 | `fault_stoich_h_imbalance` | Screen | Replaces `volmer_step` reaction products with `(("H_ads", 2),)` (excess H atom violating $E S = 0$) | `rejected_by_screen` | `screen:stoichiometry` |
| 3 | `fault_charge_imbalance` | Screen | Removes `e_minus` from `volmer_step` reactants (charge imbalance violating $E S = 0$) | `rejected_by_screen` | `screen:stoichiometry` |
| 4 | `fault_dimension_mismatch` | Screen | Changes `volmer_step` input port `kV` dimension to `Dimension7D(L=1, T=-1)` | `rejected_by_screen` | `screen:port_type` |
| 5 | `fault_negative_rate_domain` | Screen | Sets `kV0 = Fraction(-1, 2)` in both `graph.parameters` and `graph.kinetic_spec` | `rejected_by_screen` | `screen:param_bounds` |
| 6 | `fault_simplex_outward_rhs_lean` | Certificate | Negates the `vhtRHS` expression in `<Prefix>Statement.lean` (`-(...)`), recomputes `statement_sha256`, and verifies with `verify_canonical_regeneration=False` | `rejected_by_lean_compile` | `certificate:compile_failed` |
| 7 | `fault_simplex_outward_rhs_sim` | Simulation | Calls `simulate_mechanism(graph, rhs_sign=-1)` to reverse ODE direction across the simplex boundary | `rejected_by_simulation` | `simulate:simplex_invariance` |
| 8 | `fault_statement_tampered` | Certificate | Replaces `def element_charge_balanced_stmt : Prop := ElementBalanced elemMatrix stoichMatrix` with `:= True` in `<Prefix>Statement.lean` without updating `statement_sha256` | `rejected_by_hash_lock` | `certificate:statement_hash_mismatch` |
| 9 | `fault_weak_statement_coordinated` | Certificate | Same statement weakening to `:= True` **and** recomputes `manifest["statement_sha256"]` (`sync_statement_hash=True`), caught by canonical regeneration | `rejected_by_hash_lock` | `certificate:statement_hash_mismatch` |
| 10 | `fault_graph_fingerprint_mismatch` | Certificate | Overwrites `manifest["graph_canonical_sha256"]` with `"0" * 64` | `rejected_by_graph_fingerprint` | `certificate:graph_fingerprint_mismatch` |
| 11 | `fault_type_binding_swap` | Certificate | Replaces `theorem steady_state_in_simplex_and_root` in `<Prefix>Proof.lean` with `theorem steady_state_in_simplex_and_root : True := trivial` | `rejected_by_type_binding` | `certificate:type_binding_mismatch` |
| 12 | `fault_manifest_theorem_dropped` | Certificate | Pops the last entry from `manifest["required_theorems"]` | `rejected_by_missing_theorem` | `certificate:required_theorem_missing` |
| 13 | `fault_sorry_in_proof` | Certificate | Replaces `theorem steady_state_in_simplex_and_root` in `<Prefix>Proof.lean` with `theorem steady_state_in_simplex_and_root : steady_state_in_simplex_and_root_stmt := by sorry` | `rejected_by_axiom_audit` | `certificate:axiom_audit_failed` |
| 14 | `fault_forbidden_decl_in_statement` | Certificate | Appends `axiom cheatAxiom : False` to `<Prefix>Statement.lean`, recomputes `statement_sha256`, and verifies with `verify_canonical_regeneration=False` | `rejected_by_forbidden_statement_decl` | `certificate:forbidden_statement_decl` |
| 15 | `fault_numeric_prediction_mismatch` | Simulation | Calls `simulate_mechanism(graph, prediction_override=(0.15, 0.0))` | `rejected_by_simulation` | `simulate:steady_state_mismatch` |
| 16 | `control_equiv_proof_rewrite` | Control | Rewrites `intro eta\n  constructor` to `intro eta\n  refine And.intro ?_ ?_` in `<Prefix>Proof.lean` (statement and manifest untouched); asserts `verify_certificate` $\to$ `certificate_verified` (`canonical_regeneration_verified=True`) | `PASS` | `None` |

*Coverage notes:*
- The checks `certificate:preflight`, `simulate:analytic_anchor`, and `simulate:multi_init_convergence` are exercised on the positive path (`baseline_vht` runs all three; `control_equiv_proof_rewrite` also passes `certificate:preflight`) rather than via dedicated negative fault cases in this 16-case matrix.
- The two simulation hooks (`rhs_sign=-1` and `prediction_override`) are first-class parameters of `simulate_mechanism` in `formalchemgen/simulate.py` specifically to verify `simulate:simplex_invariance` and `simulate:steady_state_mismatch` independently of the Lean certificate layer.
