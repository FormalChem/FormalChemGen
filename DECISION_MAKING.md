# Decision Making

This document specifies how technical, architectural, and trust-boundary decisions are proposed, reviewed, and approved in **FormalChemGen**. It complements [GOVERNANCE.md](GOVERNANCE.md) and enforces the verification integrity rules in [AI-POLICY.md](AI-POLICY.md).

---

## 1. Decision Tiers

Every change to FormalChemGen falls into one of three decision tiers according to its impact on formal soundness, physical assumptions, and external contracts.

### Tier 1 — Routine Maintenance & Defect Fixes
**Scope:**
- Documentation improvements, example clarifications, and benchmark hygiene fixes.
- Non-semantic refactoring that preserves all canonical digests (`graph_sha256`, `spec_sha256`, `structural_sha256`), Lean `Statement` bytes, `certificate_manifest.json` fields, and `FormalChemLab` `@1` schemas.
- Bug fixes with clear root cause and deterministic reproduction.

**Approval Requirements:**
- Public pull request with clear problem description and observed benchmark results.
- Passing checks on all affected benchmark suites.
- Review by at least one maintainer or independent reviewer.

### Tier 2 — Architecture & Feature Proposals (RFC)
**Scope:**
- Adding a new chemical mechanism family or expanding an existing family's kinetic model space.
- Introducing new screening passes, rational interval solvers, OED criteria, or diagram/simulation backends.
- Adding forward-looking compatibility layers (such as dual-root Lean backend resolution) or new thematic roadmaps under [`roadmap/`](roadmap/README.md).
- Adding new `FormalChemGen`-namespaced sidecar artifacts without altering core `FormalChemLab` `@1` contracts.

**Approval Requirements:**
- Public design issue or RFC pull request documenting:
  1. Chemical and mathematical scope, including explicit non-goals and proxy boundaries.
  2. Declared multiscale assumptions (`scale_layer`, `AssumedConstraint`, `CalibratedParameterSpec`).
  3. Verification plan across Z3 screening, Lean 4 certificate theorems, pure-`Fraction` interval enclosures, and independent numerical checks.
  4. Backward-compatibility assessment for existing canonical digests and benchmarks.
- Independent review against all applicable checklists in [`review/rubrics/`](review/rubrics/README.md) with zero unresolved P0 findings.
- Maintainer sign-off after public discussion.

### Tier 3 — Hard-Boundary & Trust-Base Changes (No Silent Edits)
**Scope:** Any change touching FormalChemGen's trusted computing base, scientific claims, or frozen external contracts:
1. **Locked Lean Statements & Required Theorems:** Modifying generated `Statement` propositions, `required_theorems_for_mechanism`, or canonical statement regeneration logic.
2. **Physical Assumptions & Parameter Domains:** Altering `ModelAssumptions` / `AssumedConstraint` definitions (`H0_*`–`H7_*`), conservation/stoichiometry matrices, Wegscheider balance enforcement, or admissible parameter bounds.
3. **External `@1` Contracts & Canonical Digests:** Changing `FormalChemLab` `@1` field definitions, enum semantics, `lab_canonical_sha256` serialization, or `MechanismGraph` digest baselines.
4. **Toolchain, Library Provenance & Axiom Whitelist:** Changing the pinned Lean toolchain (`v4.36.0`), upstream `.olean` provenance checks (including `ChemlibAlpha.olean` SHA-256 anchoring), or the accepted Lean axiom profile (`standard_only`: `propext`, `Classical.choice`, `Quot.sound`).

**Approval Requirements:**
- **Zero silent edits:** Tier 3 changes may never be bundled silently inside refactoring, proof-repair, or documentation pull requests.
- Explicit written justification stating what boundary changed, why the prior boundary was insufficient, and which digests, certificates, or downstream consumers are affected.
- Full short-circuit adversarial audit across **all four rubrics** in [`review/rubrics/`](review/rubrics/README.md) by an independent reviewer who did not author the change.
- Explicit maintainer approval and versioned migration notes (including updated regression fixtures where digests intentionally transition).

---

## 2. Enforcement of `AI-POLICY.md` Hard Constraints

Human maintainers, external contributors, and AI-assisted workflows are equally bound by the four non-negotiable constraints of [AI-POLICY.md](AI-POLICY.md):

| `AI-POLICY.md` Constraint | Operational Decision Rule |
| --- | --- |
| **1. Immutable Statements & Assumptions** | Proof-repair strategies (`repair.py`) and proof-authoring PRs may modify only proof scripts or private helper lemmas. Altering locked definitions, `ModelAssumptions`, or theorem statements is strictly a **Tier 3** change requiring a newly hashed verification target. |
| **2. Tamper-Proof Verifier & Test Records** | No human contributor, automated repair loop, or orchestration workflow may edit, suppress, or fabricate Lean kernel exit codes, `CollectAxioms` outputs, interval solver statuses, or benchmark results. Unexecuted checks must be reported explicitly as `not_run`. |
| **3. Zero `sorry` & Standard Axioms** | Every accepted Lean certificate must compile with zero `sorry`, zero `native_decide`, zero local `axiom`/`opaque` declarations, and depend exclusively on `propext`, `Classical.choice`, and `Quot.sound` (unless a future Tier 3 decision explicitly authorizes audited `ChemPaperLib/Megatheorems/` under a distinct `axiom_profile`). |
| **4. Proof ≠ Empirical Truth** | Lean certificates establish logical consistency with declared assumptions only. Empirical consistency and falsification verdicts are recorded strictly in read-only `EmpiricalDiscoveryOverlay` and `model_discrepancy_cert@1` artifacts (`certificates_untouched=True`), never by mutating Lean certificates, and statistical coverage intervals (`inconsistent_at_coverage`) are never promoted to hard-bound falsification (`falsified_hard_bound`). |

---

## 3. Review Outcomes, Short-Circuit Blocking & Conflict Resolution

1. **Short-Circuit P0 Blocking:** Under [`review/rubrics/README.md`](review/rubrics/README.md), any single verified P0 finding immediately blocks merge. Work does not proceed on the basis of partial benchmark passes or informal waivers.
2. **Evidence Over Authority:** Technical disagreements are resolved in public issues or pull requests on the strength of mathematical counterexamples, Lean kernel diagnostics, exact rational arithmetic checks, or reproducible benchmark evidence—not contributor seniority.
3. **Explicit Deferral:** When an upstream dependency (such as `FormalChem` `v0.5` namespace freeze) or experimental dataset is not yet finalized, the decision is recorded as deferred in the corresponding document under [`roadmap/`](roadmap/README.md) rather than introducing speculative workarounds into stable core modules.
4. **Auditability:** Approved Tier 2 and Tier 3 decisions remain permanently linked to their pull request history, review findings, and reproducible verification commands.
