# FormalChemGen

**FormalChemGen** is the companion compositional discovery, mutation, and simulation-verification engine built on top of [**FormalChem / ChemPaperLib**](https://github.com/FormalChem/FormalChem).

> **Status (`v0.0` — Architecture & Specification):** This initial release establishes the public repository structure, verification boundaries, and integration roadmap with `FormalChem`. Core Python orchestration, typed port screening, mutation operators, and simulation-feedback modules will land in upcoming releases once Milestone 1 of `ChemPaperLib` is frozen.

---

## Motivation & Architecture

While [**FormalChem**](https://github.com/FormalChem/FormalChem) remains a pure, kernel-verified **Lean 4** foundation for chemical theory (`ChemPaperLib`), scientific discovery in chemistry and catalysis also requires an upper-layer engine that can **compose verified mechanisms, propose structured mutations, screen dimensional/port compatibility, visualize string diagrams, and test predictions against numerical solvers and experiments**.

FormalChemGen builds on the compositional design paradigm introduced by [lamm-mit/FormalGen](https://github.com/lamm-mit/FormalGen) (*Marom & Buehler, arXiv:2611.41809*, Apache-2.0), specializing it to chemistry on top of `ChemPaperLib`'s typed conservation laws, stoichiometric subspaces, surface coverage simplices, and SI/chemical unit systems:

1. **Pure Proof Foundation Separation**: All core chemical theorems and `ChemPaperLib/Composition/` categorical morphisms (`StaticFamily`, stoichiometric/simplex-aware `DynMorC`) live in `FormalChem/FormalChem`. `FormalChemGen` consumes verified Lean 4 interfaces without polluting the Lean repository with Python/solver dependencies.
2. **Compose & Screen**: Assemble verified elementary mechanisms (adsorption isotherms, reaction networks, electrocatalytic steps, transport laws, thermodynamic relations) via typed physical ports, stoichiometric compatibility, and SMT/Z3 interface screening.
3. **Structured Mutation & Discovery**: Apply controlled diagram mutations—**Addition** (parallel branches), **Substitution** (port-preserving law replacement), and **Crossover** (cross-mechanism subgraph transfer)—while preserving verified parent invariants and rendering string diagrams.
4. **Immutable Verification & Fault-Injection Benchmarks**: Proof-repair agents may only edit proof terms and may never alter locked statements, assumptions, or verifier outputs; fault-injection benchmarks verify that checks reliably catch broken conservation laws, domain violations, or vacuous claims.
5. **Simulation & Experimental Feedback Loop**: Connect Lean-verified candidate mechanisms to microkinetic ODE solvers, computational chemistry / MLIP calculators, and automated experimental validation.

---

## Planned Layout

```text
FormalChemGen/
├── README.md
├── LICENSE                # Apache-2.0
├── AI-POLICY.md           # Immutable statement & verifier integrity rules
├── CONTRIBUTING.md
├── CITATION.cff
├── formalchemgen/         # Planned Python package (compose, screen, mutate, verify, simulate, diagram)
├── benchmarks/            # Fault-injection & port-screening benchmarks
├── examples/              # End-to-end chemistry & catalysis compositional design examples
└── docs/                  # Workflow, verification contract, and ChemPaperLib interop specs
```

---

## Related Repositories

- **Core Lean 4 Chemistry Foundation**: [FormalChem/FormalChem](https://github.com/FormalChem/FormalChem) (`ChemPaperLib`)
- **Inspiration & Reference (Apache-2.0)**: [lamm-mit/FormalGen](https://github.com/lamm-mit/FormalGen) (`arXiv:2611.41809`)

## License

Released under the **Apache License 2.0** (see [LICENSE](LICENSE)).
