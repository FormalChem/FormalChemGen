# Thematic Roadmaps

This directory hosts the public, thematic engineering roadmaps for **FormalChemGen**. Each roadmap scopes a multi-release capability, records its upstream and cross-repository dependencies, and states concrete acceptance criteria before implementation enters stable core modules.

---

## Roadmap Index

| Track | Document | Status | Primary Scope |
| --- | --- | --- | --- |
| **v2.0.0 Evidence-Gated Set-Membership** | [architecture_v2.0.md](../docs/architecture_v2.0.md) | `completed` | Released `v2.0.0`: single-system exact rational SIVIA with condition auditing, discrepancy-propagated robust optimization (`uncoupled` and native same-θ `paired` dominance), discriminating OED, four-stage evidence qualification, cross-domain Li-NRR / pulsed CO₂RR / fixed-bed thermal methanol cases, Lean `v4.36.0` certification, declarative JSON/CSV onboarding with `minimal`, `electrochem` and `thermal_meoh` templates, `--skip-lean` exploratory mode, and offline interactive HTML/Markdown reports. |
| **Upstream Lean Library Migration** | [chemlib-v05-migration.md](chemlib-v05-migration.md) | `completed` | Completed in `v1.0.0`: zero-`lake` discovery of all **136 compiled `FormalChem/chemlib@v0.5.0` modules**, three-layout detection (standalone `chemlib`, split-repo `.lake/packages/chemlib`, legacy `v0.4` `ChemPaperLib`), per-module `.olean` SHA-256 anchoring, 0-warning `mathlibStandardSet` `Proof.lean` linting, and complete retirement of the 6 legacy `ChemPaperLib.*` reference strings (archived intact at tag `v0.5.0`). |
| **Monoidal Rewriting & Farkas Proofs** | [monoidal-diagram-rewriting.md](monoidal-diagram-rewriting.md) | `deferred` | Convex-subdiagram equivalence rewriting certificates for `seq`/`par`/`addition`/`substitution`/`crossover` over `Chemlib.Composition.SymmetricMonoidalNetworks` (bitmask wire model, zero `native_decide`) and sparse Farkas Lean witnesses for Z3 `QF_LRA` minimal `unsat_core` exclusions. |
| **Multiscale OED & Lab Integration** | [multiscale-oed-bridge.md](multiscale-oed-bridge.md) | `in-progress` | Next-phase tracks building on `v2.0.0` sidecars: live integration with `FormalChemLab` Modules 2–5 over `system_ref@2` + `@1` sidecars, expanded interval/Krawczyk evaluator backends, and declarative catalog growth across additional `chemlib` chemical domains. |

---

## Status Legend

| Status | Meaning |
| --- | --- |
| `planned` | Scoped and aligned with ecosystem architecture; design details are settled at high level, awaiting implementation PRs. |
| `in-progress` | Active preparatory or implementation work is underway in tracked PRs while preserving backward compatibility. |
| `blocked-upstream` | Waiting on a concrete upstream interface freeze in `FormalChem/chemlib`, `FormalChem/FormalChem`, or `FormalChemLab`. |
| `deferred` | Intentionally postponed to avoid concurrent churn or prioritize core milestones; documented here so assumptions and non-goals stay explicit. |
| `completed` | Landed, verified against [`review/rubrics/`](../review/rubrics/README.md), and reflected in top-level documentation and benchmarks. |

---

## Public Proposal Process

Proposing a new roadmap track or substantially revising an existing one follows the **Tier 2 (RFC)** process in [DECISION_MAKING.md](../DECISION_MAKING.md):

1. **Verify Repository Ownership:** Confirm that the proposed work belongs in `FormalChemGen` rather than `FormalChem/chemlib` (core Lean 4 chemistry library), `FormalChem/FormalChem` (Lean 4 paper suite), or `FormalChemLab` (experimental hardware/safety execution), per [GOVERNANCE.md](../GOVERNANCE.md).
2. **Open a Discussion or RFC PR:** Draft a concise roadmap document under `roadmap/` stating:
   - Motivation and explicit non-goals.
   - Upstream module dependencies and trust-base impact (flagging any **Tier 3** changes to statements, AST nodes, `system_ref@2` / `@1` contracts, provenance hashes, or axiom profiles).
   - Measurable acceptance criteria and benchmark plan.
3. **Adversarial Review:** Review the proposal against the applicable checklists in [`review/rubrics/`](../review/rubrics/README.md) before writing implementation code that touches stable core modules.
4. **Update the Index:** Once merged, add or update the track entry in the table above.
