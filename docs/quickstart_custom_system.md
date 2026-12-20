# Quickstart: Adding a Custom System

This guide walks through adding your own chemical system to **FormalChemGen `v2.0.0`** in two ways:

- **Path A — Zero-Python 5-minute workflow:** declare the model, observations and run settings in three plain files (`model.json`, `observations.csv`, `run_config.json`), run one CLI command, and open the offline `report.html`.
- **Path B — Full Python mechanistic model:** write a `run_case.py` with custom interval contractors, discrepancy propagation hooks and Lean-checked contracts, following the three worked examples.

All rational numbers in the declarative files are **exact rational strings** (`"0.1686"`, `"1/5"`, `"-3/250"`). Binary floats (`0.1686` as a JSON number) are rejected. Stoichiometry counts (`composition`, `reactants`, `products`), `monotonic_signs` values (`-1`, `0`, `1`) and integer budget fields (`max_leaves`, `max_depth`, `max_bits`, `paired_refinement_budget`) must be JSON integers, not strings.

---

## Path A — Zero-Python 5-Minute Workflow

### 1. Create a project from a template

```bash
formalchemgen init-project my_catalyst --template minimal
```

Templates:

- `minimal` — a one-variable catalytic isomerization (A to B) with a single parameter pair, one observable and three simulated rows. Good for checking the toolchain end to end.
- `electrochem` — a continuous-flow CO2 reduction to CO system (Ag cathode / IrO2 anode), with two parameters (`theta_fe`, `theta_V0`), three operating variables (`j_mA_cm2`, `gap_mm`, `c_feed_mM`), one linear feed constraint, a `4.5 V` cell-voltage safety bound, a derived production-rate observable (`r_prod`) and one simulated external zero-gap MEA reference. Good for studying a coupled voltage/selectivity trade-off.
- `thermal_meoh` — the fixed-bed CO2-to-methanol system from the worked example (`CMA 400`, CuMn/Al2O3), including the Table 3 observations, the discrepancy bounds, the external reference ceilings and a compact candidate list (`candidate_points`).

The command creates an editable directory with exactly three files:

```text
my_catalyst/
  model.json        # exact model declarations: species, reactions, parameters, operating variables,
                    # linear constraints, safety bounds, observables and discrepancy_delta
  observations.csv  # training and holdout rows with operating coordinates, measured intervals and metadata
  run_config.json   # baseline point, objective, failure control, candidate grid, budget and OED settings
```

`init-project` refuses to overwrite a non-empty directory, so copy a template to a new name to start a variant.

### 2. Edit the three files

**`model.json`** — everything the workflow reasons about:

| Field | Meaning |
| --- | --- |
| `name`, `domain_tag` | Human labels shown in the report. |
| `material_ids`, `compartments` | Materials and reactor compartments exchanged with `FormalChemLab`. |
| `species`, `reactions` | Stoichiometry checked in Lean (`ElementBalanced` matrix theorem). |
| `parameters` | Each with `name`, `prior: [lower, upper]` exact strings, `unit`, `provenance`. Wide priors are fine: SIVIA prunes them. |
| `operating_vars` | Each with `name`, `bounds: [lower, upper]`, `unit`. These become the CSV coordinate columns. |
| `linear_constraints` | Exact linear hardware/barrier inequalities (`terms` of `[variable, weight]` pairs, `rhs`, optional `is_barrier`). |
| `safety_specs` | Nonlinear safety bounds on observables (`constraint_id`, `observable_name`, `upper_bound` and/or `lower_bound`). |
| `observables` | Each with `name`, `unit`, `formula` and optional `monotonic_signs`. See Section "Declarative Formula Rules". |
| `discrepancy_delta` | Constant output-side discrepancy interval per observable (`[lower, upper]`). Every downstream enclosure, safety check, dominance test and OED gap propagates it. |
| `literature_conditions`, `unmodeled_gaps`, `default_fallbacks`, `dropped_declarations` | Free-text provenance lists. Any non-empty `unmodeled_gaps`, `default_fallbacks` or `dropped_declarations` blocks a formal recommendation until discharged. |

