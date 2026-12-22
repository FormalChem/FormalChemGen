# FormalChemGen v3 Benchmark Suite (`benchmarks/v3_bench`)

`benchmarks/v3_bench/` is the public, non-confidential, deterministic benchmark suite for **FormalChemGen v3**. It provides reproducible datasets, an independent reference checker, and a pre-registered evaluation protocol to objectively assess the full FormalChemGen v3 architecture:

1. **Candidate Generators** across three comparable synthesis routes:
   - **Route A**: Reaction template enumeration
   - **Route B**: Typed component-graph rewriting
   - **Route C**: Constrained JSON edit plans
2. **Four-Tier Formal Verifier (`L1`–`L4`)** enforcing structural, dimensional, thermodynamic, and model-card contract soundness.
3. **Multi-Mechanism Optimal Experimental Design (OED)** maximizing normalized worst-pair separation across competing mechanistic hypotheses.

---

## Suite Layout

```text
benchmarks/v3_bench/
├── README.md
├── MANIFEST.json
├── volmer_heyrovsky_tafel.json
├── chemhyp_hallubench_v0_dev.json
├── chemhyp_hallubench_v0_heldout.json
├── co2rr_pulsed_public_benchmark.json
├── thermal_meoh_public_benchmark.json
├── independent_ref_checker.py
├── eval_protocol.py
├── build_bench.py
└── verify_bench.py
```

---

## Benchmark Datasets

The suite comprises **4 public benchmark tasks** serialized into **5 frozen JSON files** plus `MANIFEST.json` for SHA-256 integrity tracking. All datasets are constructed exclusively from public literature, formal derivations, synthetic adversarial perturbations, or sanitized public model-card projections.

