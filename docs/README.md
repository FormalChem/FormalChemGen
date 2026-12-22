# FormalChemGen Documentation

This hub organizes the FormalChemGen `v3.0.0` documentation following the Diátaxis structure: tutorials for learning the workflow, worked examples for studying complete systems, and reference material for architecture, contracts, CLI commands, and verified benchmarks.

## Tutorials

- [Quickstart: Adding a Custom System](quickstart_custom_system.md) — start from a template (`minimal`, `electrochem`, or `thermal_meoh`), edit `model.json`, `observations.csv`, and `run_config.json`, run inversion, optimization, and OED with `formalchemgen run ... --skip-lean`, inspect the offline report, and move to full Lean `v4.36.0` certification. Covers formula safety, derived observables and recursive discrepancy propagation, Z3 screening versus `extra_min_bounds`, and the evidence-qualification verdict stages.

## Worked Examples

- [Worked Cases](worked_cases.md) — end-to-end results for the three bundled domains:
  - Li-NRR continuous-flow cell (Li et al., *Nature* 2024, `10.1038/s41586-024-07276-5`).
  - Pulsed CO₂RR MEA (Xu et al., *ACS Energy Lett.* 2021, `10.1021/acsenergylett.0c02401`).
  - Fixed-bed thermal CO₂-to-methanol, `CMA 400` (*ACS Omega*, `10.1021/acsomega.5c11195`).
  Each entry records DOIs, exact rational numbers, SIVIA pruning statistics, holdout intervals, safety rejections, dominance mode comparisons, external ceilings, Lean theorem counts, and `FormalChemLab` round-trips.

## Architecture & Contracts

- [Architecture Specification `v3.0.0`](architecture_v3.0.md) — primary architecture reference for the 57-module package (17 preserved `v2.0.0` modules + 40 `formalchemgen/v3/` modules, 5,725 lines; zero new third-party dependencies beyond `z3-solver>=5.0`), three complementary mechanism generators (`Route A`: `TemplateNetworkProposer`, `Route B`: `TypedGraphRewriteProposer`, `Route C`: `GuidedEditProposer` with offline deterministic `RuleGuidedRepairClient` requiring `seed_candidate`), L1–L4 multi-level formal verification over dual read-only `.olean` libraries (`chemlib` 215 + `FormalChem` 362 = 577 modules, 25 orphan `.olean` excluded, 0 collisions, `-j1` Lean `v4.36.0`, standard three axioms only), advisory-only multi-mechanism maximin OED (`advisory_only=true`, `can_auto_dispatch=false`, `requires_human_approval=true`), and `schemas/v3/` contracts (`hypothesis_candidate@1`, `domain_model_card@1`, `simulation_oracle_request@1`, `simulation_oracle_response@1`, `verification_verdict@1`, plus `canonical_vectors.json` byte-identical with `FormalChemLab`).
- [Roadmap Index](../roadmap/README.md) — completed and planned capability tracks, status legend, and the public RFC proposal process for new tracks.

## Verified `v3.0.0` Benchmarks (`benchmarks/v3_bench/`)

All `v3.0.0` benchmark suites run offline with `lab_measured=0` (no wet-lab runs and no online LLM API calls):

- **Frozen heldout (60 cases = 30 legal + 30 perturbations, 5 categories × 3 severities)**: L1+L2 achieves `FAR=0% (0/30)`, `FRR=0% (0/30)`, `30/30` perturbations blocked, and `0/60` disagreements against an independent reference checker.
- **Equal-budget A/B/C comparison**: symmetric de-novo 3-task panel (`her`, `co2rr_pulsed`, `thermal_meoh`) selects **Route A** (`3/3`, `4/4`, `4/4`; Route B `2/3`, `1/4`, `2/4`; Route C `0/3`, `0/4`, `0/4` without seeds); seeded public-probe control yields static routing (`her -> A`, `co2rr_pulsed -> C`, `thermal_meoh -> C`); dedicated seeded repair (`hallubench_repair`) demonstrates **Route C** repairing `4/4` perturbed cases within 4 slots (Routes A and B lack seed-repair APIs).
- **Multi-mechanism maximin OED**: `6/6` exact match (3-mechanism `greedy D=0` vs `maximin D=3/2`; CO₂RR `2473/52250`; MeOH `402364/13457375`).
- **Lean `4.36.0` `-j1` audit**: `5/6` stratified heldout cases verified (`fixture:heldout-04` conservation perturbation fails as expected) and `12/12` route first-pass candidates verified using only the standard three axioms.
- **Bilateral zero-coupling E2E (`run_bilateral_e2e.py`)**: both CO₂RR pulsed (`electrochem_cell`) and fixed-bed MeOH (`reactor_thermal`) pass all 6 stages via subprocess CLI calls to `FormalChemLab` (`cross_repo_python_imports=0`, `canonical_vectors_byte_identical=true`, `lab_measured=0`, `private_custody_verified=false`, byte-identical 8,574-byte reruns).

## Governance & Review

