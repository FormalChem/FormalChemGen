# Monoidal Diagram Rewriting & Sparse Farkas Certificate Roadmap

- **Status:** `deferred` (intentionally deferred until upstream `FormalChem` `v0.5` `@FormalChem/chemlib` namespace stabilization to avoid concurrent tactic churn)
- **Target Scope:** Compositional mutation rewriting certificates (`Addition`, `Substitution`, `Crossover`) and kernel-checkable Lean 4 witnesses for Z3 linear-relaxation infeasibility.

---

## 1. Motivation & Current Baseline (`v0.4.1`)

In `FormalChemGen` `v0.4.1`, structural validity and compositional properties are verified at two complementary layers:

- **Python Graph Operators & Z3 Screen (`mutate.py`, `screen.py`):** `addition`, `substitution`, and `crossover` enforce port-signature matching, carrier consistency, 7D SI dimensional alignment, exact $E \cdot S = 0$ conservation, site-pool partitions, and Z3 `QF_LRA` feasibility before any Lean compilation occurs.
- **Per-Graph Lean 4 Certificates (`certificate.py`, `cert_multidomain.py`, `cert_nh3.py`):** Each accepted candidate receives 7 locked theorems proving stoichiometry balance, wire dimensional equality, kinetic positivity/bounds, surface `PetriNet` site conservation and cyclic realizability, OER `OpenNetworks.compose` stoichiometry recovery, and fixed CatalyticReactor `WiringDiagrams.eval_substitute` port reachability.

Two structural gaps remain open for future releases:
1. Mutation lineage (`Addition`, `Substitution`, `Crossover`) is currently verified *per output graph* rather than via a formal monoidal rewriting theorem connecting parent and child diagrams.
2. Candidates pruned by Z3 `QF_LRA` (`rejected_by_screen`) return an SMT status/counterexample without an independently auditable Lean 4 infeasibility certificate.

---

## 2. Track A — Monoidal Convex-Subdiagram Equivalence Rewriting Certificates

### 2.1 Upstream Foundation
Build read-only on `SymmetricMonoidalNetworks` (compiled in `FormalChem`) together with symmetric monoidal category (SMC) convex-subgraph rewriting tactics that operate purely inside the Lean 4 kernel.

### 2.2 Bitmask Wire Model & Zero-`native_decide` Discipline
- Represent finite wiring interfaces and port incidences using a compact **bitmask wire model** so wire disjointness, port connectivity, and convex subdiagram boundaries reduce to finite, kernel-decidable algebraic identities.
- **Hard Trust-Base Constraint:** All rewriting tactics and decision procedures must compile with **zero `native_decide`** and depend exclusively on the standard Lean axioms (`propext`, `Classical.choice`, `Quot.sound`). Kernel reduction (`decide` / structural reflection / algebraic normalization) is mandatory; bypassing the kernel via compiled evaluator trust is forbidden (see [`review/rubrics/01-certificate-soundness.md`](../review/rubrics/01-certificate-soundness.md)).

### 2.3 Target Mutation Rewrite Certificates
| Mutation Operator (`mutate.py`) | Planned Monoidal Rewrite Theorem | Structural Invariant Certified |
| --- | --- | --- |
| **`Addition`** | Parallel/branch tensor attachment over an open boundary interface | Parent subdiagram embeds faithfully inside the child diagram; added branch introduces no dangling or doubly driven inputs and preserves surface site-pool conservation. |
| **`Substitution`** | Operadic convex-subdiagram replacement (`WiringDiagrams.eval_substitute` / SMC substitution) | Replacing a convex box by an interface-equivalent subdiagram preserves outer port typing, reachability, and compositional semantics across the unchanged exterior. |
| **`Crossover`** | Two-parent convex-subdiagram splice along matched donor/recipient interfaces | Spliced child factors through well-typed convex subdiagrams of both parents and preserves combined stoichiometry and site-pool invariants (generalizing `VolmerHeyrovsky × LangmuirTafel → VT` and NH3 MvK branch crossover). |

---

## 3. Track B — Auditable Lean Certificates for Z3 Linear Infeasibility via Sparse Farkas Multipliers

### 3.1 Motivation
When `formalchemgen/screen.py` rejects a candidate via `CHECK_SCREEN_Z3_LINEAR_FEASIBILITY`, the solver proves that a system of exact rational linear inequalities $A x \le b$ (combining simplex bounds, calibrated parameter intervals, and stoichiometric flux constraints) has no rational solution. Recording only `"unsat"` places Z3 inside the negative-pruning trust boundary.

### 3.2 Sparse Farkas Witness Pipeline
1. **Unsat Core & Multiplier Extraction (Python / Z3):** On an `unsat` linear relaxation, extract the minimal infeasible subsystem and solve for a sparse nonnegative rational Farkas multiplier vector $y \ge 0$ (`fractions.Fraction`) satisfying $y^T A = 0$ and $y^T b < 0$ (or strict inequality variant for open bounds).
2. **Exact Rational Pre-Check:** Verify $y \ge 0$, $y^T A = 0$, and $y^T b < 0$ in pure `Fraction` arithmetic before emitting Lean source.
3. **Compact Lean 4 Witness Emission:** Generate a standalone, graph-fingerprinted Lean 4 infeasibility theorem combining only the nonzero support of $y$ (`linear_combination` / `linarith` / `norm_num`, zero `native_decide`, zero `sorry`, standard axioms only).
4. **Optional Integration:** Expose infeasibility certification as an opt-in audit artifact so fast discovery screening remains lightweight while high-assurance pruning runs can archive kernel-verified exclusion proofs.

---

## 4. Explicit Non-Goals & Sequencing

- **No Premature Lean Tactic Porting Before `v0.5` Freeze:** Track A Lean tactic code will not be landed until `FormalChem` `v0.5` stabilizes `Chemlib.Composition` / `SymmetricMonoidalNetworks` namespaces.
- **No Weakening of Existing 7-Theorem Certificates:** Rewrite and Farkas witnesses are strictly additive; they never replace or weaken `ElementBalanced`, 7D dimensional consistency, or kinetic domain theorems.
- **No Unaudited SMT Axioms:** Z3 remains strictly an untrusted oracle; every Lean witness must stand on its own under `CollectAxioms`.
