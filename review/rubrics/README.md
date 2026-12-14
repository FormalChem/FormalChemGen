# Short-Circuit Adversarial Review Rubrics (`v1.0.0`)

This directory defines the **short-circuit, multi-angle adversarial review protocol** for **FormalChemGen `v1.0.0`**. Every substantive pull request—whether authored by maintainers, external contributors, or AI-assisted workflows—is evaluated independently against the applicable rubrics below.

---

## 1. Rubric Index

| # | Rubric | Primary Risk Surface (`v1.0.0`) |
| --- | --- | --- |
| **01** | [01-certificate-soundness.md](01-certificate-soundness.md) | Closed 11-node `LeanTerm` AST & identifier anti-injection, import reverse-check, lexical guard (`check_proof_source_safety`), per-module `.olean` SHA-256 anchoring, standard three axioms only, 0-warning `Proof.lean` linting, memory byte locks, and `not_proved` Pareto exclusion. |
| **02** | [02-physical-kinetic-fidelity.md](02-physical-kinetic-fidelity.md) | 7D SI `Dimension7D` port alignment, optional integer $E \cdot S = 0$ & `simplex_pool` conservation, declarative Z3 `QF_LRA` minimal unsat cores, honest `MonotoneEdgeSpec`/`BridgeLemma` domain/codomain checks, and anti-degeneration domain-branch-free discovery. |
| **03** | [03-interval-and-discrepancy.md](03-interval-and-discrepancy.md) | Pure-`Fraction` outward rounding & relative-scaled negative `exp`, general $n$-D `krawczyk.py` contraction & Neumann sensitivities, `system_ref@2` + historical `@1` verbatim rational digests, `python_interval` prohibition on `verified`, and read-only three-tier empirical overlays. |
| **04** | [04-public-hygiene-and-reproducibility.md](04-public-hygiene-and-reproducibility.md) | Canonical JSON & `PYTHONHASHSEED` determinism, cross-directory byte-identical demo CLI export, zero private/path/machine/agent leakage, strictly read-only `chemlib` usage with zero `lake` calls, and doc/CLI parity. |

---

## 2. Severity Classification

| Severity | Meaning | Merge Action |
| --- | --- | --- |
| **P0 (Hard Blocker)** | Any violation of Lean soundness, AST/lexical anti-injection, statement/manifest/per-module `.olean` hash locks, physical/dimensional conservation, pure-`Fraction` outward rounding, epistemic verdict separation, or public privacy/read-only boundaries. | **Short-circuit reject.** Immediately blocks merge; PR must be returned for remediation and re-verified from scratch on affected rubrics. |
| **P1 (Material Risk)** | Missing edge-case rejection, incomplete domain/codomain or proxy disclosure, missing negative/fault-injection coverage, unverified linter warnings, or incomplete provenance checks. | **Fix before merge.** Must be resolved (or explicitly tracked with maintainer sign-off if out of scope for a Tier 1 hotfix). |
| **P2 (Quality & Clarity)** | Non-blocking improvements to readability, documentation consistency, or structural simplification. | **Advisory.** Fix opportunistically or record for follow-up. |

---

## 3. Short-Circuit Review Protocol

1. **Independent Inspection:** Review directly from the actual diff, source files, generated `.lean` / JSON artifacts, and live execution of the five `benchmarks/v1_*.py` suites and `examples/v1_open_discovery/run_v1_discovery.py`—never from author summaries alone.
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
