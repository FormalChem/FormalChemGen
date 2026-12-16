# FormalChemGen

**FormalChemGen** is an open compositional engine for chemical systems: it composes typed chemical laws into executable systems, certifies them in Lean `v4.36.0`, evaluates them physically, composes new models from literature, simulates them against independently held targets, and searches a design space with verified-only Pareto ranking. It is built on [**FormalChem/chemlib (`v0.5.0`)**](https://github.com/FormalChem/chemlib) and keeps a strict zero-overlap boundary with `FormalChem/chemlib`, [**FormalChem/FormalChem**](https://github.com/FormalChem/FormalChem), and `FormalChemLab`.

> **Status (`v1.2.0` — Explicit Assumption Discharge & FormalChemLab v2 Bridge):** `v1.2.0` is a backward-compatible minor release over `v1.1.0`. The package spans **6 acyclic layers and 25 modules (7,858 lines)** with **254** lazy public exports, tightening epistemic boundaries across evaluation, composition, screening, and `FormalChemLab` handoff: non-constant missing ports now block physical evaluation unless explicitly opted in (with every fallback recorded); composition operators record `dropped_declarations` and preserve literature conditions in canonical digests; Z3 screening enforces declared constraint variables, compartment carrier syntax (`scalar@<compartment>`), and unified `node.port` bindings; `system_ref@2` exports bundle `assumption_discharge`, shared `material_ids`, `barrier_requirements`, and `claim_scope` (`partial_model_only` vs `candidate_for_lab_protocol_review`); and `ingest_discovery_feedback_v2` consumes `FormalChemLab`'s `discovery_feedback@2` including `incompatibility_evidence` with static `pair_id` replay. All `v1.0.0`/`v1.1.0` public names and baseline digests remain backward compatible.

---

## What `v1.2.0` Adds

- **No Silent Default Fallbacks (`physics_eval.py`):** `evaluate_system_physics` and `PhysicsEvaluator` default to `allow_default_ports=False`, returning `status="blocked"` with explicit `missing_inputs` when non-constant operating ports are absent. Explicit opt-in (`allow_default_ports=True`) records every substituted fallback in `default_fallbacks_used`.
- **Declaration-Loss Accounting & Bound Literature Conditions (`ir.py`, `compose.py`, `literature.py`):** `ComposedSystem` adds optional `dropped_declarations` and `literature_conditions` (omitted from canonical serialization when empty so historical digests are unchanged). `_subsystem`, `crossover`, `subgraph_crossover`, and `substitution` record dropped constraints, bounds, parameter values, species, and conditions without conflating explicit `param_updates` overrides with drops; `literature.py` binds verified conditions directly onto extracted systems.
- **Strict Port Binding & Compartment Barrier Screening (`screen.py`):** Rejects undeclared variables in linear constraints, rejects ambiguous `node.port` aliases, binds unique `node.port` parameter assignments to the same Z3 variable as port constraints, and validates `carrier` compartment tags (`^[a-z][a-z0-9_]*@[a-z][a-z0-9_.-]*$`) so multi-compartment `affine_le` barriers produce exact minimal `unsat_core` witnesses.
- **Scoped Lab Exports & `discovery_feedback@2` Ingestion (`lab_bridge.py`, `registry.py`):** `export_system_ref` and `export_registry_lab_sidecar` bundle `material_ids`, `compartments`, multi-term `barrier_requirements`, `assumption_discharge`, and `claim_scope` (forcing `partial_model_only` whenever defaults, dropped declarations, or unmodeled gaps are non-empty or Lean certification is not `certificate_verified`). `ingest_discovery_feedback_v2` validates and replays `FormalChemLab`'s `discovery_feedback@2` and `incompatibility_evidence` (`falsified_at_conditions`, `evidence_gap`, `not_checked` — never a boolean `verified_compatible`) keyed by `pair_id` without modifying mathematical certificates.

---

## What `v1.1.0` Added

- **Lossless IR Codecs (`ir.py`):** `system_to_dict` / `system_from_dict` and `bundle_to_dict` / `bundle_from_dict` round-trip `ComposedSystem` and `ProofBundle` through schema-tagged JSON envelopes with exact rational preservation, strict field-set equality, bounded nesting (64 levels, 10,000 entries per container, 65,536-byte strings), and rejection of floats or unknown `LeanTerm` nodes.
- **Directed Physical Evaluation (`physics_eval.py`):** 43 built-in kernels bound through catalog `semantics_ref` entries, evaluated once per node in topological order over a DAG, with SI-unit operating points, declared-bound checks, terminal-output indexing, and `ObjectiveSpec` / `parse_objective_spec` / `PhysicsEvaluator` ranking that drives discovery toward physical objectives rather than structure alone.
- **Subgraph Crossover (`compose.py`):** `subgraph_crossover` replaces a connected induced subgraph of a recipient with a connected subgraph of a donor, rewires boundaries by exact port compatibility (or explicit `SRC:OUT->DST:IN` pairs given in the parents' own node IDs), projects declarations across the cut, and rejects empty grafts.
- **Port-Superset Substitution (`catalog.py`):** `compatible_substitutions_for_system` matches only the ports a node actually uses, including every wire incident to the node under fan-out, so a richer law can replace a simpler one wherever the interface admits it.
- **Literature Composition (`literature.py`):** PDF and text ingestion (page-split for PDFs), evidence verification that each printed quote appears verbatim on its cited page, non-printed bases requiring explicit law/assumptions/applicability fields, and incremental re-verification of extracted systems inside the running process.
- **Simulation Trust Levels (`simulation.py`):** Judging criteria are frozen from the plan before any code runs, a second held-out design point defeats constant-response hardcoding, generated Python runs only under the macOS Seatbelt profile plus `RLIMIT_*` caps, and results carry explicit trust levels (`verified`, `resumed_rejudged`, `untrusted_process_only`, `tampered`) with publication restricted to `verified`.
- **Composition Registry (`registry.py`):** Screened, immutable entries with `flock`-guarded publication, case-insensitive name collision rejection, in-process certificate re-verification against a freshly rebuilt bundle, `replay_registry_certificate` as a trust anchor, and `export_registry_lab_sidecar` for `FormalChemLab`.
- **Bounded Supervision (`supervisor.py`):** `simulation_loop` re-composes only on a numerical mismatch, stops on repeated semantic feedback (a `WorkflowFeedback.progress_sha256` already seen), and treats model output as a routing hint — never as an action to execute.
- **One Workflow Facade (`workflow.py`, `cli.py`):** Every Python entry point is reachable from eight subcommands with a uniform `--json` machine mode, exit codes `0`/`1`/`2`, and no hidden defaults.

---

## Architecture & Ecosystem Layering

FormalChemGen maintains a strict zero-overlap separation across the FormalChem ecosystem (pinned to Lean `v4.36.0`; see [docs/architecture_v1.1.md](docs/architecture_v1.1.md), [GOVERNANCE.md](GOVERNANCE.md), [DECISION_MAKING.md](DECISION_MAKING.md)):

- **[`FormalChem/chemlib`](https://github.com/FormalChem/chemlib) (`v0.5.0`, Core Lean 4 Mathematical Chemistry Library):** Owns reusable, kernel-verified mathematical chemistry foundations across 16 subdomains (`≥136` compiled `.olean` modules in `Chemlib` core, plus optional `ChemlibAlpha` incubation) with zero Python, SMT, or numerical solver dependencies. Consumed strictly **read-only** without invoking `lake`.
- **[`FormalChem/FormalChem`](https://github.com/FormalChem/FormalChem) (Lean 4 Paper Suite & Legacy `v0.4` Baseline):** Hosts paper-specific Lean formalizations built on `chemlib` and the historical `v0.4` `ChemPaperLib` layout. Detected read-only through the split-repo and legacy layouts.
- **`FormalChemGen` (`v1.2.0`, Python Composition, Certification & Discovery Engine):** Composes, screens, certifies, evaluates, simulates, publishes, and searches typed chemical systems from declarative catalogs.
- **`FormalChemLab` (Experimental Data & Falsification Companion):** Interoperates strictly through immutable content-addressed JSON sidecars (`system_ref@2`, `discovery_feedback@2`, historical `mechanism_ref@1`, `parameter_interval@1`, `observable_observation@1`, `model_discrepancy_cert@1`, `discrimination_task@1`, `discrimination_result@1`) with zero runtime import coupling.

```text
Layer 5 — Workflow Facade, CLI & Supervision
  supervisor.py · workflow.py · cli.py · __main__.py · __init__.py
       │
Layer 4 — Discovery, Literature, Simulation & Registry
  discover.py (directed ranking) · literature.py (page-verified quotes)
  simulation.py (frozen criteria, held-out points, sandbox) · registry.py (flock, replay)
       │
Layer 3 — Kernel, Repair, Proposers, Labs & Physics
  lean_kernel.py · repair.py · backends.py · lab_bridge.py
  llm_clients.py (chat/responses/Anthropic + content-addressed cache) · physics_eval.py (43 kernels)
       │
Layer 2 — Catalog, Composition, Diagrams & Screening
  catalog.py (50 morphisms, 16 subdomains, 36 modules) · compose.py (subgraph_crossover)
  diagram.py · screen.py (Z3 QF_LRA)
       │
Layer 1 — Open Chemical IR
  ir.py (strict codecs, 11-node LeanTerm AST, WorkflowFeedback, QuoteVerifier)
       │
Layer 0 — Primitives & Read-Only Library Discovery
  canonical.py · units.py · intervals.py · krawczyk.py · lean_backend.py
```

Every internal dependency flows strictly downward across these six layers; the import graph is acyclic. Catalogue facts: **50 morphisms** (36 primary laws + 14 connectors and specializations) over **16 subdomains** and **36 compiled modules**, **17** chainable monotonicity edges, **36** `semantics_ref` bindings resolved against **43** built-in kernels.

---

## 5-Minute Getting Started & CLI Guide

### 1. Install

```bash
git clone https://github.com/FormalChem/FormalChemGen.git
cd FormalChemGen
python -m venv .venv
source .venv/bin/activate
pip install -e .
```

Optional extras: `pip install -e '.[cantera]'` adds Cantera so `doctor` can report it alongside the built-in solvers; Cantera is never required for certification or for the benchmarks.

Point the engine at a prebuilt `chemlib@v0.5.0` checkout (Lean `v4.36.0` toolchain via `elan`). Resolution order is `--formalchem-root`, then `CHEMLIB_ROOT`, then `FORMALCHEM_ROOT`, then an adjacent sibling checkout:

```bash
export CHEMLIB_ROOT=/path/to/chemlib
```

### 2. Check the environment

```bash
formalchemgen doctor
formalchemgen doctor --json
```

`doctor` probes each dependency independently and never aborts on the first failure: Python ≥ 3.11, the Lean toolchain, the `chemlib` module scan, `z3`, `scipy`, optional `cantera`, optional `pdftotext` (PDF literature), optional `/usr/bin/sandbox-exec` (macOS Seatbelt), and whether an LLM credential is visible. Only Python, Lean, `chemlib`, `z3`, and `scipy` are required.

### 3. Run the worked example (no API key)

`examples/v1_1_worked_example/run_worked_example.py` drives the complete path — literature composition, numeric feedback, registry publication, certified mutation, replay, Lab sidecar export, and diagram rendering — against a bundled text paper and a deterministic offline fixture:

```bash
python examples/v1_1_worked_example/run_worked_example.py --output-dir ./worked
python examples/v1_1_worked_example/run_worked_example.py --output-dir ./worked --json
python examples/v1_1_worked_example/run_worked_example.py --output-dir ./worked --formalchem-root /path/to/chemlib
```

Add `--llm` to swap the fixture for a configured online provider. Use a fresh output directory per run.

### 4. Discover toward a physical objective

Give discovery a measurable objective and an operating point; ranking then uses physical outputs instead of structural proxies:

```bash
cat > point.json <<'JSON'
{"film": 1e-21, "particle": 1e-12, "feed": 2}
JSON

formalchemgen discover \
  --seed series_uptake \
  --objective uptake:maximize \
  --objective complexity:minimize \
  --point point.json \
  --rounds 1 --max-candidates 2 \
  --registry ./registry \
  --out ./discovery
```

Objectives are `quantity:maximize`, `quantity:minimize`, `port:maximize`, `node.port:maximize`, or `node.port:target=<number>`; `uptake` and `complexity`/`coverage` may be combined freely. `--registry` publishes every certified Pareto entry as `discovered-<digest>`. Add `--llm --goal "..."` to let a model propose mutations; proposals are constrained to registered catalog morphisms and validated before any compilation.

### 5. Mutate or graft verified registry entries

Every certificate-verified entry published to a registry (for example `./worked/registry` from Step 3 or `./registry` from Step 4; inspect available names with `formalchemgen registry list --registry ./worked/registry`) can serve as a verified parent for single-parent mutation or two-parent subgraph grafting:

```bash
# Single-parent substitution on the entry published by Step 3 (./worked/registry)
formalchemgen mutate \
  --registry ./worked/registry \
  --parents finite \
  --op substitution \
  --node sink \
  --morphism smoluchowski \
  --out ./mutated

# Two-parent connected subgraph graft (replace <recipient> and <donor> with two verified registry names)
formalchemgen mutate \
  --registry ./registry \
  --parents <recipient> <donor> \
  --op subgraph_crossover \
  --nodes <node_a,node_b> \
  --donor-nodes <donor_a,donor_b> \
  --out ./graft
```

Add `--entry-wire SRC:OUT->DST:IN` / `--exit-wire SRC:OUT->DST:IN` to fix a boundary that is not uniquely determined by port compatibility, `--simulate` to judge the child numerically before publication, and `--publish-name <name>` to write a certified child back to the registry.

### 6. Compose from papers and simulate

```bash
export OPENAI_API_KEY=...        # or ANTHROPIC_API_KEY, or --provider anthropic explicitly
export FORMALCHEMGEN_LLM_MODEL=...   # optional override

cat > expected.json <<'JSON'
{"interface": 3, "uptake": 6}
JSON

formalchemgen compose \
  --papers examples/v1_1_worked_example/sample_transport_paper.txt \
  --goal "Model membrane and sphere uptake; connect diffusivity to film and particle branches through series conductance." \
  --rounds 3 \
  --simulate --expected expected.json --expected-source user_supplied \
  --registry ./registry --name finite \
  --out ./study
```

PDFs are accepted directly when `pdftotext` is on `PATH`; every printed quote is checked against its cited page. Online calls are cached under `--calls-dir` (default `<out>/calls`) as content-addressed receipts keyed by provider, model, stage, and prompt version; cached replay is deterministic and makes no network calls.

> **Keep the call cache private.** Receipts contain prompts and model completions, which include paper text and your goal statement. Do not commit `--calls-dir` contents to a public repository, and do not point it at a shared directory.

Without `--simulate`, `compose` stops after composition and certification. With `--simulate`, a numerical mismatch triggers at most `--rounds` re-compositions; repeated semantic feedback stops the loop instead of consuming the remaining budget.

### 7. Command reference

Installed as `formalchemgen` (or `python -m formalchemgen`). Every subcommand accepts `--json`; exit codes are `0` (ok), `1` (business failure, with an `error`/`stop_reason`), and `2` (argument or parse error).

| Command | Purpose | Principal flags |
| --- | --- | --- |
| `doctor` | Probe Lean, `chemlib`, numeric stack, optional tools and credentials | `--formalchem-root` |
| `catalog list` | List morphisms, optionally by subdomain | `--catalog`, `--domain` |
| `catalog show ID` | Inspect one morphism's ports, edges and obligations | `--catalog` |
| `discover` | Multi-generation discovery over seed morphisms | `--seed` (repeatable), `--domain`, `--goal`, `--objective` (repeatable), `--point`, `--rounds`, `--max-candidates`, `--max-lean-compiles`, `--publish-prefix`, `--llm`, `--provider`, `--model`, `--base-url`, `--calls-dir`, `--registry`, `--overwrite-registry`, `--skip-certificates` |
| `compose` | Compose a system from papers, optionally simulate and publish | `--papers`, `--goal`, `--rounds`, `--name` (`--publish-name`), `--simulate`, `--plan`, `--expected`, `--expected-source`, `--allow-untrusted-code`, `--allow-process-only`, `--rtol`, `--mesh-rtol`, `--timeout`, `--registry`, `--overwrite-registry`, `--provider`, `--model`, `--base-url`, `--calls-dir`, `--skip-certificates` |
| `mutate` | Mutate verified registry entries | `--parents`, `--op addition\|substitution\|crossover\|subgraph_crossover`, `--morphism`, `--node`, `--donor-node`, `--nodes`, `--donor-nodes`, `--entry-wire`, `--exit-wire`, `--wire`, `--simulate`, `--allow-untrusted-code`, `--allow-process-only`, `--publish-name`, `--registry` (required), `--overwrite-registry`, `--skip-certificates`, `--out` (required) |
| `simulate` | Judge a saved system against targets | `--system` (required), `--out` (required), `--plan`, `--expected`, `--expected-source`, `--allow-untrusted-code`, `--allow-process-only`, `--rtol`, `--mesh-rtol`, `--timeout`, `--llm`, `--provider`, `--model`, `--base-url`, `--calls-dir` |
| `draw` | Render deterministic SVG, DOT and canonical JSON diagrams | `--system` (required), `--out` (required) |
| `registry list` | List published entries | `--registry` (required) |
| `registry publish` | Publish a system and its certificate | `--registry`, `--name`, `--system`, `--cert-dir`, `--bundle`, `--allow-unverified`, `--overwrite`, `--formalchem-root` |
| `registry replay` | Recompile a stored certificate as a trust anchor | `--registry`, `--name`, `--formalchem-root` |
| `registry export-lab` | Export a `system_ref@2` sidecar for `FormalChemLab` | `--registry`, `--name`, `--out` (required) |

`discover`, `compose`, `mutate`, `simulate`, `draw`, and `registry export-lab` require `--out`; `discover`, `compose`, and `mutate` also accept `--formalchem-root` and `--catalog` (and `doctor`, `registry publish`, and `registry replay` accept `--formalchem-root`). All paths are ordinary filesystem paths; nothing is written outside `--out`, `--registry`, and the temporary directories used for Lean builds.

---

## Safety & Trust Levels

| Level | How it is reached | What it may authorize |
| --- | --- | --- |
| **Lean verified** | Certificate generated and audited in a fresh temporary directory; every declaration free of `sorry`, `axiom`, `opaque`; axioms within `{propext, Classical.choice, Quot.sound}`; 0 lint warnings | Registry publication; Pareto admission |
| **`not_proved`** | An obligation survives repair with `sorryAx` in its audit | Nothing; excluded from the verified front |
| **`verified` simulation** | Built-in runner, or generated Python under the Seatbelt profile with `RLIMIT_FSIZE`/`RLIMIT_CPU`/`RLIMIT_NOFILE` caps and a second held-out point | Publication alongside a verified certificate |
| **`resumed_rejudged`** | Cached results re-judged against a matching fingerprint and script digest | Reporting only; publication requires a fresh run |
| **`untrusted_process_only`** | Generated Python with `--allow-process-only` and no OS sandbox | Reporting only; publication is refused |
| **`tampered` / `verifier_tamper`** | Judge directory, results, or script changed mid-run | Nothing; the loop stops |

- **Frozen criteria.** Tolerances, readouts, and target keys are fixed from the plan before any generated code executes; stale `results.json` is invalidated first.
- **Provenance is explicit.** `--expected-source` is `user_supplied`, `model_formula` (targets computed from declared expressions at two points), or `reference_quote` (targets tied to page-verified paper quotes, stored in `judge/expected_provenance.json`).
- **No silent publication.** Registry entries require a `verified` certificate and, when a report is attached, a `verified` simulation; `--allow-unverified` records `cert_status: not_run` instead of implying verification.
- **No source self-modification.** The supervisor routes stages, records decisions in `supervisor/actions.json`, and never executes model-supplied instructions; re-composition goes back through the same typed pipeline.

---

## Verification Benchmarks

Six self-contained suites; each accepts `--formalchem-root <PATH>` and `--json`, prints its checkpoint list, and exits non-zero on the first failure. Together they report **91** checkpoints: **56** across the five `v1_*` suites and **35** in the `v1.1` end-to-end suite.

```bash
export CHEMLIB_ROOT=/path/to/chemlib

# 1. Certificate integrity, lexical guards, per-module .olean drift, symlink rejection, tactic repair
python benchmarks/v1_kernel_security_benchmark.py

# 2. ≥136-module discovery across three layouts, conflict rejection, catalog, composition, Z3 core, bridges
python benchmarks/v1_catalog_compose_screen_benchmark.py

# 3. Exact rational enclosures, 1D–3D Krawczyk with Neumann sensitivities, sidecars, OED, overlays
python benchmarks/v1_lab_interval_benchmark.py

# 4. Anti-degeneration discovery of six cross-domain topologies with Lean certification and SciPy checks
python benchmarks/v1_cross_domain_discovery_benchmark.py

# 5. Deterministic offline replay of proposers, repair, not_proved exclusion and statement tampering
python benchmarks/v1_llm_replay_benchmark.py

# 6. v1.1 end to end: codecs, LLM transports, page-verified quotes, sandbox, registry, directed discovery,
#    literature composition, supervisor rounds and every CLI subcommand
python benchmarks/v1_1_end_to_end_benchmark.py
```

Suites 1, 2, 4, 5, and 6 compile Lean certificates against the supplied library; suite 3 is pure Python arithmetic and runs without Lean.

---

## Repository Layout

```text
FormalChemGen/
├── README.md
├── LICENSE                                  # Apache-2.0
├── GOVERNANCE.md                            # Boundaries, stability tiers, release rules
├── DECISION_MAKING.md                       # Tiered approvals & AI-POLICY enforcement
├── AI-POLICY.md                             # Untrusted input isolation & verifier integrity
├── CONTRIBUTING.md                          # Contributor workflow & pre-submission checklist
├── CITATION.cff                             # v1.2.0 citation metadata
├── pyproject.toml                           # Python >=3.11 metadata (v1.2.0), extras: [cantera]
├── formalchemgen/                           # 6 layers, 25 modules (7,430 lines)
│   ├── __init__.py                          # PEP 562 lazy public exports (252 names)
│   ├── __main__.py                          # python -m formalchemgen
│   ├── canonical.py                         # Fraction coercion, Lean ident guard, canonical JSON/SHA-256
│   ├── units.py                             # 7D SI dimension algebra and Lean rendering
│   ├── intervals.py                         # Pure-Fraction RatInterval, Budget, sqrt/exp/log enclosures
│   ├── krawczyk.py                          # General n-D Krawczyk enclosures and Neumann sensitivities
│   ├── lean_backend.py                      # Read-only zero-lake .olean scanner with per-module SHA-256
│   ├── ir.py                                # Open IR, 11-node LeanTerm AST, strict codecs, feedback records
│   ├── catalog.py                           # Safe YAML loader, port indices, substitution matching
│   ├── catalogs/
│   │   └── chemlib_v05_core.yaml            # 50 morphisms, 16 subdomains, 36 modules, 17 chainable edges
│   ├── compose.py                           # seq, par, addition, substitution, crossover, subgraph_crossover
│   ├── diagram.py                           # Deterministic canonical JSON, DOT and pure-Python SVG
│   ├── screen.py                            # Typed ports, E·S = 0, simplex pools, Z3 QF_LRA core
│   ├── lean_kernel.py                       # Statement/proof rendering, lexical guard, audit and lint
│   ├── repair.py                            # Byte-locked repair sandbox, offline and LLM strategies
│   ├── backends.py                          # Rule- and model-based proposers, replay, registered evaluation
│   ├── lab_bridge.py                        # system_ref@2 validation, OED, read-only empirical overlays
│   ├── llm_clients.py                       # OpenAI chat/responses, Anthropic, content-addressed cache
│   ├── physics_eval.py                      # 43 built-in kernels, topological propagation, objectives
│   ├── discover.py                          # Multi-generation discovery and verified-only Pareto ranking
│   ├── literature.py                        # PDF/text ingestion, page-level quote verification, composition
│   ├── simulation.py                        # Frozen criteria, held-out points, sandboxed execution
│   ├── registry.py                          # flock-guarded publications, replay, Lab sidecar export
│   ├── supervisor.py                        # Bounded revision loop and supervised discovery
│   ├── workflow.py                          # Unified Python facade behind every subcommand
│   └── cli.py                               # argparse front end for the eight subcommands
├── benchmarks/
│   ├── v1_kernel_security_benchmark.py      # Certificate integrity, lexical guards, drift, repair
│   ├── v1_catalog_compose_screen_benchmark.py # ≥136-module scan, catalog, composition, Z3, bridges
│   ├── v1_lab_interval_benchmark.py         # Rational enclosures, Krawczyk, sidecars, OED, overlays
│   ├── v1_cross_domain_discovery_benchmark.py # Anti-degeneration discovery with Lean and SciPy checks
│   ├── v1_llm_replay_benchmark.py           # Deterministic replay, not_proved exclusion, tampering
│   └── v1_1_end_to_end_benchmark.py         # v1.1 workflows, transports, sandbox, registry and CLI
├── examples/
│   ├── v1_open_discovery/run_v1_discovery.py   # v1.0 cross-domain open discovery demo
│   └── v1_1_worked_example/
│       ├── run_worked_example.py            # Offline end-to-end study, mutation, replay, sidecar
│       └── sample_transport_paper.txt       # Bundled source text for quote verification
├── docs/
│   ├── architecture_v1.1.md                 # v1.1.0 architecture specification
│   ├── architecture_v1.0.md                 # v1.0.0 open compositional architecture
│   ├── architecture_v0.3.md                 # Historical archive reference (v0.3)
│   ├── architecture_v0.2.md                 # Historical archive reference (v0.2)
│   └── architecture_v0.1.md                 # Historical archive reference (v0.1)
├── review/
│   └── rubrics/                             # Short-circuit adversarial review checklists
└── roadmap/                                 # Thematic roadmaps and proposal process
```

---

## Governance, Roadmaps & Adversarial Review

- **[GOVERNANCE.md](GOVERNANCE.md):** Ecosystem boundaries, equal-track PR workflow, stability tiers across the 25 modules, and the `v1.0.0 → v1.1.0 → v1.2.0` incremental contract statements.
- **[DECISION_MAKING.md](DECISION_MAKING.md):** Tiered approval rules enforcing [AI-POLICY.md](AI-POLICY.md).
- **[AI-POLICY.md](AI-POLICY.md):** Separation between candidate generation, formal verification, and empirical validation.
- **[review/rubrics/](review/rubrics/README.md):** Certificate soundness, physical fidelity, interval/empirical verdicts, and public hygiene checklists.
- **[roadmap/](roadmap/README.md):** The completed `chemlib@v0.5.0` migration, monoidal rewriting with sparse Farkas proofs, and multiscale `FormalChemLab` OED integration.
- **[CONTRIBUTING.md](CONTRIBUTING.md):** Scope, benchmark checklist, and rubric entry points.

---

## Verification Boundaries & Trust Model

- **Closed AST, no untrusted directives.** Statements and proofs are rendered from the frozen 11-node `LeanTerm` AST with construction-time identifier validation; `check_proof_source_safety` strips comments, reverse-checks imports against the bundle manifest, and rejects `macro`, `elab`, `syntax`, `unsafe`, `native_decide`, `axiom`, `opaque`, metaprogramming commands, and every `set_option` except scoped `maxHeartbeats`.
- **Honest tiers.** Structural obligations are synthesized from the system itself; Tier 2a algebraic goals are discharged by deterministic tactic groups; Tier 2b reference goals are locked by `statement_sha256` or handled by a pluggable repairer. Anything unproved is reported as `not_proved`.
- **Provenance per module.** Every accepted certificate records `core_olean_sha256`, optional `alpha_olean_sha256`, `lake-manifest.json`, and `imported_module_olean_sha256` for each imported module, and is verified inside a fresh temporary build directory.
- **Screening is necessary, not sufficient.** `screen_system` enforces typed ports, single-driver wires, optional integer `E · S = 0`, conserved simplex-pool inventories, and parameter bounds, then solves exact rational linear feasibility with Z3 `QF_LRA`, returning a minimal unsatisfiable core on conflict.
- **Intervals are not proofs.** `python_interval` discrepancy certificates default to `proof_status="not_run"`; claiming `verified` without a Lean checker and an on-disk certificate is rejected.
- **Empirical overlays are read-only.** Statistical disagreement yields `inconsistent_at_coverage`, never `falsified_hard_bound`, and `apply_falsification_feedback` returns an overlay with `certificates_untouched=True`.

---

## Attribution & Comparison with FormalGen

FormalChemGen is inspired by the compositional formalization, structured mutation, and tamper-resistant verification paradigm of [**lamm-mit/FormalGen**](https://github.com/lamm-mit/FormalGen) (*Marom & Buehler, arXiv:2611.41809*, Apache-2.0), extended for open-ended multi-domain chemistry on top of `FormalChem/chemlib`:

| Aspect | lamm-mit/FormalGen (Reference) | FormalChemGen (`v1.2.0`) |
| --- | --- | --- |
| **Domain Foundation** | General physics/mechanics formalization and compositional model discovery | Zero-`lake` auto-discovery of `≥136` compiled `chemlib@v0.5.0` modules plus a declarative **50-morphism** catalog over **16 chemical subdomains** |
| **Composition** | Typed interface composition and constraint screening | Domain-branch-free `seq`/`par`/`addition`/`substitution`/`crossover`/`subgraph_crossover`, port-superset substitution, multi-hop `BridgeLemma` synthesis, exact `E · S = 0` and Z3 `QF_LRA` cores |
| **Evaluation** | Numerical evaluation of composed models | 43 built-in chemical kernels propagated over the DAG in SI units, with `ObjectiveSpec` ranking and worst-case bounds for missing terminals |
| **Certificate & Repair** | Locked statement / editable proof separation with axiom checks | Closed `LeanTerm` AST, lexical guard, per-module `.olean` SHA-256, isolated Lean `v4.36.0` compilation, exhaustive `CollectAxioms`, zero-warning linting, byte-locked repair, honest `not_proved` exclusion |
| **Evidence & Simulation** | Literature-grounded model construction | Page-level quote verification, frozen judging criteria, held-out anti-hardcoding points, Seatbelt plus `RLIMIT_*` isolation, explicit trust levels |
| **Intervals, Lab & Discovery** | Wiring visualization and numerical evaluation | Pure-`Fraction` outward-rounded enclosures, general $n$-D Krawczyk with Neumann sensitivities, `system_ref@2`/`@1` contracts, OED separation, read-only overlays, flock-guarded registry with replay |

---

## Related Repositories & Documentation

- **Core Lean 4 Chemistry Library (`v0.5.0`):** [FormalChem/chemlib](https://github.com/FormalChem/chemlib)
- **Lean 4 Paper Suite & Legacy `v0.4` Baseline:** [FormalChem/FormalChem](https://github.com/FormalChem/FormalChem)
- **Architecture Specification (`v1.1.0`):** [docs/architecture_v1.1.md](docs/architecture_v1.1.md)
- **Governance & Decision Making:** [GOVERNANCE.md](GOVERNANCE.md), [DECISION_MAKING.md](DECISION_MAKING.md), [AI-POLICY.md](AI-POLICY.md), [CONTRIBUTING.md](CONTRIBUTING.md)
- **Adversarial Review Rubrics:** [review/rubrics/README.md](review/rubrics/README.md)
- **Thematic Roadmaps:** [roadmap/README.md](roadmap/README.md)
- **Historical Architecture Specifications:** [architecture_v1.0.md](docs/architecture_v1.0.md), [architecture_v0.3.md](docs/architecture_v0.3.md), [architecture_v0.2.md](docs/architecture_v0.2.md), [architecture_v0.1.md](docs/architecture_v0.1.md)
- **Inspiration & Reference (Apache-2.0):** [lamm-mit/FormalGen](https://github.com/lamm-mit/FormalGen) (`arXiv:2611.41809`)

## License

Released under the **Apache License 2.0** (see [LICENSE](LICENSE)).
