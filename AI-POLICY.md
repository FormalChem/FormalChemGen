# AI-Assisted Discovery & Verification Policy

FormalChemGen enforces strict separation between **candidate generation**, **formal mathematical verification**, and **numerical/experimental validation**:

1. **Immutable Statements & Assumptions**: Automated proof-repair loops may modify proof scripts or add helper lemmas, but may **never** alter locked definitions, `ModelAssumptions`, or theorem statements. Changing a claim requires issuing a new hashed verification target.
2. **Tamper-Proof Verifier & Test Records**: Orchestration/supervisory agents may restart workflows or adjust prompts, but may **never** modify Lean kernel verification results, axiom audit outputs, or numerical simulation test results.
3. **Zero `sorry` & Standard Axioms**: Accepted Lean certificates must compile cleanly with zero `sorry` and depend only on standard Lean axioms (`propext`, `Classical.choice`, `Quot.sound`) plus explicitly audited `ChemPaperLib/Megatheorems/` where applicable.
4. **Proof ≠ Empirical Truth**: Formal verification establishes logical consistency with declared physical assumptions; numerical accuracy and physical validity always require independent simulation and experimental confirmation.
