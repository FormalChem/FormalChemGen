# Rubric 03 — Exact Rational Intervals, Discrepancy & Empirical Verdicts

**Applies to:** `formalchemgen/intervals.py`, `formalchemgen/krawczyk_interval.py`, `formalchemgen/uncertainty.py`, `formalchemgen/lab_bridge.py`, `formalchemgen/nh3_thermal_models.py`, `formalchemgen/nh3_electro_models.py`, `formalchemgen/cert_nh3.py` (`verify_disjointness_lean_witness`), and any OED or falsification script.

---

## P0 Hard Blockers (Immediate Short-Circuit Reject)

### `03-P0-1`: Pure `Fraction` Outward Rounding — Zero Floating-Point Override
- All certified interval arithmetic (`RatInterval`, `exp_rat_bounds`, `exp_interval`, `log_rat_bounds`, `log_interval`, `outward_round`, `sqrt_interval`, `exp_interval_pos`, `log_positive`, `rounded`) must execute strictly in exact Python `fractions.Fraction` / `int` arithmetic with mathematically sound outward rounding (`lower` rounded down, `upper` rounded up).
- Floating-point numbers (`float`, `math.exp`, `math.log`, NumPy/SciPy) may appear **only** in:
  1. Non-binding wall-clock deadline timers (`Budget.max_wall_sec`); or
  2. Strictly read-only sanity cross-checks (`check_interval_encloses_nominal`).
- **Fail (P0)** if floating-point arithmetic is used to compute, tighten, shift, or override any certified `model_lower`, `model_upper`, `total_lower`, `total_upper`, `envelope_L`, `envelope_H`, or threshold (such as replacing exact `exp_interval(RatInterval(-1, -1))` with `math.exp(-1.0)` for the Semenov threshold $e^{-1}$).

### `03-P0-2`: Manifold Closure, Krawczyk Uniqueness & Fail-Closed Solvers
- **OER Wegscheider Manifold Closure (`uncertainty.py`):** `A_rev_3` and `Ea_rev_3` must be analytically eliminated along the Wegscheider manifold. Parameter boxes yielding non-positive derived bounds or explicit `A_rev_3`/`Ea_rev_3` bounds that fail to enclose the derived interval must raise `ValueError`.
- **NH3 Krawczyk & Peng–Robinson Solvers (`krawczyk_interval.py`):**
  - `solve_surface` must partition the entire closed unit square and certify strict Krawczyk inclusion ($K(X) \subset \text{int}(X)$, spectral norm $\rho < 1$, nonsingular preconditioner $\det Y \ne 0$) on a unique active leaf per parameter cell, with every excluded leaf backed by a strict separating interval not containing $0$.
  - `solve_pr_cubic` must certify a unique simple root on the physical half-line $z = Z - B > 0$ or return `inconclusive_multiphase` with `Z = None` and empty `phi`.
  - Any budget exhaustion (`max_bits`, `max_leaves`, `max_depth`, `max_wall_sec`), non-monotone Frumkin derivative, multiple candidate roots (`multiple_roots_possible`), or unresolved leaf must return `inconclusive` / `inconclusive_wall_clock` with **empty `observables`**—never a partial or midpoint-guessed interval.
- **Fail (P0)** if an unresolved solver emits any observable interval or silently discards a candidate root cell.

### `03-P0-3`: Explicit $\delta$ Width Decomposition & Vector-Field Semantics
- `IntervalPrediction` must explicitly separate:
  - `parameter_box_width` ($= \text{model\_upper} - \text{model\_lower}$ at $\delta = 0$); and
  - `discrepancy_width_increment` ($= (\text{total\_upper} - \text{total\_lower}) - \text{parameter\_box\_width}$).
- `apply_discrepancy` must handle both `linear` space ($[L - \delta, H + \delta]$) and strictly positive `log` space (outward-rounded multiplicative $\exp(\pm \delta)$, rejecting non-positive model lower bounds).
- When `delta_semantics == "vector_field_bound"`, all five nonnegative fields (`initial_bound_d0`, `trajectory_bound_dX`, `input_bound_dU`, `lipschitz_Lx`, `lipschitz_Lu`) must be supplied; when `delta_semantics == "observable_residual"`, all five must be `None`.
- **Fail (P0)** if $\delta$ is silently folded into `model_lower`/`model_upper`, applied with inward rounding, or validated inconsistently between `ModelDiscrepancySpec` and `model_discrepancy_cert@1`.

### `03-P0-4`: `python_interval` Strictly Forbidden from `proof_status="verified"`
- In `export_model_discrepancy_cert` (`formalchemgen/lab_bridge.py`), `checker_backend="python_interval"` must default to `proof_status="not_run"` and **raise `ValueError`** if `proof_status="verified"` is requested without a Lean checker backend (`lean4_rat` / `lean4_floatlib`) and an existing `.lean` certificate file.
- For optional Tier B witnesses (`verify_disjointness_lean_witness` in `cert_nh3.py`), output metadata must explicitly identify `tier="B_rational_disjointness_witness"` and declare `external_premises={"tier": "A", "checker_backend": "python_interval", "assumptions": ["cover", "enclose"]}` so Lean verification of rational endpoint disjointness is never misrepresented as Lean verification of Python interval arithmetic.
- **Fail (P0)** if any Python interval artifact claims `proof_status="verified"` or hides Tier A external premises.

### `03-P0-5`: Statistical Coverage Never Promoted to Hard Falsification
- In `evaluate_empirical_verdict` and `apply_falsification_feedback`:
  - Disjointness against `expanded_uncertainty` or `standard_uncertainty` observations **must** yield `inconsistent_at_coverage` and **never** `falsified_hard_bound`.
  - Only independently re-verified strict disjointness against a `hard_bound` observation (`coverage_factor is None`) may produce `falsified_hard_bound`.
  - Unbacked external falsification claims in `discrimination_result@1` must be isolated as `claimed_falsified_unverified`.
- **Fail (P0)** if statistical uncertainty intervals are promoted to hard-bound falsification or if touching intervals ($[a, b]$ and $[b, c]$) are treated as disjoint.

### `03-P0-6`: Empirical Feedback Never Mutates Lean Certificates or Discovery Reports
- `apply_falsification_feedback` must return a read-only `EmpiricalDiscoveryOverlay` with `certificates_untouched=True`.
- Replaying falsification feedback must leave `DiscoveryReport.to_canonical_json()` and all generated `.lean` / `certificate_manifest.json` bytes **100% unchanged**.
- **Fail (P0)** if empirical falsification alters certificate files, certificate statuses, or `DiscoveryReport` fields.

---

## P1 Material Risks (Fix Before Merge)

### `03-P1-1`: Competing-Mechanism OED Separation & Degeneracy Honesty
- `export_competing_ensemble` must compute exact rational pairwise separations and set `degenerate_separation=True` whenever maximum separation across the condition grid is zero.
- External `FormalChemLab` records must be hashed verbatim via `lab_canonical_sha256` when validating `input_digests`—never re-encoded or normalized before hashing.

### `03-P1-2`: Operating Condition & Protocol Predicate Enforcement
- `export_model_discrepancy_cert` and `validate_lab_bundle` must reject unit mismatches, condition domains that fail to enclose the observation conditions, and missing or invalid discrete protocol predicates (e.g., `charge_min`, `above_bulk_equilibrium`, `HOR_anode`, `diglyme`, `nanoparticle`).

---

## P2 Quality Checks
- Interval subdivision counts, denominator grids, and budget defaults are documented and covered by deterministic regression tests (including budget-failure paths).