- [GOVERNANCE.md](../GOVERNANCE.md) — repository ownership boundaries, module stability tiers, and cross-repository rules.
- [DECISION_MAKING.md](../DECISION_MAKING.md) — Tier 1 / Tier 2 / Tier 3 decision controls and trust-base change rules.
- [CONTRIBUTING.md](../CONTRIBUTING.md) — contribution workflow and verification expectations.
- [AI-POLICY.md](../AI-POLICY.md) — untrusted LLM input isolation, immutable statements, and proof-versus-empirical-truth separation.
- [Review Rubrics](../review/rubrics/README.md) — short-circuit adversarial review checklists and severity classification.

## Reading Paths

| If you want to... | Start with | Then read |
| --- | --- | --- |
| Try FormalChemGen without writing code | [Quickstart](quickstart_custom_system.md) | [Worked Cases](worked_cases.md) |
| Understand the scientific evidence | [Worked Cases](worked_cases.md) | [Architecture `v3.0.0`](architecture_v3.0.md) |
| Inspect `v3.0.0` generators, L1–L4 gates, and `schemas/v3/` | [Architecture `v3.0.0`](architecture_v3.0.md) | [Architecture `v2.0.0`](architecture_v2.0.md) |
| Extend or audit the engine | [Architecture `v3.0.0`](architecture_v3.0.md) | [GOVERNANCE.md](../GOVERNANCE.md), [Review Rubrics](../review/rubrics/README.md) |
| Propose a new capability | [Roadmap Index](../roadmap/README.md) | [DECISION_MAKING.md](../DECISION_MAKING.md) |

## Command-Line Quick Reference

All seven `v2` commands are preserved alongside the `v3.0.0` additions:

| Command | Purpose |
| --- | --- |
| `formalchemgen init-project DIR --template {minimal,electrochem,thermal_meoh}` | Scaffold `model.json`, `observations.csv`, and `run_config.json` |
| `formalchemgen run DIR [--skip-lean] [--summary \| --json]` | Run a project, print a summary (or canonical JSON), and write `report.html` / `report.md` |
| `formalchemgen demo-nature2024` / `demo-co2rr2021` / `demo-meoh2025` | Run a bundled worked case; supports `--out`, `--skip-lean`, `--summary`, `--live-openalex` |
| `formalchemgen doctor` | Verify the pinned Lean `v4.36.0` toolchain, `dual_library` read-only `.olean` availability (`chemlib` 215 + `FormalChem` 362 = 577 modules), and digests |
| `formalchemgen validate-lab-contract PATH` | Validate an exported `FormalChemLab` JSON sidecar against its schema |
| `formalchemgen v3-verify` | Run the `v3.0.0` L1–L4 multi-level formal verification pipeline on candidate hypotheses and domain model cards |
| `formalchemgen v3-discover` | Run `v3.0.0` mechanism discovery across Route A, Route B, or seeded offline Route C with formal verification gating |
| `formalchemgen v3-oed` | Compute advisory-only multi-mechanism maximin OED recommendations (`can_auto_dispatch=false`, `requires_human_approval=true`) |

## Assets

- [assets/report_overview.png](assets/report_overview.png) — screenshot of the offline diagnostic report generated by `formalchemgen demo-meoh2025 --skip-lean`, embedded in the [README](../README.md) and [Worked Cases](worked_cases.md).

## Historical Architecture Archives (`v0.1`–`v2.0`)

The following design specifications are preserved as historical records for earlier release lines. They are superseded by [Architecture Specification `v3.0.0`](architecture_v3.0.md) and kept for provenance (with `v2.0.0` continuing to document the 17 preserved `v2` core modules and `@2` sidecar contracts).

| Version | Document | Scope |
| --- | --- | --- |
| `v0.1.0` | [architecture_v0.1.md](architecture_v0.1.md) | HER microkinetics architecture, Lean `v4.36.0` certificate security model, and `ChemPaperLib` interoperability |
| `v0.2.0` | [architecture_v0.2.md](architecture_v0.2.md) | Multi-domain mechanism families, sandboxed proof repair, and Pareto discovery pipeline |
| `v0.3.0` | [architecture_v0.3.md](architecture_v0.3.md) | Composition certificates, multiscale contract, exact rational intervals, and `FormalChemLab` `@1` bridge |
| `v1.0.0` | [architecture_v1.0.md](architecture_v1.0.md) | Open chemical IR, `chemlib@v0.5.0` discovery backend, compositional security kernel, and discovery loop |
| `v1.1.0` | [architecture_v1.1.md](architecture_v1.1.md) | Six-layer module graph, typed IR codecs, declarative morphism catalog, composition registry, and CLI facades |
| `v2.0.0` | [architecture_v2.0.md](architecture_v2.0.md) | Layered module inventory (5 acyclic layers, 17 modules), mathematical soundness invariants, four-stage evidence qualification, Lean `v4.36.0` certificate contract, and `FormalChemLab` JSON sidecar schemas (`system_ref@2`, `experiment_observation@2`, `discovery_feedback@2`, and `@1` contracts) |

Return to the [project README](../README.md).
