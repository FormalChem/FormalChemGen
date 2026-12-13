# Governance

This document defines the open research governance model, cross-repository boundaries, review workflow, stability tiers, and contract-migration rules for **FormalChemGen**.

---

## 1. Ecosystem Three-Repository Boundary

FormalChemGen operates inside a strict three-repository ecosystem with zero overlap in ownership:

| Repository | Owned Scope | Explicit Non-Goals & Interface Boundary |
| --- | --- | --- |
| [**FormalChem**](https://github.com/FormalChem/FormalChem) (`v0.4` `ChemPaperLib` → `v0.5` `@FormalChem/chemlib`: `Chemlib` core + `ChemlibAlpha` incubation) | Pure Lean 4 mathematical chemistry foundations: 7D SI dimensional algebra, exact stoichiometry, surface coverage simplices, isotherms, kinetics, electrochemistry, reactor theory, thermodynamics, and compositional network formalisms (`PetriNet`, `PlaceInvariants`, `TInvariants`, `OpenNetworks`, `WiringDiagrams`, `SymmetricMonoidalNetworks`). | Zero Python, SMT, or numerical solver dependencies. Consumed strictly **read-only** by `FormalChemGen` via prebuilt `.olean` artifacts; `FormalChemGen` never invokes `lake` or writes into `FormalChem`. |
| **FormalChemGen** (this repository) | Upper-layer Python engine for immutable mechanism graphs, port-checked compositional mutation (`addition`, `substitution`, `crossover`), Z3 `QF_LRA` screening, Lean 4 dual-file certificate generation and kernel auditing, tamper-checked proof repair, pure-`Fraction` outward-rounded interval and Krawczyk solvers, competing-mechanism optimal experimental design (OED), and read-only empirical falsification overlays. | Does not host reusable upstream Lean chemistry libraries (those belong in `FormalChem`) and does not own raw experimental hardware control, safety compilation, or laboratory instrumentation pipelines (those belong in `FormalChemLab`). |
| **FormalChemLab** | Experimental data curation, empirical uncertainty characterization, contrapositive falsification campaigns, protocol safety compilation, and online laboratory safety guardrails. | Interoperates with `FormalChemGen` strictly through immutable `@1` JSON sidecar contracts (`mechanism_ref@1`, `parameter_interval@1`, `observable_observation@1`, `model_discrepancy_cert@1`, `discrimination_task@1`, `discrimination_result@1`) verified by canonical SHA-256 digests (`lab_canonical_sha256`), with zero runtime import coupling. |

Contributions that cross these boundaries must be routed to the owning repository rather than duplicated here.

---

## 2. Roles and Equal-Track Review

FormalChemGen recognizes three community roles:

- **Contributors:** Anyone submitting issues, RFCs, pull requests, mechanism families, benchmarks, or documentation improvements.
- **Independent Reviewers:** Community members or maintainers who did not author a change and evaluate it against the short-circuit checklists in [`review/rubrics/`](review/rubrics/README.md).
- **Maintainers:** Stewards responsible for repository health, release tagging, enforcing the trust boundaries in [`DECISION_MAKING.md`](DECISION_MAKING.md) and [`AI-POLICY.md`](AI-POLICY.md), and merging reviewed pull requests.

### Equal-Track Pull Request Workflow

Maintainers and external contributors—including workflows using AI assistance—follow the **exact same public pull request and independent review track**:

1. All substantive changes land through pull requests against the default branch with verifiable benchmark execution records.
2. Changes to certificate generators, auditors, physical models, interval arithmetic, or `@1` contracts require independent review using [`review/rubrics/`](review/rubrics/README.md).
3. Maintainers do not bypass review rubrics, axiom checks, or regression benchmarks.
4. AI-assisted contributions carry no special exemptions and no reduced evidentiary bar. A human contributor or maintainer remains accountable for every line submitted, and all four hard constraints of [`AI-POLICY.md`](AI-POLICY.md) apply without exception.

---

## 3. Module Stability Tiers

Repository components are classified into three stability tiers to clarify compatibility expectations:

### Tier A — Stable Core Contracts & Verifier Surface
- Immutable data contracts and canonical hashing (`formalchemgen/schema.py`: `MechanismGraph`, `Dimension7D`, `canonical_sha256`, `structural_sha256`).
- Lean 4 certificate verification and kernel axiom auditing (`formalchemgen/certificate.py`), including provenance checks, canonical statement regeneration, and `CollectAxioms` enforcement.
- Sandboxed proof-repair anti-tampering invariants (`formalchemgen/repair.py`).
- Exact rational interval primitives (`formalchemgen/intervals.py`).
- `FormalChemLab` `@1` contract validation and read-only falsification feedback (`formalchemgen/lab_bridge.py`).

Changes to Tier A interfaces require backward compatibility or an explicit versioned migration path approved under [`DECISION_MAKING.md`](DECISION_MAKING.md).

### Tier B — Verified Mechanism Families & Reference Benchmarks
- Mechanism model factories, 7-theorem Lean certificate templates, exact interval evaluators, numerical reference checks, and reproducible benchmarks for the five verified families:
  1. `her_surface` (`her_models.py`, `certificate.py`, `simulate.py`)
  2. `oer_surface` (`oer_models.py`, `cert_multidomain.py`, `sim_multidomain.py`)
  3. `catalytic_reactor` (`reactor_models.py`, `cert_multidomain.py`, `sim_multidomain.py`)
  4. `nh3_thermal` (`nh3_thermal_models.py`, `cert_nh3.py`, `krawczyk_interval.py`)
  5. `nh3_electro` (`nh3_electro_models.py`, `cert_nh3.py`, `krawczyk_interval.py`)

Promotion of a new mechanism family into Tier B requires passing all four adversarial rubrics in [`review/rubrics/`](review/rubrics/README.md) and adding deterministic regression coverage.

### Tier C — Experimental Domains & Forward-Looking Roadmaps
- Prototype mechanism families, exploratory OED campaigns, and forward-looking infrastructure tracked in [`roadmap/`](roadmap/README.md) (such as dual-root `Chemlib`/`ChemlibAlpha` migration preparation and monoidal diagram rewriting).
- Experimental code must remain strictly isolated from Tier A/B digests and must never weaken existing certificate checks or benchmark baselines.

---

## 4. Semantic Versioning & Breaking-Contract Migration

FormalChemGen follows **Semantic Versioning** (`MAJOR.MINOR.PATCH`) as declared in `pyproject.toml` and `formalchemgen/__init__.py`:

- **Patch releases (`0.x.Y`):** Bug fixes, tightened validation, documentation updates, and non-breaking compatibility improvements that preserve existing canonical digests and `@1` contract shapes.
- **Minor releases (`0.X.0`):** New verified mechanism families, new interval solvers, new backward-compatible sidecars, or explicitly versioned schema baseline upgrades.
- **Major releases (`X.0.0`):** Breaking API, contract, or digest-baseline changes.

### Contract & Digest Migration Principles

1. **No Silent Digest Drift:** Changes that alter `graph_sha256`, `spec_sha256`, `structural_sha256`, `certificate_manifest.json` provenance fields, or `input_digests` must be declared explicitly in release notes and accompanied by compatibility assertions.
2. **Versioned Sidecar Stability:** Existing `FormalChemLab` `@1` contracts are frozen at schema version `@1`. New required fields or incompatible enum semantics require either an additive, explicitly scoped sidecar (such as `formalchemgen.competing_mechanism_ensemble@1`) or a coordinated `@2` contract specification.
3. **Zero-Breakage Upstream Library Transitions:** Transitions in upstream Lean library layout (such as `ChemPaperLib` in `FormalChem` `v0.4` to `Chemlib` + `ChemlibAlpha` in `v0.5`) must keep existing `v0.4` manifests and statements byte-for-byte intact until a documented cutover release (see [`roadmap/chemlib-v05-migration.md`](roadmap/chemlib-v05-migration.md)).
4. **Honest Deprecation:** Deprecated aliases or legacy defaults (such as preserving `FormalChemGen@0.3.0` default `sibling_repo_ref` on `v0.3` families) remain supported through at least one minor release cycle with explicit migration guidance before removal.

---

## 5. Related Governance Documents

- [DECISION_MAKING.md](DECISION_MAKING.md) — Tiered approval rules and hard-boundary change controls.
- [AI-POLICY.md](AI-POLICY.md) — Mandatory constraints on AI-assisted discovery, verification, and empirical claims.
- [CONTRIBUTING.md](CONTRIBUTING.md) — Contributor workflow and pre-submission checklist.
- [review/rubrics/README.md](review/rubrics/README.md) — Short-circuit multi-angle adversarial review protocol.
- [roadmap/README.md](roadmap/README.md) — Thematic engineering roadmaps and proposal process.