**`observations.csv`** — one row per measured observable:

- Required identity columns: `observation_id`, `split` (`train` or `holdout`), `observable`, `unit`.
- Exactly one measurement form per row: either `value_low` and `value_high`, or `value` and `plus_minus` (giving the closed interval `[value - plus_minus, value + plus_minus]`).
- One column per operating variable (e.g. `time_s`, `T_K`, `P_bar`), inside the declared `bounds`.
- Provenance columns: `uncertainty_type`, `bound_interpretation`, `coverage_factor`, `duration_s`, `batch_id`, `evidence_tier` (`literature`, `wet_lab_local`, `simulated_benchmark`), `evidence_strength` (`single_trace`, `descriptive_spread`, `replicate_measured`), `blank_verified` (`true` or `false`), `dataset_doi`, `dataset_license`, `source`. All of these are required CSV header columns; the `coverage_factor` and `duration_s` cells may be left blank where they do not apply.
- Condition metadata columns use the prefix `meta:<key>` (for example `meta:catalyst_material`, `meta:reactor_type`). Metadata keys that vary across training rows and are not operating variables are rejected as unmodeled varying conditions; write `unknown` only when a condition is genuinely unknown.
- Rows sharing a `batch_id` are flagged as correlated. A holdout row whose unmodeled metadata differs from the training regime is excluded from in-regime holdout checks and listed in the report.

**`run_config.json`** — workflow arguments:

- `baseline_point`, `candidate_points` or `candidate_grid` (with optional `fixed` coordinates and optional `extra_candidates`), `objective_name`, `failure_observable`, `failure_threshold`, optional `extra_min_bounds` (a mapping from observable name to exact lower bound, enforced by `optimize.py` on discrepancy-propagated intervals when selecting dominating candidates; see Section "Safe operating-point screening").
- `dominance_mode`: `"uncoupled"` (candidate worst case above baseline best case) or `"paired"` (shared parameter boxes, independent worst-case discrepancies; requires a positive paired gain).
- `budget`: `InversionBudget` fields (`max_leaves`, `max_depth`, `min_width_ratio`, `max_sec`, `max_bits`).
- `external_references`: cross-structure ceilings (`reference_id`, `label`, `observable_name`, `measured_interval`, `unit`, `regime_kind`, `changed_factors`, `duration_s`, `replicates`, `blank_verified`, `source`). References with more than one changed factor are flagged as confounded.
- `oed_hypotheses` (two parameter-override objects) and `oed_observable`: optional hypothesis-discrimination design.

### 3. Run the workflow and open the report

```bash
formalchemgen run my_catalyst --skip-lean --out outputs/my_catalyst
```

The command prints a concise human-readable terminal summary by default; pass `--json` to print the canonical result instead (`--summary` is the explicit default and is mutually exclusive with `--json`; for the `demo-*` commands, the default is the compact JSON summary and `--summary` selects the human-readable terminal summary). Feasible runs write all JSON artifacts (`audit.json`, `inversion.json`, `optimization.json`, `holdout.json`, `decision.json`, ...) alongside the human-facing reports (runs that terminate early at inversion as `indeterminate` or `falsified` write `audit.json`, `inversion.json`, and both reports):

- `outputs/my_catalyst/report.html` — self-contained, offline, interactive diagnostic report (inline SVG interval chart, filterable/searchable/sortable operating-window explorer, prior-vs-posterior parameter bars, holdout table, verification provenance). No external scripts, fonts or network requests.
- `outputs/my_catalyst/report.md` — the same content as a concise Markdown summary.

`--skip-lean` produces a complete diagnostic report without a Lean certificate. For a `minimal`-template run the expected verdict is `blocked_pending_local_validation` with `evidence_stage=needs_local_calibration` (the template observations use `evidence_tier=simulated_benchmark`, not qualified local wet-lab data). Only training sets whose rows are all `evidence_tier=literature` enter `literature_only`; any other under-qualified training set uses `needs_local_calibration`.

---

## Declarative Formula Rules & Safety

Formulas in `model.json` are compiled, never executed as arbitrary Python.

### Allowed syntax