| File | Benchmark Task | Provenance / Basis | SHA-256 |
| --- | --- | --- | --- |
| `volmer_heyrovsky_tafel.json` | Volmer–Heyrovsky Tafel non-uniqueness & coverage OED | `FormalChem/chemlib` (Apache-2.0), `Chemlib.Electrochemistry.TafelIdentifiability.NonUniqueness` | ``be9bf963b747ab2544019b5d3d74e0f3266699353fecb02004f4df9872766bbd`` |
| `chemhyp_hallubench_v0_dev.json` | Adversarial hallucination injection (`dev` split, 60 cases) | Original synthetic benchmark (Apache-2.0) | ``14f8b684c213d249a58b5c000ce3aa7e9264bca98ca68940c2ae813256b864fb`` |
| `chemhyp_hallubench_v0_heldout.json` | Adversarial hallucination injection (`heldout` split, 60 cases) | Original synthetic benchmark (Apache-2.0) | ``5fcf82fadc0eed5a717eae4549feb110b0c5455889e372808612ad1f0e6de463`` |
| `co2rr_pulsed_public_benchmark.json` | Pulsed CO₂RR MEA public benchmark | Xu et al., *ACS Energy Lett.* 6, 809–815 (2021), DOI [`10.1021/acsenergylett.0c02401`](https://doi.org/10.1021/acsenergylett.0c02401); projection `co2rr_cu_faradaic_efficiency_audit` | ``f9f50870a919c736f89a13e5338ecb45d7077a416c518fc999093827045c031e`` |
| `thermal_meoh_public_benchmark.json` | Fixed-bed thermocatalytic CO₂-to-methanol public benchmark | *ACS Omega*, DOI [`10.1021/acsomega.5c11195`](https://doi.org/10.1021/acsomega.5c11195); projection `co2_hydrogenation_meoh_rwgs_equilibrium` | ``2668da297fefc24c35a0d9a4c289a163e400bf3e85350d52f511f7c33c7a36d7`` |

### 1. `volmer_heyrovsky_tafel.json`

Grounded in `Chemlib.Electrochemistry.TafelIdentifiability.NonUniqueness` from `FormalChem/chemlib` (Apache-2.0), this task tests mechanistic identifiability on two thermodynamically consistent Volmer–Heyrovsky parameter sets that are indistinguishable using steady-state current density, apparent transfer coefficient, and reaction order alone. It further evaluates OED discriminability when surface coverage $\theta$ is introduced as an observable across both low-noise and high-noise regimes, including the requirement to return an honest undecided verdict when measurement noise precludes statistically defensible separation.

### 2. `chemhyp_hallubench_v0_dev.json` & `chemhyp_hallubench_v0_heldout.json`

An original synthetic adversarial hallucination-injection benchmark (Apache-2.0) designed to stress-test verifier soundness and rejection specificity.

- **Strict Split Isolation**: `dev` and `heldout` have strictly zero case-ID overlap.
- **Balanced Paired Design**: Each split contains **30 adversarial perturbation cases** paired with **30 valid control cases** (60 cases per split; **120 cases total**).
- **Stratified Coverage (`5 × 3 × 2` pairs per split)**:
  - **5 physical/contract perturbation classes**:
    1. Elemental, charge, and active-site stoichiometry imbalance
    2. 7D SI dimensional mismatch
    3. Detailed-balance or thermodynamic-bound violation
    4. Model-card Kleene three-valued applicability-domain out-of-distribution (OOD) or exclusion-rule trigger
    5. Overfitting monotonicity or cross-condition consistency violation
  - **3 difficulty tiers**: mild, moderate, and subtle (2 paired cases per class-tier cell).

> **Frozen Held-Out Policy**: `chemhyp_hallubench_v0_heldout.json` is strictly reserved for frozen final evaluation. It **must not** be used for hyperparameter tuning, template engineering, prompt fitting, or heuristic design.

### 3. `co2rr_pulsed_public_benchmark.json`

Derived from the public pulsed $\text{CO}_2$ electroreduction ($\text{CO}_2\text{RR}$) membrane electrode assembly (MEA) study by Xu et al., *ACS Energy Lett.* 6, 809–815 (2021), DOI [`10.1021/acsenergylett.0c02401`](https://doi.org/10.1021/acsenergylett.0c02401), paired with the sanitized public model-card projection `co2rr_cu_faradaic_efficiency_audit`. All records carry `literature` or `simulated_benchmark` provenance only; no `lab_measured` data are included.

### 4. `thermal_meoh_public_benchmark.json`

Derived from the public fixed-bed thermocatalytic $\text{CO}_2$-to-methanol study in *ACS Omega*, DOI [`10.1021/acsomega.5c11195`](https://doi.org/10.1021/acsomega.5c11195), paired with the public thermodynamic equilibrium model-card projection `co2_hydrogenation_meoh_rwgs_equilibrium`.

---

## Independent Reference Checker (`independent_ref_checker.py`)

To guard against circular self-validation by the primary verifier, `independent_ref_checker.py` provides an independent cross-audit of physical validity rates using **only Python's standard library (`fractions.Fraction`)** for exact rational arithmetic. It independently verifies:

- Elemental, electric charge, and active-site conservation matrices
- 7D SI dimensional consistency
- Cyclic detailed-balance products
- Thermodynamic feasibility bounds

---

## Pre-Registered A/B/C Evaluation Protocol (`eval_protocol.py`)

`eval_protocol.py` defines the locked comparison protocol across generator routes **A**, **B**, and **C** to ensure controlled, repeatable benchmarking.

### Uniform Hard Budgets & Feedback Parity

| Parameter | Value | Notes |
| --- | --- | --- |
| `max_candidates` | `64` | Maximum candidate hypotheses generated per task |
| `max_rounds` | `3` | Maximum generate–verify refinement rounds |
| `max_cpu_s_per_task` | `120` | CPU wall-budget per task, excluding heavy Lean compilation |
| `seed` | `20261222` | Fixed deterministic random seed |
| Verifier feedback | Identical structured reason codes | Default setting across Routes A, B, and C |

### Reference Baselines

Every route is benchmarked against two fixed baselines:

1. **Unfiltered Random / Trivial Template Baseline**: Establishes the lower bound without formal verification filtering or structured refinement.
2. **Greedy Single-Point OED Baseline**: Contrasted against multi-mechanism normalized worst-pair effective separation:

$$D(e) = \min_{i < j} \max_{q \in Q} \frac{\max\left(0,\ \operatorname{gap}_{ij,q}(e) - 2\epsilon_q(e)\right)}{s_q}$$

where $i < j$ indexes distinct candidate mechanisms, $q \in Q$ indexes observables, $\operatorname{gap}_{ij,q}(e)$ is the predicted discrepancy between mechanisms $i$ and $j$ on observable $q$ under experimental design $e$, $\epsilon_q(e)$ is the measurement uncertainty bound, and $s_q$ is the observable normalization scale.

### Pre-Registered Primary Metrics & Decision Criteria

Evaluation follows a strict lexicographic hierarchy:

1. **Hard Soundness Gate**: `L1`/`L2` hard-constraint false acceptance rate must satisfy **`FAR == 0%`**. Any configuration violating this gate is disqualified regardless of downstream scores.
2. **Adversarial Detection (`heldout`)**: Recall on adversarial perturbations and false rejection rate (`FRR`) on paired valid controls.
3. **Formal Depth**: Non-trivial proof-obligation coverage.
4. **Experimental Discriminability**: Optimal design separation score $D(e^*)$.
5. **Compute Efficiency**: Mean CPU time per candidate.

**Root-Cause Stop Rule**: If a candidate route fails to outperform the reference baselines on the primary metrics, halt further iteration and diagnose the underlying root cause rather than tuning against `heldout`.

---

## Reproducing and Verifying the Suite

### 1. Deterministic Rebuild

Regenerate all frozen JSON benchmark artifacts and `MANIFEST.json` deterministically:

```bash
uv run python -B benchmarks/v3_bench/build_bench.py
```

### 2. Integrity & Self-Check Verification

Verify `MANIFEST.json` SHA-256 digests, strict zero ID overlap between `chemhyp_hallubench_v0_dev.json` and `chemhyp_hallubench_v0_heldout.json`, independent reference checker consistency, and self-checks for both reference baselines:

```bash
uv run python -B benchmarks/v3_bench/verify_bench.py
```

---

## Scope, Provenance, and License

- **Data Provenance (`lab_measured = 0`)**: Every artifact in `benchmarks/v3_bench/` originates from public literature, formal mathematical constructions, synthetic benchmarks, or offline public model-card projections. No proprietary or wet-lab measured datasets are included.
- **Experimental Disclaimer**: Passing this benchmark suite measures formal consistency, hallucination resistance, and model-based OED separation under stated assumptions. It does **not** replace signed-off physical wet-lab experimentation or domain-expert experimental validation.
- **License**: Suite scripts and original synthetic benchmarks are released under the **Apache License, Version 2.0 (`Apache-2.0`)**; external literature benchmark slices retain their upstream `source_license` status recorded in `MANIFEST.json`.
