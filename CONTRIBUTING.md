# Contributing to FormalChemGen

Thank you for your interest in **FormalChemGen**!

## 1. Repository Scope & Boundaries

FormalChemGen maintains a strict zero-overlap separation across the three FormalChem repositories (see [GOVERNANCE.md](GOVERNANCE.md)):

- **Pure Lean 4 chemical foundations** (reusable definitions, theorems, and `Composition` morphisms) belong in [FormalChem/FormalChem](https://github.com/FormalChem/FormalChem).
- **Python mechanism composition, mutation, Z3 screening, Lean certificate generation/auditing, proof repair, pure-`Fraction` interval & Krawczyk solvers, string diagrams, benchmarks, and `FormalChemLab` `@1` bridge adapters** belong here in **FormalChemGen**.
- **Laboratory experimental curation, protocol safety compilation, and online safety guardrails** belong in **FormalChemLab**, communicating strictly via immutable `@1` JSON sidecars.

## 2. Pull Request & Decision Process

Maintainers, external contributors, and AI-assisted workflows all follow the same public PR and independent review track defined in [GOVERNANCE.md](GOVERNANCE.md) and [DECISION_MAKING.md](DECISION_MAKING.md):

1. Check [roadmap/README.md](roadmap/README.md) before starting major features or cross-repository changes; Tier 2 (architecture/feature) and Tier 3 (locked `Statement`/`ModelAssumptions`/`@1` contract/axiom-whitelist) changes require explicit RFC discussion and independent sign-off per [DECISION_MAKING.md](DECISION_MAKING.md).
2. Ensure all contributions strictly comply with [AI-POLICY.md](AI-POLICY.md) (immutable statements & assumptions, tamper-proof verifier records, zero `sorry` / `native_decide` + standard axioms only, and proof $\neq$ empirical truth).
3. Run the relevant benchmark suites (`benchmarks/connection_screen.py`, `benchmarks/mutation_benchmark.py`, `benchmarks/v02_multidomain_benchmark.py`, `benchmarks/v03_composition_lab_benchmark.py`, `benchmarks/v04_nh3_core_check.py`, `benchmarks/v04_nh3_synthesis_benchmark.py`) and report both executed commands and any `not_run` checks honestly in your PR description.

## 3. Adversarial Review Rubrics (Pre-Submission Checklist)

Before requesting review, self-check your PR against the short-circuit review protocol in [review/rubrics/README.md](review/rubrics/README.md):

- [01 — Certificate Soundness & Provenance](review/rubrics/01-certificate-soundness.md)
- [02 — Physical, Stoichiometric & Kinetic Fidelity](review/rubrics/02-physical-kinetic-fidelity.md)
- [03 — Exact Rational Intervals, Discrepancy & Empirical Verdicts](review/rubrics/03-interval-and-discrepancy.md)
- [04 — Public Hygiene, Provenance & Reproducibility](review/rubrics/04-public-hygiene-and-reproducibility.md)

Any verified P0 finding short-circuits review and blocks merge until resolved.

## License

All contributions are licensed under the **Apache License 2.0** (see [LICENSE](LICENSE)).