- Exact decimal rational literals (Python decimal syntax such as `0.5`, `3.43`, `1e-3`; hex/octal/binary and imaginary literals are rejected; exponents beyond 4096 are rejected). There are no binary floats anywhere in evaluation: every literal becomes a `Fraction`.
- Binary operators `+`, `-`, `*`, `/` and unary `+`/`-`.
- Power `**` with an integer literal exponent in `-12..12` (for example `x ** 2`, `x ** -1`). Variable exponents are rejected.
- Whitelisted functions: `max(a, b, ...)`, `min(a, b, ...)`, `abs(x)`.
- Parentheses up to depth 16; expression length 1 to 512 characters; AST depth 16 and at most 128 nodes.
- Names: parameters, operating variables, or observables declared **earlier** in the `observables` list. Forward references and cycles are rejected. Names starting with `__c`, Python keywords, and the function names `max`, `min`, `abs` are reserved.

Any other construct (comparisons, conditionals, strings, attributes, comprehensions, `lambda`, unknown functions, f-strings) raises a validation error at load time.

### Point and interval evaluation

Each observable is evaluated twice:

- **Point evaluation** substitutes exact rational values.
- **Interval evaluation** substitutes closed rational intervals with outward rounding (division by an interval containing zero is an error).

If an observable declares `monotonic_signs` — a JSON object mapping **every** parameter name to `-1`, `0` or `1` — the interval enclosure is computed by exact monotone corner evaluation (two exact rational corner points), eliminating interval-dependency overestimation. Without `monotonic_signs`, the compiled expression is evaluated with interval arithmetic on the AST; restructure formulas to avoid repeated subexpressions (for example write `1 - 1 / (1 + r)` instead of `r / (1 + r)` when `r` is reused) to keep enclosures tight.

### Derived observables and recursive `discrepancy_delta`

An observable whose formula references earlier observables is derived. For derived observables:

- Parameters may not be referenced directly by a formula that also references earlier observables (a derived observable is a pure function of variables and earlier observables).
- Interval enclosures evaluate only the reachable ancestor chain, once each, in declaration order. An ancestor with `monotonic_signs` uses corner enclosure; otherwise its interval extension is used.
- Discrepancy propagation depends on the code path. In `optimize.py` (`evaluate_robust`, `evaluate_paired_gain`, `optimize_operating_window`, `design_discriminating_experiment`), `ObservableSpec.predict(...)` is called and runs recursive derived `discrepancy_propagation` across upstream observables: each ancestor is first predicted as `prediction(ancestor) + delta[ancestor]`, then the derived formula is evaluated over those propagated intervals, and finally `delta[derived]` is added. In `inversion.py` (`invert_parameters`, `validate_out_of_sample`), `ObservableSpec.enclose(...)` is evaluated and only `discrepancy_delta[spec.name]` is applied directly (not upstream observable deltas). Recommend calibrating and holding out on base observables, or supplying an explicit `discrepancy_delta` on any derived observable used in `observations.csv`. Provide a `discrepancy_delta` entry for every observable that appears in training or holdout rows; unknown keys are rejected.

### Safe operating-point screening

`linear_constraints` and operating-variable bounds are screened by Z3 (`QF_LRA`). An `unsat` verdict yields a subset-minimal `unsat_core` shown verbatim in the report; a `sat` verdict only means the linear relaxation is satisfiable and does not certify nonlinear safety bounds. `extra_min_bounds` is not a Z3 constraint: it is checked separately inside `optimize.py` (`optimize_operating_window`) on the discrepancy-propagated observable intervals when selecting dominating candidates, so a candidate can pass Z3 screening yet be excluded from the dominating set by `extra_min_bounds`.

---

## Understanding Verdict Stages and Moving to Full Lean `v4.36.0` Certification

### Evidence qualification stages

