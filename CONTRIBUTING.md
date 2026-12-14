# Contributing to FormalChemGen

Thank you for your interest in **FormalChemGen**!

## 1. Repository Scope & Boundaries

FormalChemGen maintains a strict zero-overlap separation across the FormalChem ecosystem (see [GOVERNANCE.md](GOVERNANCE.md)):

- **Pure Lean 4 chemical foundations** (reusable definitions, theorems, and `Composition` modules) belong in [FormalChem/chemlib](https://github.com/FormalChem/chemlib), and paper-specific Lean formalizations belong in [FormalChem/FormalChem](https://github.com/FormalChem/FormalChem).
- **Open Python chemical IR, declarative morphism catalogs, typed composition & monotonicity bridges, Z3 `QF_LRA` screening, Lean `v4.36.0` compositional certificate synthesis/auditing, sandboxed proof repair, pure-`Fraction` & $n$-D Krawczyk interval solvers, wiring diagrams, budgeted multi-generation discovery, and `FormalChemLab` `system_ref@2` / `@1` bridge adapters** belong here in **FormalChemGen**.
- **Laboratory experimental curation, protocol safety compilation, and online safety guardrails** belong in **FormalChemLab**, communicating strictly via immutable JSON sidecars.

## 2. Pull Request & Decision Process

Maintainers, external contributors, and AI-assisted workflows all follow the same public PR and independent review track defined in [GOVERNANCE.md](GOVERNANCE.md) and [DECISION_MAKING.md](DECISION_MAKING.md):

1. Check [roadmap/README.md](roadmap/README.md) and [docs/architecture_v1.0.md](docs/architecture_v1.0.md) before starting major features or cross-repository changes; Tier 2 (architecture/feature) and Tier 3 (locked `Statement` / AST / `system_ref@2` / `@1` contract / provenance / axiom-profile) changes require explicit RFC discussion and independent sign-off per [DECISION_MAKING.md](DECISION_MAKING.md).
2. Ensure all contributions strictly comply with [AI-POLICY.md](AI-POLICY.md) (untrusted LLM input isolation, immutable statements with memory byte locks, lexical source guard, zero `sorry` / `native_decide`, standard three axioms only, and proof $\neq$ empirical truth).
3. Run the `v1.0.0` verification suite against a prebuilt `FormalChem/chemlib@v0.5.0` checkout (via `CHEMLIB_ROOT` or `--formalchem-root`) and report both executed commands and any `not_run` checks honestly in your PR description:
   - `python benchmarks/v1_kernel_security_benchmark.py`
   - `python benchmarks/v1_catalog_compose_screen_benchmark.py`
   - `python benchmarks/v1_lab_interval_benchmark.py`
   - `python benchmarks/v1_cross_domain_discovery_benchmark.py`
   - `python benchmarks/v1_llm_replay_benchmark.py`
   - `python examples/v1_open_discovery/run_v1_discovery.py --output-dir <TMP_DIR>`

## 3. Adversarial Review Rubrics (Pre-Submission Checklist)

Before requesting review, self-check your PR against the short-circuit review protocol in [review/rubrics/README.md](review/rubrics/README.md):

- [01 — Certificate Soundness, Lexical Guards & Provenance](review/rubrics/01-certificate-soundness.md)
- [02 — Physical, Dimensional & Compositional Fidelity](review/rubrics/02-physical-kinetic-fidelity.md)
- [03 — Exact Rational Intervals, Krawczyk & Empirical Verdicts](review/rubrics/03-interval-and-discrepancy.md)
- [04 — Public Hygiene, Provenance & Reproducibility](review/rubrics/04-public-hygiene-and-reproducibility.md)

Any verified P0 finding short-circuits review and blocks merge until resolved.

## License

All contributions are licensed under the **Apache License 2.0** (see [LICENSE](LICENSE)).
