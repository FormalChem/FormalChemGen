# Rubric 03 — Exact Rational Intervals, Krawczyk & Empirical Verdicts (`v1.0.0`)

**Applies to:** `formalchemgen/intervals.py`, `formalchemgen/krawczyk.py`, `formalchemgen/lab_bridge.py`, `formalchemgen/backends.py` (`RegistryEvaluatorBackend`), `formalchemgen/ir.py`, and `benchmarks/v1_lab_interval_benchmark.py`.

---

## P0 Hard Blockers (Immediate Short-Circuit Reject)

### `03-P0-1`: Pure `Fraction` Outward Rounding & Relative-Scaled Negative Exponents
- Verify that all interval primitives in `formalchemgen/intervals.py` (`RatInterval`, `outward_round`, `sqrt_interval`, `exp_rat_bounds`, `exp_interval`, `log_rat_bounds`, `log_interval`) execute strictly in exact Python `fractions.Fraction` / `int` arithmetic with mathematically sound outward rounding (`lower` rounded down, `upper` rounded up) and reject floating-point coercion (`to_fraction`).
- Confirm `exp_rat_bounds` applies relative scaling (`scale = Fraction(2) ** -_binary_exponent(reciprocal.lower)`) for negative exponents so steep decay such as `exp(-100)` encloses the true value tightly without collapsing to `[0, 1/max_den]` (verified against 120-digit `Decimal` in `benchmarks/v1_lab_interval_benchmark.py`).
- Confirm `Budget` (`max_bits`, `max_leaves`, `max_depth`, `max_sec`) via `ContextVar` `bounded()` fails closed with `BudgetExceeded` (`ArithmeticError`)—never silently truncating or returning partial bounds.
- Floating-point arithmetic may appear **only** in wall-clock deadline timers (`time.monotonic()`).
- **Fail (P0)** if floating-point math computes or tightens any certified interval bound, or if budget exhaustion returns a partial interval.

### `03-P0-2`: General $n$-Dimensional Krawczyk Contraction & Neumann Sensitivities
- Verify `solve_krawczyk` (`formalchemgen/krawczyk.py`):
  1. Works for arbitrary state dimension $n \ge 1$ (`1D`, `2D`, `3D` verified in `benchmarks/v1_lab_interval_benchmark.py`) with exact Gauss-Jordan midpoint preconditioner $Y = J(m)^{-1}$;
  2. Certifies `certified_unique` on a leaf **only** when $\rho = \|I - Y J(X)\|_\infty < 1$ and $K(X) \subset \operatorname{int}(X)$ strictly in every coordinate;
  3. Covers the **entire** `initial_box` via bisection and returns `KrawczykResult("certified_unique", ...)` **only** if exactly one non-excluded leaf remains and is `certified_unique`, returning `excluded`, `inconclusive`, or `budget_exhausted` otherwise;
  4. Computes Neumann-series implicit parameter sensitivities $dx/dp = \sum_{k \ge 0} R^k (-Y F_p)$ with certified tail radius $\frac{\rho}{1 - \rho} \|R (-Y F_p)\|_\infty$ (verified on both linear systems and nonlinear nonzero-$\rho$ remainder in `benchmarks/v1_lab_interval_benchmark.py`).
- **Fail (P0)** if a singular center, non-contractive leaf, multi-root box, or budget exhaustion can return `certified_unique` or emit uncertified sensitivities.