| `recommendation_status` | `evidence_stage` | What it means | What to do next |
| --- | --- | --- | --- |
| `blocked_pending_local_validation` | `literature_only` | All training rows have `evidence_tier=literature`. Inversion, holdout and optimization still run and are reported, but no recommendation is released. | Follow the **Next-Step Bench Action Plan** in `report.html`. Add qualified local replicate calibration rows (`evidence_tier=wet_lab_local`, `evidence_strength=replicate_measured`, `blank_verified=true`) and an independent local holdout with a new `batch_id`. |
| `blocked_pending_local_validation` | `needs_local_calibration` | At least one gate is open: no qualified local replicate/blank calibration in training (any under-qualified training set not consisting solely of `evidence_tier=literature` rows, including `simulated_benchmark` rows, enters this stage), no independent local holdout batch, or the model declares non-empty `unmodeled_gaps`, `default_fallbacks` or `dropped_declarations`. | Close the listed gaps, or discharge the declarations in `model.json` with new evidence. |
| `blocked_holdout_mismatch` | `local_validation_failed` | An in-regime holdout observation does not overlap the outer parameter cover plus discrepancy bound. | Re-examine the model structure, the prior, or `discrepancy_delta`; a consistency failure is a necessary-condition violation, not a noise issue. |
| `blocked_pending_lean_certification` | `recommendation_candidate` | Every wet-lab gate passed (qualified local calibration, independent holdout, zero unresolved assumptions) and a dominating operating window exists, but the run used `--skip-lean`. | Re-run without `--skip-lean` (see below). |
| `blocked_no_dominating_candidate` | `recommendation_candidate` | Every wet-lab gate passed, but no admissible candidate satisfied both the dominance criterion and any configured `extra_min_bounds`. | Extend `candidate_points` / `candidate_grid`, calibrate parameters more tightly, review `extra_min_bounds`, or check whether `paired` mode is appropriate. |
| `certified_recommendation` | `recommendation_candidate` | All gates passed, a dominating candidate exists, and the Lean certificate was verified. `recommended_operating_point` is populated. | Use the reported point with its protocol constraints. |

When inversion does not produce an inner box, the workflow stops before optimization and reports `indeterminate` (boundary boxes only — tighten the budget or priors) or `falsified` (100% of the prior pruned — the reported `falsified_object` lists `model_structure`, `discrepancy_delta`, `prior_box` as the objects to re-examine).

### Running full Lean `v4.36.0` certification

Certification compiles two generated Lean modules against an existing Lean `v4.36.0` + Mathlib toolchain and the `Chemlib` `Foundations.Stoichiometry` module:

1. Install Lean `v4.36.0` via `elan` and ensure `Chemlib` is built. `formalchemgen` locates the library through `CHEMLIB_ROOT` (or `FORMALCHEM_ROOT`); when neither is set it looks for a sibling `chemlib` checkout with `.lake/build/lib/lean/Chemlib.olean`, then a sibling `FormalChem` checkout.
2. Confirm the toolchain first:

   ```bash
   export CHEMLIB_ROOT=/path/to/chemlib
   formalchemgen doctor
   ```

   `doctor` prints the pinned `lean-toolchain`, the core `.olean` SHA-256 and the `Foundations.Stoichiometry` module SHA-256. It fails if the toolchain is not `leanprover/lean4:v4.36.0` or a Lean executable is missing.
3. Re-run the project **without** `--skip-lean`:

   ```bash
   formalchemgen run my_catalyst --out outputs/my_catalyst
   ```

4. Inspect `outputs/my_catalyst/report.html`, Section 6. A verified run shows `certificate_verified`, the required theorems (for example `stoichiometry_balanced`, `hardware_bounds_satisfied`, `robust_dominance_certified` or `paired_dominance_certified`, `failure_control_certified`, `oed_separation_certified` where applicable), and the kernel-axiom audit restricted to `Classical.choice`, `Quot.sound` and `propext`. The certificate files are written under `outputs/my_catalyst/lean/` with hash-pinned manifest and statement/proof sources.

`certificate_verified` certifies the exact rational theorem statements (stoichiometry balance, hardware bounds, dominance or paired gain, failure control, OED separation). It does not formally verify the Python SIVIA loop; `system_sha256` binds the canonical model declaration (observable `formula` strings and declared monotonic signs), not the Python bytecode of custom hooks.

---

## Path B — Full Python Mechanistic Model

