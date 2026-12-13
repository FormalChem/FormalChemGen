# Thematic Roadmaps

This directory hosts the public, thematic engineering roadmaps for **FormalChemGen**. Each roadmap scopes a multi-release capability, records its upstream and cross-repository dependencies, and states concrete acceptance criteria before implementation enters stable core modules.

---

## Active Roadmap Index

| Track | Document | Status | Primary Scope |
| --- | --- | --- | --- |
| **Upstream Lean Library Migration** | [chemlib-v05-migration.md](chemlib-v05-migration.md) | `phase-4-verified` | Zero-breakage cutover to published `FormalChem/chemlib@v0.5.0` (`18/18` logical modules confirmed in `Chemlib` core, zero `ChemlibAlpha` dependency), three-layout detection (standalone `chemlib`, split-repo `.lake/packages/chemlib`, `v0.4` `ChemPaperLib`), `CHEMLIB_ROOT` resolution, `mathlibStandardSet` linter readiness, and deferred Tier 3 reference-string migration. |
| **Monoidal Rewriting & Farkas Proofs** | [monoidal-diagram-rewriting.md](monoidal-diagram-rewriting.md) | `deferred` | Convex-subdiagram equivalence rewriting certificates for `Addition`/`Substitution`/`Crossover` over `SymmetricMonoidalNetworks` (bitmask wire model, zero `native_decide`) and sparse Farkas Lean witnesses for Z3 `QF_LRA` infeasibility. |
| **Multiscale OED & Lab Integration** | [multiscale-oed-bridge.md](multiscale-oed-bridge.md) | `planned` | End-to-end integration with `FormalChemLab` Modules 2–5, hardening of the NH3 synthesis falsification/OED suite, and onboarding of new catalytic and electrochemical mechanism families. |

---

## Status Legend

| Status | Meaning |
| --- | --- |
| `planned` | Scoped and aligned with ecosystem architecture; design details are settled at high level, awaiting implementation PRs. |
| `in-progress` | Active preparatory or implementation work is underway in tracked PRs while preserving backward compatibility. |
| `phase-4-verified` | Live upstream cutover and full benchmark verification are complete; only explicitly deferred Tier 3 follow-up items remain open. |
| `blocked-upstream` | Waiting on a concrete upstream interface freeze in `FormalChem` or `FormalChemLab`. |
| `deferred` | Intentionally postponed to avoid concurrent churn with upstream refactors; documented here so assumptions and non-goals stay explicit. |
| `completed` | Landed, verified against [`review/rubrics/`](../review/rubrics/README.md), and reflected in top-level documentation and benchmarks. |

---

## Public Proposal Process

Proposing a new roadmap track or substantially revising an existing one follows the **Tier 2 (RFC)** process in [DECISION_MAKING.md](../DECISION_MAKING.md):

1. **Verify Repository Ownership:** Confirm that the proposed work belongs in `FormalChemGen` rather than `FormalChem/chemlib` (core Lean 4 chemistry library), `FormalChem/FormalChem` (Lean 4 paper suite), or `FormalChemLab` (experimental hardware/safety execution), per [GOVERNANCE.md](../GOVERNANCE.md).
2. **Open a Discussion or RFC PR:** Draft a concise roadmap document under `roadmap/` stating:
   - Motivation and explicit non-goals.
   - Upstream module dependencies and trust-base impact (flagging any **Tier 3** changes to statements, assumptions, `@1` contracts, or axiom profiles).
   - Measurable acceptance criteria and benchmark plan.
3. **Adversarial Review:** Review the proposal against the applicable checklists in [`review/rubrics/`](../review/rubrics/README.md) before writing implementation code that touches stable core modules.
4. **Update the Index:** Once merged, add or update the track entry in the table above.