### `03-P0-3`: `system_ref@2` + Historical `@1` Contracts & Verbatim Non-Normalized Rational Digests
- Verify `formalchemgen/lab_bridge.py` validates all seven schemas (`system_ref@2`, read-only historical `mechanism_ref@1`, `parameter_interval@1`, `observable_observation@1`, `model_discrepancy_cert@1`, `discrimination_task@1`, `discrimination_result@1`) with exact key sets (`_exact_keys`).
- Confirm `validate_lab_contract` and `lab_canonical_sha256` **never normalize** external rational strings before hashing: e.g., `"2/4"` remains verbatim `"2/4"` and produces a distinct `lab_canonical_sha256` from `"1/2"` (verified by `benchmarks/v1_lab_interval_benchmark.py`).
- Confirm `IntervalPrediction._validate` enforces `total_lower <= model_lower <= model_upper <= total_upper` and nonnegative `delta_bound`, `parameter_box_width`, and `discrepancy_width_increment`.
- Confirm `ModelDiscrepancySpec` and `model_discrepancy_cert@1` require all five nonnegative vector-field fields (`initial_bound_d0`, `trajectory_bound_dX`, `input_bound_dU`, `lipschitz_Lx`, `lipschitz_Lu`) when `delta_semantics == "vector_field_bound"` and all five `None` when `delta_semantics == "observable_residual"`.
- **Fail (P0)** if external rational strings are mutated/normalized before hashing or if vector-field discrepancy validation is inconsistent.

### `03-P0-4`: `python_interval` Strictly Forbidden from Claiming `proof_status="verified"`
- Verify that `validate_lab_contract` and `export_model_discrepancy_cert` (`formalchemgen/lab_bridge.py`) default `checker_backend="python_interval"` to `proof_status="not_run"` and raise `ValueError` whenever `proof_status="verified"` is combined with `checker_backend="python_interval"` or a missing/non-`.lean` `lean_certificate_path` (verified by `benchmarks/v1_lab_interval_benchmark.py`).
- **Fail (P0)** if any Python interval artifact can claim `proof_status="verified"`.

### `03-P0-5`: Three-Way Empirical Verdict Separation & Read-Only Overlays
- Verify `evaluate_empirical_verdict` and `apply_falsification_feedback` (`formalchemgen/lab_bridge.py`):
  1. Touching intervals ($[a, b]$ and $[b, c]$) are **not** disjoint (`RatInterval.is_disjoint` requires strict separation `<`);
  2. Strict disjointness against `expanded_uncertainty` or `standard_uncertainty` yields `inconsistent_at_coverage` and is **never** promoted to `falsified_hard_bound`;
  3. Only independently re-verified strict disjointness against a `hard_bound` observation (`coverage_factor is None`) yields `falsified_hard_bound`;
  4. Unbacked external claims in `discrimination_result@1["falsified_ref_ids"]` are isolated as `claimed_falsified_unverified`;
  5. `apply_falsification_feedback` returns an immutable `EmpiricalDiscoveryOverlay` with `certificates_untouched=True`, leaving `DiscoveryRun.canonical_json()` and all generated Lean certificate bytes 100% unchanged (verified by `benchmarks/v1_lab_interval_benchmark.py`).
- **Fail (P0)** if statistical uncertainty is promoted to `falsified_hard_bound`, touching intervals count as disjoint, or empirical feedback mutates any certificate or `DiscoveryRun`.

---

## P1 Material Risks (Fix Before Merge)

### `03-P1-1`: OED Separation Matrix & Degeneracy Honesty
- Confirm `export_competing_ensemble` computes exact rational pairwise gaps across the condition grid, checks coordinate/unit containment inside `condition_domain`, requires identical observable quantity/unit across candidates, and sets `degenerate_separation=True` whenever maximum separation is zero.

### `03-P1-2`: Operating Domain & Registry Layout Checks
- Confirm `validate_lab_bundle` and `export_model_discrepancy_cert` verify unit/quantity equality, `input_digests` matching, and condition containment (`_inside`).
- Confirm `RegistryEvaluatorBackend` (`formalchemgen/backends.py`) rejects ambiguous `semantics_ref` dispatches, mismatched `state_layout`/`param_layout`, and mismatched `observable_names`.

---

## P2 Quality Checks
- Interval subdivision defaults, denominator grids (`max_den=10**12`), series orders (`terms=18`), and budget defaults remain documented and covered by regression benchmarks.