Use the Python API when you need custom HC4-style contractors (`contract_box`), hand-written monotone enclosures, non-additive `discrepancy_propagation` hooks, or programmatic diagnostics. The three worked examples are complete references:

- `examples/nature2024_li_nrr_v2/run_case.py` — continuous-flow Li-mediated nitrogen reduction (two-stage cells, electrode compartments, external ceiling references, OED hypotheses, `FormalChemLab` `experiment_observation@2` round-trip).
- `examples/xu2021_co2rr_v2/run_case.py` — pulsed CO2RR membrane-electrode assembly with native `dominance_mode="paired"` optimization on `j_C2H4_avg` and a `pulsed_chronoamperometry` round-trip.
- `examples/cma2025_thermal_meoh_v2/run_case.py` — non-electrochemical fixed-bed CO2-to-methanol (`CMA 400`), with 4D SIVIA contraction on conversion and selectivity, a Cu-sintering bed-temperature safety wall and a `reactor_thermal` fixed-bed round-trip.

The skeleton of a case is:

```python
from fractions import Fraction as F
from formalchemgen.audit import ExternalReference
from formalchemgen.intervals import RatInterval as I
from formalchemgen.inversion import InversionBudget
from formalchemgen.model import (LinearConstraint, MechanisticModel, ObservableSpec, Observation,
                                 OperatingVariable, ParameterSpec, Reaction, SafetySpec, Species,
                                 exact_point, monotone_enclosure)
from formalchemgen.workflow import run_v2_pipeline

# 1. Declare species/reactions, parameter priors, operating variables, linear and safety constraints.
# 2. Declare observables with exact point evaluator, interval enclosure or monotonic_signs,
#    optional contract_box(box, u, admissible) -> box | None (must be inclusion-preserving),
#    and optional discrepancy_propagation(model_intervals, delta, u) -> RatInterval
#    (must be inclusion-monotone in model_intervals).
# 3. Build Observation records (exact RatInterval measurements, evidence_tier/strength, blank_verified,
#    batch_id, conditions_meta) split into training and holdout tuples.
# 4. Call:
result = run_v2_pipeline(
    model, training,
    discrepancy_delta=DELTA,             # {observable: RatInterval}
    holdout_observations=holdout,
    candidate_points=grid(),
    baseline_point=baseline,
    objective_name="STY_MeOH",
    failure_observable="S_MeOH",
    failure_threshold=F("0.20"),
    extra_min_bounds={"S_MeOH": F("0.20")},
    external_references=(...),           # ExternalReference records
    dominance_mode="paired",             # or "uncoupled"
    oed_models=(hypothesis_a, hypothesis_b), oed_observable="S_MeOH",
    budget=InversionBudget(min_width_ratio=F(1, 32)),
    out_dir="outputs/my_case",
    skip_lean=True,                      # omit or False after CHEMLIB_ROOT is configured
)

from formalchemgen.report import format_terminal_summary, write_reports
paths = write_reports(result, model=model, training=training, holdout=holdout,
                      out_dir="outputs/my_case")
print(format_terminal_summary(result, model=model, report_paths=paths))
```

`write_reports` returns `{"html": Path("outputs/my_case/report.html"), "markdown": Path("outputs/my_case/report.md")}` and `format_terminal_summary` returns the compact console summary. For declarative projects, `formalchemgen.io_spec.run_project(project_dir, out_dir=..., skip_lean=...)` loads the three files and retains the original `model`, `training` and `holdout_observations` in the returned result, so the CLI can call the same report functions directly.

### Practical tips

- Start from `--template thermal_meoh` and shrink `candidate_grid` and `budget` first; a small grid converges in seconds without Lean.
- Keep `discrepancy_delta` constant across operating points — it is a measurement-model bound, never tuned per condition.
- Confirm ablations with the report: switching `dominance_mode` between `uncoupled` and `paired` changes whether overlapping marginal intervals can still certify a positive gain. The report marks a paired gain explicitly and never implies that `beats_reference=true` holds for cross-structure comparisons unless candidate lower bound exceeds reference upper bound.
- Keep the repository public-hygiene rules: no absolute local paths, no external URLs, and ASCII/English text in declarative files.
