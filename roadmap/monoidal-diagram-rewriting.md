# Monoidal Diagram Rewriting & Sparse Farkas Certificate Roadmap

- **Status:** `deferred` (open for post-`v1.0.0` Tier 2 RFCs)
- **Target Scope:** Compositional mutation rewriting certificates (`seq`, `par`, `addition`, `substitution`, `crossover`) over `ComposedSystem` and kernel-checkable Lean 4 witnesses for Z3 `QF_LRA` infeasibility (`unsat_core`).

---

## 1. Motivation & Current Baseline (`v1.0.0`)

In `FormalChemGen` `v1.0.0`, structural validity and compositional properties are verified across two complementary layers:

- **Typed Composition & Z3 `QF_LRA` Screen (`compose.py`, `screen.py`):** `seed_system`, `seq`, `par`, `addition`, `substitution`, and `crossover` enforce exact 7D SI `Dimension7D` port typing, `quantity_kind`/`carrier` matching, non-empty `LinearBound` overlap, single-driver input wiring, optional exact integer $E \cdot S = 0$ stoichiometry and `simplex_pool` conservation, and Z3 `QF_LRA` feasibility with minimal `unsat_core` extraction (`smt.core.minimize = True`).
- **Per-System Compositional Lean `v4.36.0` Certificates (`lean_kernel.py`):** Each accepted `ComposedSystem` receives a `ProofBundle` combining Tier 1 structural obligations (`wire_<i>_dimensions` via `Foundations.Units`, optional `element_balanced` via `Foundations.Stoichiometry`, and multi-hop `BridgeLemma` monotonicity chains) plus optional Tier 2a/2b obligations (including `Composition.WiringDiagrams.eval_substitute` slot-substitution obligations exercised in `benchmarks/v1_cross_domain_discovery_benchmark.py`).

Two structural gaps remain open for post-`v1.0.0` releases:
1. Evolution lineage (`CompositionOp`: `seq`, `par`, `addition`, `substitution`, `crossover`) is currently verified *per output `ComposedSystem`* rather than via a generic parent-to-child monoidal rewriting theorem emitted automatically by `compose.py` / `lean_kernel.py`.
2. Candidates pruned by Z3 `QF_LRA` (`STATUS_SCREEN_REJECTED` with a minimal `ScreenReport.unsat_core`) return an SMT conflict core without an independently auditable Lean 4 infeasibility certificate.

---

## 2. Track A — Monoidal Convex-Subdiagram Equivalence Rewriting Certificates

### 2.1 Upstream Foundation
Build strictly read-only on `Chemlib.Composition.WiringDiagrams` and `Chemlib.Composition.SymmetricMonoidalNetworks` (compiled in `FormalChem/chemlib@v0.5.0`) together with symmetric monoidal category (SMC) convex-subgraph rewriting tactics that operate purely inside the Lean `v4.36.0` kernel.

### 2.2 Bitmask Wire Model & Zero-`native_decide` Discipline
- Represent finite wiring interfaces and port incidences using a compact **bitmask wire model** so wire disjointness, port connectivity, and convex subdiagram boundaries reduce to finite, kernel-decidable algebraic identities.
- **Hard Trust-Base Constraint:** All rewriting obligations must be representable in the frozen `LeanTerm` AST (or an RFC-approved Tier 3 extension) and compile with **zero `native_decide`**, passing `check_proof_source_safety`, `lint_proof_lean` (0 warnings), and `CollectAxioms` restricted strictly to `{propext, Classical.choice, Quot.sound}` (see [`review/rubrics/01-certificate-soundness.md`](../review/rubrics/01-certificate-soundness.md)).

### 2.3 Target Operator Rewrite Certificates
| Operator (`compose.py`) | Planned Monoidal Rewrite Obligation | Structural Invariant Certified |
| --- | --- | --- |
| **`seq` / `par`** | Sequential & tensor diagram composition | Outer boundary ports and internal wire incidence factor faithfully through the component diagrams without dangling or dual-driven inputs. |
| **`addition`** | Branch attachment over an open boundary interface | Parent subdiagram embeds faithfully inside the child `ComposedSystem` while preserving existing wire typing and conservation invariants. |
| **`substitution`** | General operadic convex-subdiagram replacement (`WiringDiagrams.eval_substitute`) | Replacing any compatible node (or convex subdiagram) preserves outer port typing, reachability, and compositional semantics across the unchanged exterior, generalizing the slot-substitution obligation in `benchmarks/v1_cross_domain_discovery_benchmark.py`. |
| **`crossover`** | Two-parent convex-subdiagram splice along matched port signatures | Spliced child factors through well-typed convex subdiagrams of both parents and preserves combined port typing and conservation laws. |

---

## 3. Track B — Auditable Lean Certificates for Z3 Linear Infeasibility via Sparse Farkas Multipliers

### 3.1 Motivation
When `formalchemgen/screen.py:screen_system` rejects a candidate via `CHECK_SCREEN_Z3_LINEAR_FEASIBILITY`, Z3 proves that a system of exact rational linear inequalities $A x \le b$ (combining port bounds, wire equalities, parameter/calibration bounds, and `affine_le`/`affine_eq`/`simplex_pool` constraints) has no rational solution and returns a minimal `unsat_core`. Recording only `"unsat"` places Z3 inside the negative-pruning trust boundary.

### 3.2 Sparse Farkas Witness Pipeline
1. **Minimal Core & Multiplier Extraction (Python / Z3):** Given `ScreenReport.unsat_core`, solve for a sparse nonnegative rational Farkas multiplier vector $y \ge 0$ (`fractions.Fraction`) supported on the minimal core such that $y^T A = 0$ and $y^T b < 0$ (or the strict-inequality Motzkin transposition variant for strict bounds).
2. **Exact Rational Pre-Check:** Verify $y \ge 0$, $y^T A = 0$, and $y^T b < 0$ in pure `Fraction` arithmetic before emitting Lean source.
3. **Compact Lean 4 Witness Emission:** Generate a standalone, `system_sha256`-fingerprinted `ProofBundle` infeasibility obligation combining only the nonzero support of $y$ (`linear_combination` / `linarith` / `norm_num`, zero `native_decide`, zero `sorry`, standard axioms only).
4. **Opt-In Audit Artifact:** Expose infeasibility certification as an optional flag so fast multi-generation discovery screening stays lightweight while high-assurance pruning runs can archive kernel-verified exclusion proofs.

---

## 4. Explicit Non-Goals & Sequencing

- **No Weakening of Tier 1 Structural Certificates:** Rewrite and Farkas witnesses are strictly additive `ProofObligation` entries; they never replace or weaken `wire_<i>_dimensions`, `element_balanced`, or `BridgeLemma` proofs.
- **No Unaudited SMT Axioms:** Z3 remains strictly an untrusted oracle; every Lean witness must pass `verify_certificate` and `lint_proof_lean` independently under `CollectAxioms`.
- **No Domain-Specific Branching:** Both tracks must remain 100% domain-agnostic across arbitrary `ComposedSystem` topologies.
