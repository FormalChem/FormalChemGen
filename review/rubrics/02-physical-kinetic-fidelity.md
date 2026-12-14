# Rubric 02 — Physical, Dimensional & Compositional Fidelity (`v1.0.0`)

**Applies to:** `formalchemgen/units.py`, `formalchemgen/ir.py`, `formalchemgen/catalog.py`, `formalchemgen/catalogs/chemlib_v05_core.yaml`, `formalchemgen/compose.py`, `formalchemgen/screen.py`, `formalchemgen/backends.py`, `formalchemgen/discover.py`, `benchmarks/v1_catalog_compose_screen_benchmark.py`, and `benchmarks/v1_cross_domain_discovery_benchmark.py`.

---

## P0 Hard Blockers (Immediate Short-Circuit Reject)

### `02-P0-1`: 7D SI Port Alignment & Single-Driver Wire Integrity
- Verify that `ports_compatible` (`formalchemgen/compose.py`) and `_ports` (`formalchemgen/screen.py`) enforce exact equality of:
  1. `Dimension7D` 7-axis rational SI exponents `(L, M, T, I, Theta, N, J)`;
  2. `quantity_kind` and `carrier` (matching `wire.carrier`);
  3. Non-empty `LinearBound` overlap (respecting `strict_lower`/`strict_upper`);
  4. At most one driver per input port and valid `("out", "in")` directionality.
- Confirm every wire emits a corresponding Tier 1 `wire_<i>_dimensions` Lean `LeanDimEq` obligation in `build_proof_bundle` (`formalchemgen/lean_kernel.py`).
- **Fail (P0)** if dimensional mismatches, dual-driven inputs, or silent unit conversions bypass `compose.py` or `screen.py`.

### `02-P0-2`: Optional Exact Integer Conservation ($E \cdot S = 0$) & Simplex Pools
- When a `ComposedSystem` declares `ReactionDecl` entries:
  - Verify `_stoichiometry` (`formalchemgen/screen.py`) checks exact integer conservation ($E \cdot S = 0$) across all IUPAC element symbols (validated against all 118 elements in `SpeciesDecl`), `sites`, and electrical `charge`, rejecting duplicate species or non-positive coefficients.
  - Verify `build_proof_bundle` (`formalchemgen/lean_kernel.py`) emits `element_balanced` (`Chemlib.Foundations.Stoichiometry.ElementBalanced`) proved via kernel `decide` whenever both `species` and `reactions` are present.
  - Verify `_simplexes` (`formalchemgen/screen.py`) requires positive weights and positive RHS on every `simplex_pool` constraint and confirms every reaction conserves each species-backed pool inventory.
- **Fail (P0)** if a stoichiometrically imbalanced reaction or non-conserved simplex pool passes screening.

### `02-P0-3`: Declarative Z3 `QF_LRA` Feasibility & Minimal Unsat Core
- Verify `_linear` (`formalchemgen/screen.py`) encodes exact rational port bounds, wire equalities, parameter bounds/values, calibration bounds, and `affine_le`/`affine_eq`/`simplex_pool` constraints in Z3 `QF_LRA` with `smt.core.minimize = True`.
- Confirm ambiguous port aliases raise `ValueError` rather than silently aliasing distinct variables, strict equalities are rejected, and infeasible systems return exact minimal `unsat_core` labels excluding redundant constraints (verified by `benchmarks/v1_catalog_compose_screen_benchmark.py`).
- **Fail (P0)** if Z3 screening drops wire equalities, silently ignores `unknown` solver status, or emits non-minimal/misattributed conflict cores.

### `02-P0-4`: Honest `MonotoneEdgeSpec` / `BridgeLemma` Domain & Codomain Compatibility
- Verify `MonotoneEdgeSpec._validate` (`formalchemgen/ir.py`) enforces agreement between `comparison` and `direction`, requires `domain_bounds` if and only if `domain_kind == "rat_interval"`, and requires an explicit `not_chainable_reason` whenever `chainable == False`.
- Verify `derive_monotone_bridges` and `_accepts` (`formalchemgen/compose.py`) chain consecutive edges **only** when the producer's `codomain_kind` is mathematically contained in the consumer's `domain_kind`:
  - `univ` feeds only `univ`;
  - `Ioi_zero` feeds `univ` or `Ioi_zero`;
  - `Ioo_zero_one` feeds `univ`, `Ioi_zero`, `Ioc_zero_one`, `Ioo_zero_one`, or a `rat_interval` with `lower <= 0` and `upper >= 1`.
- Confirm `Ioc_zero_one` initial edges narrow honestly to the open interior `Ioo_zero_one` (`effective_domain`) and that range lemmas (`Set.MapsTo`) are discharged via `codomain_lemma_fqn` or declared `chemlib_symbols` (never assumed vacuously).
- **Fail (P0)** if a monotonicity bridge composes incompatible domains/codomains, flips `net_direction` incorrectly, or chains a `chainable=False` edge.

### `02-P0-5`: Anti-Degeneration Check — Zero Domain-Specific Branches in Core Discovery
- Inspect `formalchemgen/compose.py`, `formalchemgen/screen.py`, `formalchemgen/backends.py` (`RuleBasedProposer`, `LLMProposer`), and `formalchemgen/discover.py` to verify there are **zero hardcoded domain names, morphism IDs, or family-specific branches**.
- Confirm `benchmarks/v1_cross_domain_discovery_benchmark.py` reconstructs all 6 cross-domain target topologies (`transport`, `electrode`, `binding`, each spanning $\ge 3$ chemical subdomains) strictly by running `RuleBasedProposer` over seeds + `chemlib_v05_core.yaml` and verifying exact `structural_sha256` matches—never by hand-constructing target variants inside the discovery loop.
- **Fail (P0)** if domain-specific branching, hardcoded morphism-ID special cases, or shortcut target assembly is introduced into core discovery or composition modules.

---

## P1 Material Risks (Fix Before Merge)

### `02-P1-1`: Catalog Integrity & Backend Validation
- Confirm `chemlib_v05_core.yaml` parses cleanly under `_Loader` (rejecting duplicate YAML mapping keys), all ports are indexed by `find_producers`/`find_consumers`, and `catalog.validate_against_backend(backend)` succeeds against compiled `chemlib@v0.5.0` (verified by `benchmarks/v1_catalog_compose_screen_benchmark.py`).
- Confirm all nominal/illustrative parameters in `CalibratedParameterSpec` carry honest `basis` (`"assumed"`, `"literature"`, or `"fitted"`) and provenance strings.

### `02-P1-2`: Independent Numerical & Interval Cross-Checks on Cross-Domain Studies
- Confirm `benchmarks/v1_cross_domain_discovery_benchmark.py` independently cross-checks its certified cross-domain studies with exact rational Krawczyk flux balance (`transport`), Richardson-extrapolated numerical derivatives (`electrode`, max error `< 1e-9`), and ODE + quadrature + root finding (`binding`, `DOP853` + `quad` + `brentq`, absolute error `< 1e-10`).

---

## P2 Quality Checks
- No-op mutations (`substitution` or `crossover` leaving both `structural_sha256()` and `parameter_values` unchanged) continue raising `ValueError("Empty ...")`.
- Domain tags conform to `[a-z][a-z0-9_.-]*` and match `chemlib` subdomain organization cleanly.
