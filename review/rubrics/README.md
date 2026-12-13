# Short-Circuit Adversarial Review Rubrics

This directory defines the **short-circuit, multi-angle adversarial review protocol** for **FormalChemGen**. Every substantive pull request—whether authored by maintainers, external contributors, or AI-assisted workflows—is evaluated independently against the applicable rubrics below.

---

## 1. Rubric Index

| # | Rubric | Primary Risk Surface |
| --- | --- | --- |
| **01** | [01-certificate-soundness.md](01-certificate-soundness.md) | Lean `v4.36.0` soundness: zero `sorry`, zero `native_decide`, standard axioms only, `Statement` canonical hash lock, graph-driven anti-vacuity, `weak.linter.mathlibStandardSet` zero warnings on generated `Proof.lean`, and `ChemlibAlpha.olean` SHA-256 anchoring. |
| **02** | [02-physical-kinetic-fidelity.md](02-physical-kinetic-fidelity.md) | Physical and kinetic validity: exact $E \cdot S = 0$ conservation, 7D SI dimensions, Wegscheider thermodynamic balance, `H0_surface_projection_reservoir` disclosure, and honest NH3/OER/Reactor proxy boundaries. |
| **03** | [03-interval-and-discrepancy.md](03-interval-and-discrepancy.md) | Certified interval and empirical boundaries: pure-`Fraction` outward rounding, OER Wegscheider manifold closure, NH3 Krawczyk uniqueness, explicit $\delta$ width decomposition, `python_interval` prohibition on `verified`, statistical coverage vs. hard-bound falsification, and read-only overlays. |
| **04** | [04-public-hygiene-and-reproducibility.md](04-public-hygiene-and-reproducibility.md) | Public release integrity: byte-for-byte canonical JSON determinism, zero internal path/machine/privacy leakage, honest `simulated_benchmark` labeling, and strictly read-only upstream `FormalChem` usage. |

---

## 2. Severity Classification

| Severity | Meaning | Merge Action |
| --- | --- | --- |
| **P0 (Hard Blocker)** | Any violation of Lean soundness, statement/manifest lock integrity, physical conservation, exact rational outward rounding, epistemic verdict separation, or public privacy/read-only boundaries. | **Short-circuit reject.** Immediately blocks merge; PR must be returned for remediation and re-verified from scratch on affected rubrics. |
| **P1 (Material Risk)** | Missing edge-case rejection, incomplete assumption or proxy disclosure, missing negative/fault-injection coverage, unverified linter warnings, or incomplete provenance checks. | **Fix before merge.** Must be resolved (or explicitly tracked with maintainer sign-off if out of scope for a Tier 1 hotfix). |
| **P2 (Quality & Clarity)** | Non-blocking improvements to readability, documentation consistency, or structural simplification. | **Advisory.** Fix opportunistically or record for follow-up. |

---

## 3. Short-Circuit Review Protocol

1. **Independent Inspection:** Review directly from the actual diff, source files, generated `.lean` / JSON artifacts, and live command outputs—never from author summaries alone.
2. **Short-Circuit on First Verified P0:** As soon as a reviewer verifies a P0 violation with concrete file/line evidence or a failing reproduction, the review **short-circuits to Reject**. The reviewer may inspect remaining angles opportunistically to save a round trip, or mark uninspected angles explicitly as `not_run`, but no PR with an open P0 may be conditionally approved.
3. **Zero Hollow Assertions:** Every passing check must cite the concrete file, line range, or executed command that verified it. Never write "looks good" or mark an unexecuted check as passed.
4. **Mandatory Explicit `not_run` Accounting:** Any rubric item or benchmark that was not executed during review (e.g., due to short-circuiting or missing Lean environment) **must** be listed under `not_run` with the exact reason.

---

## 4. Required Review Report Template

```markdown
### Review Verdict
- Status: `APPROVE` | `CHANGES_REQUESTED (P0 SHORT-CIRCUIT)` | `CHANGES_REQUESTED (P1)`
- Rubrics Applied: `01`, `02`, `03`, `04` (list exact subset)

### Findings
- **[P0|P1|P2] `<rubric-id>:<check-id>`** — `<file>:<line>`
  - Evidence: `<exact code, command output, or counterexample>`
  - Required Fix: `<concrete acceptance condition>`

### Verified Checks
- `<check-id>`: `<exact command or file:line verified>`

### Not Run (`not_run`)
- `<check-id>`: `<reason not executed>`
```
