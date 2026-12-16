# FormalChemGen `v1.1.0` Architecture Specification

This document specifies the public architecture of **FormalChemGen `v1.1.0`**: the six-layer acyclic module graph, the typed chemical IR and its strict codecs, the declarative catalog and composition operators, directed physical evaluation, the Lean `v4.36.0` certificate kernel and repair sandbox, page-verified literature composition, sandboxed simulation judging, the immutable composition registry, bounded supervision, and the workflow and command-line facades.

`v1.1.0` is a backward-compatible minor release over the [`v1.0.0` open compositional architecture](architecture_v1.0.md). Earlier specifications remain preserved for historical reference alongside the archived `v0.5.0` git tag:

- [architecture_v1.0.md](architecture_v1.0.md) — `v1.0.0` open compositional discovery, five layers and 16 modules.
- [architecture_v0.3.md](architecture_v0.3.md) — `v0.3` `Composition` certificates, multiscale metadata, and the initial `FormalChemLab` `@1` bridge.
- [architecture_v0.2.md](architecture_v0.2.md) — `v0.2` multi-domain models (`her_surface`, `oer_surface`, `catalytic_reactor`) and the proof-repair security baseline.
- [architecture_v0.1.md](architecture_v0.1.md) — `v0.1` HER microkinetics specification and fault-injection baseline.

---

## 1. Scope of `v1.1.0`

`v1.0.0` established composition, certification, screening, interval reasoning, and budgeted discovery over a declarative catalog. `v1.1.0` closes the loop from literature to published, reproducible result:

1. **Serialization.** Systems and proof bundles round-trip through schema-tagged JSON with exact rationals, so every artifact on disk can be reloaded without changing its digest (`ir.py`).
2. **Directed evaluation.** Catalog nodes carry `semantics_ref` bindings resolved against 43 built-in kernels; systems are evaluated once per node in topological order, and discovery ranks physically measurable objectives (`physics_eval.py`).
3. **Richer mutation.** `subgraph_crossover` moves a connected region between systems, and substitution now considers only the ports a node actually uses, including fan-out peers (`compose.py`, `catalog.py`).
4. **Evidence.** Paper text is ingested page by page, printed quotes are verified verbatim on their cited page, and extracted systems are re-verified inside the running process (`literature.py`).
5. **Numeric accountability.** Simulation criteria are frozen before any generated code runs, a second design point defeats constant responses, execution is isolated, and every report carries an explicit trust level (`simulation.py`).
6. **Durable results.** Certified systems are published into an immutable registry under `flock`, replayed and recompiled as trust anchors, and exported as `FormalChemLab` sidecars (`registry.py`).
7. **Bounded automation.** A supervisor may revise a model across rounds, but decisions are recorded, repeated states stop the loop, and model output is never executed as an instruction (`supervisor.py`).

The package remains **6 acyclic layers and 25 modules, 7,430 lines**, exposing **252** public names through a PEP 562 lazy facade.

---

## 2. Six-Layer Acyclic Module Graph

Every internal import flows strictly downward. The graph below is the complete dependency relation and contains no cycles.

```mermaid
flowchart TD
    L5["Layer 5: supervisor.py · workflow.py · cli.py · __main__.py · __init__.py"]
    L4["Layer 4: discover.py · literature.py · simulation.py · registry.py"]
    L3["Layer 3: lean_kernel.py · repair.py · backends.py · lab_bridge.py · llm_clients.py · physics_eval.py"]
    L2["Layer 2: catalog.py · compose.py · diagram.py · screen.py"]
    L1["Layer 1: ir.py"]
    L0["Layer 0: canonical.py · units.py · intervals.py · krawczyk.py · lean_backend.py"]
    L5 --> L4
    L5 --> L3
    L4 --> L3
    L4 --> L2
    L4 --> L1
    L4 --> L0
    L3 --> L2
    L3 --> L1
    L3 --> L0
    L2 --> L1
    L2 --> L0
    L1 --> L0
```

| Layer | Module | Lines | Direct internal dependencies | Responsibility |
| --- | --- | --- | --- | --- |
| **0** | `canonical.py` | 99 | *(none)* | Exact `Fraction` coercion, `frozen_items`, `check_lean_ident`, deterministic `CanonicalMixin` JSON and SHA-256 |
| **0** | `units.py` | 99 | `canonical` | `Dimension7D` 7-axis rational exponent algebra, SI dimension constants, `format_si_unit`, Lean rendering |
| **0** | `intervals.py` | 299 | `canonical` | `Budget`, `BudgetExceeded`, `IntervalWork`, `RatInterval`, `outward_round`, `sqrt_interval`, `exp_rat_bounds`, `log_rat_bounds` |
| **0** | `krawczyk.py` | 165 | `intervals` | General $n$-dimensional `solve_krawczyk`, exact preconditioner, Neumann implicit sensitivities |
| **0** | `lean_backend.py` | 230 | *(none)* | Zero-`lake` three-layout `.olean` scan, `O_NOFOLLOW` traversal, auxiliary-root exclusion, per-module SHA-256 |
| **1** | `ir.py` | 552 | `canonical`, `intervals`, `units` | Frozen IR, 11-node `LeanTerm` AST, `WorkflowFeedback`, `QuoteVerifier`, strict dict codecs, status constants |
| **2** | `catalog.py` | 217 | `compose`, `ir`, `lean_backend` | Duplicate-key-safe YAML loader, inverted port indices, port-signature substitutions, system-aware substitution matching |
| **2** | `compose.py` | 473 | `canonical`, `ir` | `seed_system`, `seq`, `par`, `addition`, `substitution`, `crossover`, `subgraph_crossover`, `derive_monotone_bridges` |
| **2** | `diagram.py` | 222 | `canonical`, `ir`, `units` | Deterministic `DiagramArtifacts` (`to_json`, `to_dot`, dependency-free `to_svg`) |
| **2** | `screen.py` | 232 | `canonical`, `ir` | Typed ports, optional integer $E \cdot S = 0$, simplex pools, parameter bounds, Z3 `QF_LRA` minimal core |
| **3** | `lean_kernel.py` | 425 | `canonical`, `ir`, `lean_backend` | Bundle assembly, statement/proof rendering, lexical guard, isolated compilation, `CollectAxioms` audit, linting |
| **3** | `repair.py` | 181 | `ir`, `lean_kernel` | Byte-locked repair loop, `OfflineTacticProver`, `LLMProofRepairer` |
| **3** | `backends.py` | 299 | `catalog`, `compose`, `intervals`, `ir`, `krawczyk`, `repair` | `RuleBasedProposer`, `LLMProposer`, `ReplayLLMClient`, `RegistryEvaluatorBackend` |
| **3** | `lab_bridge.py` | 320 | `canonical`, `intervals`, `ir`, `__version__` | `system_ref@2` and historical `@1` contracts, OED separation, read-only empirical overlays |
| **3** | `llm_clients.py` | 289 | `repair` | OpenAI chat and Responses clients, Anthropic Messages client, `CachedLLMClient` receipts, environment discovery |
| **3** | `physics_eval.py` | 501 | `canonical`, `ir` | 43 built-in kernels, DAG propagation, `ObjectiveSpec`, `parse_objective_spec`, `PhysicsEvaluator` |
| **4** | `discover.py` | 271 | `backends`, `canonical`, `catalog`, `diagram`, `ir`, `lean_kernel`, `repair`, `screen` | `run_discovery`, `run_discovery_with_systems`, verified-only Pareto ranking, artifact export |
| **4** | `literature.py` | 474 | `catalog`, `compose`, `diagram`, `ir`, `lean_kernel`, `repair`, `screen` | PDF/text ingestion, quote verification, `build_system_from_extraction`, `compose_from_papers` |
| **4** | `simulation.py` | 788 | `backends`, `ir`, `repair` | Frozen criteria, held-out points, sandboxed execution, `judge_simulation`, `run_simulation_test` |
| **4** | `registry.py` | 380 | `canonical`, `diagram`, `ir`, `lean_kernel`, `lab_bridge`, `screen`, `__version__` | `publish_system`, `load_registry_entry`, `replay_registry_certificate`, `export_registry_lab_sidecar` |
| **5** | `supervisor.py` | 231 | `discover`, `ir`, `lean_kernel`, `literature`, `registry`, `simulation` | `simulation_loop`, `supervise_discovery` |
| **5** | `workflow.py` | 388 | `backends`, `catalog`, `compose`, `diagram`, `ir`, `lean_backend`, `lean_kernel`, `literature`, `llm_clients`, `physics_eval`, `registry`, `repair`, `screen`, `simulation`, `supervisor` | `doctor` and the six workflow entry points |
| **5** | `cli.py` | 204 | `catalog`, `workflow` | `argparse` front end; eight subcommands; uniform `--json` |
| **5** | `__main__.py` | 4 | `cli` | `python -m formalchemgen` |
| **5** | `__init__.py` | 87 | *(lazy)* | PEP 562 lazy exports; `__version__ = "1.1.0"` |

Import direction is enforced by construction: the only cycle-shaped relationship is deliberate and resolved at call time (`workflow` imports `supervisor`, `supervisor` imports `discover`; `cli` imports `workflow`), so no module imports an ancestor.

---

## 3. Typed IR and Strict Codecs (`ir.py`)

### 3.1 Records and Invariants

All IR contracts are frozen dataclasses (`slots=True`) built from `_Record(CanonicalMixin)`. Constructors coerce and validate every field through `freeze_as`; floating-point values are rejected by `to_fraction`. Canonical JSON uses `sort_keys=True`, `separators=(",", ":")`, and `allow_nan=False`, so `canonical_sha256()` is invariant across hosts and `PYTHONHASHSEED` values.

The closed **11-node `LeanTerm` grammar** is unchanged from `v1.0.0`: `LeanVar`, `LeanConst`, `LeanRat`, `LeanApp`, `LeanBinOp`, `LeanLam`, `LeanForall`, `LeanLet`, `LeanDimEq`, `LeanTendstoAtTop`, `LeanMemSet`. Identifiers pass `check_lean_ident`, which rejects Lean keywords and reserved prefixes; fully qualified names validate each dotted component.

`v1.1.0` adds two records that carry workflow state without weakening certificate contracts:

- **`WorkflowFeedback`** — `round_index`, `target_stage` (`reference` or `composition`), `reason`, `simulation_summary`, `previous_system_sha256`. Its `progress_sha256()` hashes the record without `round_index`, which is how the supervisor detects that a retry would repeat a state already tried.
- **`QuoteVerifier`** — a `Protocol` with `verify(reference, sources) -> list[str]`. It is the seam through which literature evidence is checked, and it keeps `simulation.py` free of any paper-specific dependency.

### 3.2 Lossless Codecs

Two schema-tagged envelopes define the on-disk form of composed systems and proof bundles:

| Envelope | Payload | Producers / consumers |
| --- | --- | --- |
| `formalchemgen.composed_system@1` | `{"schema": ..., "system": {...}}` | `system_to_dict` / `system_from_dict`; registry entries; discovery snapshots; simulation inputs |
| `formalchemgen.proof_bundle@1` | `{"schema": ..., "bundle": {...}}` | `bundle_to_dict` / `bundle_from_dict`; registry entries; certification replay |

Decoding is deliberately strict. `_check_json` bounds the payload before construction: at most 64 levels of nesting, 10,000 entries per container, 65,536 bytes per string (counted in UTF-8 bytes as well as code points), and one million nodes overall. `_decode_field` rebuilds nested records and rejects floats, decimal strings, and unknown `LeanTerm` discriminators. `_decode_record` requires the exact field set for the target class, recomputes `statement_name = f"{theorem_name}_stmt"` and rejects a mismatch, and cross-checks `ProofBundle.required_theorems` against the obligation list. Round-tripping preserves `canonical_sha256()` and `structural_sha256()` exactly, which is what allows the registry to verify a stored system against its published digests.

---

## 4. Catalog, Composition and Screening

### 4.1 Declarative Catalog (`catalog.py`, `catalogs/chemlib_v05_core.yaml`)

The bundled catalog defines **50 morphisms** (36 primary laws + 14 connectors and specializations) across **16 subdomains** and **36 compiled `chemlib` modules**, with **17** chainable `MonotoneEdgeSpec` entries and **36** `semantics_ref` bindings that resolve against the 43 built-in kernels. `MorphismCatalog` maintains immutable inverted indices keyed by `(direction, Dimension7D, quantity_kind, carrier | None)` for `find_producers` and `find_consumers`, plus port-signature equivalence classes.

`v1.1.0` adds **`compatible_substitutions_for_system(system, node_id)`**. `compatible_substitutions` matches whole port signatures, which is the right test only when a node exposes exactly the ports its neighbours use. The system-aware variant instead:

1. collects the ports actually wired on the node (`_wired_ports`), including every incident wire so fan-out peers are checked individually;
2. requires the candidate to cover each used port name with an identical `(dimension, quantity_kind, carrier)` — a **superset** of the used interface is acceptable, an omission is not;
3. replays every incident wire against the candidate's ports through `ports_compatible`, so a replacement that would create a dimension or bound conflict is discarded before screening;
4. returns the original interface's candidates when the node is isolated, so unwired nodes remain substitutable.

This is what lets a two-output connector such as `series_uptake` replace a two-branch junction whose exact signature differs elsewhere in the catalog.

### 4.2 Composition Operators (`compose.py`)

`ports_compatible(src, dst)` requires `("out", "in")` directionality, identical `(dimension, quantity_kind, carrier)`, and non-empty bound overlap respecting strictness. `seed_system`, `seq`, `par`, `addition`, `substitution`, `crossover`, and `subgraph_crossover` all preserve immutability, resolve node-name collisions deterministically, and reject empty mutations.

**`subgraph_crossover(recipient, donor, recipient_node_ids, donor_node_ids, *, entry_wires=None, exit_wires=None, name=None)`** replaces a connected induced subgraph:

- `_connected_ids` validates that each selection is a non-empty, duplicate-free, connected set of existing nodes, raising `Disconnected recipient subgraph` otherwise.
- `_subsystem` projects declarations onto the retained nodes: wires are kept only when both endpoints survive, node parameters, parameter values and bounds, species, and reactions are retained or dropped by ownership, and system constraints are dropped when they reference excluded names, so no constraint silently crosses the cut.
- Boundary rewiring is derived from the recipient's original cut edges and resolved by `_match_boundary`, which requires exactly one compatible free port in the graft and raises when the choice is ambiguous. Explicit `entry_wires` and `exit_wires` override the derivation and are given in each parent's own node IDs, which is how the CLI's `--entry-wire` / `--exit-wire` operate.
- Lineage records both parents and the changed node IDs; a graft that changes neither parameters nor `structural_sha256()` raises `Empty subgraph_crossover`.

`derive_monotone_bridges` synthesizes monotonicity chains of length $\ge 2$ over wired `chainable=True` edges whose producer `codomain_kind` is accepted by the consumer `domain_kind`, emitting a `BridgeLemma` with flipped or preserved `net_direction`, `Set.MapsTo` range discharge, and deterministic tactic steps for Tier 1 verification.

### 4.3 Screening (`screen.py`)

`screen_system` runs five deterministic checks: port typing and single-driver inputs; exact integer $E \cdot S = 0$ conservation over declared IUPAC elements, sites, and charge; `simplex_pool` structure and per-reaction conservation; parameter bounds; and Z3 `QF_LRA` linear feasibility with `smt.core.minimize`, returning a minimal `unsat_core` on conflict. Screening is necessary, not sufficient: it does not establish global nonlinear dynamical validity.

---

## 5. Directed Physical Evaluation (`physics_eval.py`)

`evaluate_system_physics(system, operating_point=None, *, extra_semantics=None)` evaluates a composed system numerically:

1. **Wire validation.** Every wire must name an existing output and input port and be the sole driver of its target; dimension, quantity kind, and carrier must agree with the declared ports. Violations are collected rather than raised.
2. **Topological order.** Kahn's algorithm yields a node order from wire degree. A residual node set means the DAG contains a cycle, reported as `cycle_unsupported`.
3. **One evaluation per node.** Each node resolves its kernel by `semantics_ref`, falling back to `builtin:<morphism_id>`. `extra_semantics` overrides built-ins for a given reference. Inputs are taken from the operating point, then assigned `parameter_values`, with declared defaults and `LinearBound` checks applied by `_checked`.
4. **Terminal indexing.** Outputs that no wire consumes become terminal outputs, indexed both by `node.port` and by port name and quantity kind. A missing kernel marks a node as `missing_semantics`; a consumer of an unevaluated upstream is recorded as `blocked`.

Status is `cycle_unsupported`, `domain_violation`, `partial`, or `ok`, reported alongside `node_outputs`, `terminal_outputs`, `by_quantity`, `by_port_name`, coverage counts, and diagnostics.

`ObjectiveSpec(quantity, direction="maximize", target=None, name=None)` accepts `node.port`, a bare port name, or a quantity kind. Setting `target` forces minimisation of the absolute deviation. `parse_objective_spec` parses `quantity:maximize`, `quantity:minimize`, and `node.port:target=<number>`.

`PhysicsEvaluator(objectives, operating_point, *, include_complexity=True, include_coverage=True, require_all_objectives=False, extra_semantics=None)`:

- scores each objective from terminal outputs first, then by port name, then by quantity kind, taking the best matching value;
- converts each score to a `Fraction` with a bounded mantissa (`_rational`) so that small SI magnitudes such as $10^{-18}$ mol/s remain distinguishable in exact arithmetic;
- assigns `-_MISSING` / `_MISSING` (a `Fraction(10**310)` ranking bound, never a reading) to absent objectives and records a failing `CHECK_EVAL` diagnostic, returning `STATUS_EVAL_FAILED` outright when `require_all_objectives=True`;
- always reports `objective_matched`, and optionally `complexity` and coverage (renamed `domain_coverage` when a physical objective already claims `coverage`);
- rejects duplicate objective names at construction through `frozen_items`.

`objective_directions()` lets `supervise_discovery` inherit the evaluator's ranking without a second source of truth.

---

## 6. Lean `v4.36.0` Kernel and Repair Sandbox (`lean_kernel.py`, `repair.py`)

### 6.1 Certificate Generation

`build_proof_bundle(system, prefix, extra_obligations=())` collects wire-dimension obligations (`rfl`), an optional `Foundations.Stoichiometry.ElementBalanced` obligation (`decide`), derived bridge obligations, node obligations, and caller extras, deduplicating identical `(theorem_name, canonical_statement, required_modules)` entries.

`check_proof_source_safety` strips nested and line comments, reverse-checks imports against the bundle manifest, rejects non-declaration continuation after the import header, and refuses `macro`, `elab`, `syntax`, `attribute`, `unsafe`, `implemented_by`, `extern`, `opaque`, `axiom`, `run_cmd`, `run_tac`, `initialize`, `meta`, `by_elab`, `do`, `native_decide`, `notation`, `include_str`, `#`, `@[`, and every `set_option` except scoped `maxHeartbeats`.

`generate_certificate` refuses any destination inside the resolved library root or an adjacent upstream checkout, and stages `Statement.lean`, `Proof.lean`, and `certificate_manifest.json` atomically.

### 6.2 Verification and Provenance

`verify_certificate` preflights the pinned toolchain, reads sources with `O_NOFOLLOW`, honours optional in-memory byte locks, matches every manifest field including `imported_module_olean_sha256`, requires byte-for-byte canonical regeneration, compiles in a fresh `tempfile.TemporaryDirectory`, and audits both modules: no `.axiomInfo`, no `.opaqueInfo`, exact module ownership, proposition sort `.sort .zero`, exact `Expr.const` type binding, and `collectAxioms` within `{propext, Classical.choice, Quot.sound}`. `lint_proof_lean` recompiles the exact proof bytes with `-Dweak.linter.mathlibStandardSet=true` and requires zero warnings.

### 6.3 Repair

`run_proof_repair_loop` holds an `O_NOFOLLOW` directory descriptor plus in-memory statement and manifest bytes, verifies `os.path.samestat` and byte equality around every strategy call, writes candidates with `O_WRONLY | O_EXCL | O_CREAT` then `os.replace`, and returns `STATUS_REPAIR_TAMPER_REJECTED` immediately if any locked file or the sandbox directory changes. `OfflineTacticProver` works from progressive tactic groups and an optional `statement_sha256`-keyed reference table; `LLMProofRepairer` delegates to any `LLMClient`.

---

## 7. Proposers and Deterministic Transports (`backends.py`, `llm_clients.py`)

`RuleBasedProposer` enumerates domain-branch-free candidates from the frontier: port-indexed `addition` and `seq` extensions, exact-signature and system-aware `substitution`, two-parent `crossover` for interface-compatible nodes, and `subgraph_crossover` over every connected edge of each frontier pair (including singleton cuts). Candidates are deduplicated by `canonical_sha256()` and truncated at the remaining candidate budget.

`LLMProposer` sends one canonical JSON payload containing the registered catalog interfaces, the canonicalised frontier, the goal, objective directions, current frontier metrics, and up to twelve recent feedback rows. It accepts a JSON array of mutation plans, validating each against the same catalog predicates the rule-based proposer uses: unknown operations, unregistered morphisms, incompatible ports, ambiguous `$new` placement, and malformed wires are dropped silently. `set_context` is how discovery injects fixed status codes, check IDs, and stringified metrics — never raw model output or private paths.

`ReplayLLMClient` replays by exact prompt or in call order for offline determinism. `llm_clients.py` provides `OpenAICompatibleClient` (chat or Responses API), `AnthropicClient` (Messages API), and `CachedLLMClient`, which stores content-addressed receipts keyed by provider, model, base URL, stage, and prompt version. Redirects are refused, receipts never contain credentials, and `llm_env_status()` reports which credential variables are present without reading their values. Provider selection follows `--provider`, then `FORMALCHEMGEN_LLM_PROVIDER`, then whichever single key is set.

---

## 8. Literature Composition and Evidence (`literature.py`)

`load_paper_source` accepts `.pdf`, `.txt`, and `.md`. PDFs are converted with `pdftotext -layout` and split on form feeds into numbered pages; the returned record carries `paper_id`, `source_name`, `file_sha256`, `text_sha256`, `page_count`, `pages`, and an `excerpt` that labels each page.

`verify_evidence_quotes(reference, sources)` enforces the evidence contract:

- every evidence entry declares a `basis` of `printed`, `derived`, `standard_law`, or `inferred`;
- `printed` entries must name a known `source_id`, an integer page within that source, and a quote of at least 25 characters or 6 words that appears **verbatim on that page**, matched on whole-word boundaries with whitespace normalised;
- non-printed bases may not carry a quote without a source, and must supply `law`, `assumptions`, `applicability`, plus `derivation` for derived and standard-law entries;
- `relations`, `scales`, and `conditions` must be lists of uniquely identified rows, each citing existing evidence IDs.

`LiteratureQuoteVerifier` implements the `ir.QuoteVerifier` protocol over this checker, so `simulation.py` can validate a `reference_quote` target source without importing paper logic. `build_system_from_extraction` converts an extraction into a `ComposedSystem` through catalog morphisms and typed wires. `compose_from_papers(client, papers, goal, work_dir, ...)` runs the extraction and composition rounds, certifies each candidate, writes `system.json`, `reference.json`, `sources.json`, and bundle artifacts, and — with `resume=True` — re-verifies an existing directory in the running process rather than trusting stored flags.

---

## 9. Simulation Judging and Isolation (`simulation.py`)

`run_simulation_test(system=None, plan=None, expected=None, *, output_dir, ...)` judges a numerical model against independently held targets.

**Frozen criteria.** `_criteria` validates and freezes tolerances, readouts, and target keys from the plan before anything executes; the plan is deep-copied through strict JSON (`_strict_json_loads`, which rejects duplicate keys and non-finite numbers). Tolerances are bounded by `MAX_RTOL` and `MAX_MESH_RTOL` (0.05).

**Target provenance.** `expected_source` is `user_supplied`, `model_formula` (targets computed from declared expressions at the design point and at a second point), or `reference_quote` (targets tied to page-verified quotes). `_prepare_points` assembles the point list and the `expected_provenance.json` record written beside `plan.json` and `expected.json` under `judge/` (mode `0700`, symlinks refused).

**Anti-hardcoding.** For `model_formula`, `_held_out` derives a second design point and its targets; a constant response that satisfies the first point fails the second. `anti_hardcode_level` reports `single_point_only`, `multi_point_verified`, or `multi_point_failed`.

**Execution.** Generated scripts are requested only when a client is supplied and `allow_untrusted_code=True`; otherwise `PermissionError`. On macOS, `_sandbox_mode` proves the Seatbelt profile and interpreter work by executing a harmless program before accepting the mode. Scripts run as `python -IB test.py` under `sandbox-exec` with a profile that denies network, process forking, signals, and writes outside the attempt directory, and hides the user home, repository, output, judge, SSH, and AWS paths. `_resource_limits` caps `RLIMIT_FSIZE`, `RLIMIT_CPU`, and `RLIMIT_NOFILE` (and `RLIMIT_AS` on Linux), clamped to the inherited hard limits and re-checked in the child before `exec`. Output is read through a selector with a fixed byte ceiling, the process group is killed afterwards, and logs are capped at `MAX_LOG_BYTES`.

**Trust levels.** A report records `sandbox_mode`, `rlimits`, `attempts`, `resumed`, `script_sha256`, `fingerprint`, and `trust_level`:

| Level | Meaning | Publication |
| --- | --- | --- |
| `verified` | Built-in runner, or generated code under Seatbelt, judged at frozen criteria | Allowed with a verified certificate |
| `resumed_rejudged` | Cached rows re-judged against a matching fingerprint and script digest | Refused; a fresh run is required |
| `untrusted_process_only` | `--allow-process-only` with no OS sandbox | Refused |
| `tampered` | Judge directory, script, or results changed mid-run (`verifier_tamper`) | Refused; the loop stops |

`SimulationEvaluatorAdapter` exposes a report as a `SimulationBackend`, accepting only `passed` reports whose `trust_level` is `verified` and whose `system_sha256` matches.

---

## 10. Composition Registry (`registry.py`)

Entries live under `<registry>/compositions/<name>` with an atomically replaced `registry.json` index.

- **Names.** `validate_registry_name` accepts `[a-z0-9][a-z0-9_.-]{0,63}` without `..`; publication rejects any existing entry whose name matches case-insensitively, so filesystems that fold case (APFS, HFS+) cannot produce two spellings of one entry. `--overwrite` is honoured only for the exact same spelling.
- **Locking.** `_registry_lock` opens `registry.json.lock` with `O_NOFOLLOW` and takes `flock` (`LOCK_EX` for writes, `LOCK_SH` for reads). Read-only copies without a lock file are still readable.
- **Verification.** `_proof_files` rebuilds the bundle from the system and requires the supplied obligations to match; `_verify` then re-runs `verify_certificate` inside the process and additionally requires the result's `system_sha256` to equal the system's `canonical_sha256()`, because a manifest digest alone cannot bind a bundle to a system. Certificates are hashed before and after verification. `allow_unverified=True` records `cert_status: not_run` rather than implying verification.
- **Metadata hygiene.** `_metadata` snapshots the report, rejects private keys, and keeps only a whitelisted field set plus `*_sha256` entries, so prompts, judge points, and raw results never reach a published entry.
- **Replay.** `replay_registry_certificate` reloads the entry and recompiles its certificate, acting as the trust anchor for downstream consumers.
- **Lab export.** `export_registry_lab_sidecar` builds a `SystemRef` from the stored entry, validates the `system_ref@2` record, and refuses to write anywhere that would modify registry contents — including a path that reaches the same directory through a different spelling, which is why the check compares `samefile` instead of string prefixes.

Publication stages every file in a sibling temporary directory, swaps the entry directory into place, restores the previous entry on any failure, and only then replaces the index.

---

## 11. Discovery and Supervision (`discover.py`, `supervisor.py`)

### 11.1 Discovery

`run_discovery_with_systems(seeds, catalog, ...)` returns both the `DiscoveryRun` and every unique proposed system, including screened-out candidates; `run_discovery` is a thin wrapper for callers that need only the run.

Each generation:

1. counts candidate and compile slots before deduplication, including generation zero;
2. deduplicates by `canonical_sha256()`, tracks `structural_sha256()` topologies, screens, certifies with optional repair, and evaluates;
3. admits to the frontier only candidates that passed screening, certification, and evaluation, ranking them on exact rational objectives with `_rank` (maximise → negate, then a non-dominated sweep over sorted vectors);
4. advances to the next generation with newly passing unique topologies plus the current exact Pareto front, and stops when the frontier cannot grow;
5. hands the proposer fixed context — objective directions, stringified frontier metrics, and up to eight feedback rows carrying only status codes and failed check IDs.

Limits are enforced independently: `max_candidates`, `max_lean_compiles` (through a `ContextVar` admission token around Lean subprocesses), `max_wall_sec` (monotonic deadline, a main-thread `ITIMER_REAL` guard that never steals an existing timer, and per-subprocess timeouts), and `max_rounds`. The exact `stop_reason` is recorded. `export_discovery_artifacts` verifies every frontier digest before writing `summary.json` and per-system diagrams.

### 11.2 Supervision

`supervise_discovery` runs discovery with the evaluator's own objective directions, exports artifacts, writes each candidate as `formalchemgen.composed_system@1` JSON, and publishes frontier entries only when certification is enabled.

`simulation_loop(papers, goal, study_dir, *, client, ..., rounds=1..10)` alternates composition and simulation. On `passed` it requires `trust_level == "verified"`; publishing additionally requires a verified certificate and bundle. On `numerical_mismatch` it asks the client to route between `reference`, `composition`, and `stop`, records the decision in `supervisor/actions.json`, and retries with a `WorkflowFeedback` record. A repeated `(system_sha256, progress_sha256())` state stops the loop as `no_progress`, and the round budget stops it as `max_rounds`. Model output selects a stage name; it is never executed, and the loop cannot modify its own sources.

---

## 12. Workflow Facade and CLI (`workflow.py`, `cli.py`)

`workflow.py` exposes `doctor` and six entry points — `run_discovery_workflow`, `run_compose_workflow`, `run_mutate_workflow`, `run_simulate_workflow`, `run_registry_workflow`, `run_draw_workflow` — and every subcommand is a thin argument mapping onto one of them.

`doctor` probes python, lean, chemlib, z3, scipy, cantera (optional), pdftotext (optional), sandbox-exec (optional), and LLM credential presence, each independently, and reports simulated environments separately.

The CLI is `argparse` with `allow_abbrev=False`, eight subcommands, a uniform `--json` mode, and three exit codes: `0` success, `1` business failure with `error`/`stop_reason`, `2` argument or parse error. Subcommand structure:

| Subcommand | Nested actions | Notes |
| --- | --- | --- |
| `doctor` | — | Prints a dependency table or the full probe record |
| `catalog` | `list`, `show <id>` | `--domain` filters; `show` returns the canonical morphism |
| `discover` | — | `--seed` is repeatable; `--objective` is repeatable |
| `compose` | — | `--papers` is required; `--name` (`--publish-name`) requires `--registry` |
| `mutate` | — | `--parents` and `--registry` are required; `--op` selects the operator |
| `simulate` | — | `--system` required; tolerances override plan readouts |
| `draw` | — | Writes `diagram.{svg,dot,json}` |
| `registry` | `list`, `publish`, `replay`, `export-lab` | `--registry` required throughout |

Cross-flag invariants are enforced in the facade rather than the parser: `--skip-certificates` cannot be combined with `--registry` in `discover`, cannot be combined with `--registry` or `--name` in `compose`, and cannot be combined with `--publish-name` in `mutate` (though `mutate --registry <DIR> --skip-certificates` is permitted to read verified parents without certifying the mutated child); `--name` requires `--registry`, and `--allow-process-only` marks a run untrusted. JSON output is emitted with `allow_nan=False`, so a non-finite value becomes an error instead of invalid JSON.

---

## 13. Compatibility Contract: `v1.0.0` → `v1.1.0`

| Area | `v1.0.0` | `v1.1.0` |
| --- | --- | --- |
| **Package footprint** | 5 layers, 16 modules, 3,725 lines | 6 layers, 25 modules, 7,430 lines |
| **Public names** | Lazy facade | Same facade plus codecs, evaluators, transports, registry and supervision; **252** names |
| **IR** | Canonical dicts | Canonical dicts plus strict `@1` envelopes with bounded decoding |
| **Composition** | `addition`, `substitution`, `crossover` | Adds `subgraph_crossover` and port-superset substitution |
| **Evaluation** | `StructuralEvaluator` (coverage, complexity) | Structural default plus 43 kernels and `PhysicsEvaluator` objectives |
| **Discovery** | `run_discovery` | Adds `run_discovery_with_systems` and per-generation context |
| **Evidence** | Declared goals | Page-verified quotes, `QuoteVerifier`, provenance records |
| **Simulation** | Declared plans and targets | Frozen criteria, held-out points, sandbox, trust levels |
| **Persistence** | Artifact export | `flock`-guarded registry, replay, Lab sidecar export |
| **Automation** | Single discovery run | Bounded supervision with recorded decisions |
| **Interface** | Python API | Python API plus eight CLI subcommands |
| **Verification suite** | 5 benchmark suites | 6 suites, 91 checkpoints |

No public name was removed or renamed, and the `system_ref@2`, `mechanism_ref@1`, and `@1` sidecar contracts are unchanged. Two behaviours were tightened rather than preserved: malformed input that earlier releases tolerated is now rejected at the boundary, and a workflow that previously published on an unverified or tampered simulation report now stops. Both changes are stated in the release notes and are covered by the `v1_1` benchmark.

---

## 14. Verification Coverage

| Suite | Checkpoints | Coverage |
| --- | --- | --- |
| `v1_kernel_security_benchmark.py` | 14 | Canonical certificate, zero-warning lint, statement lock, six forbidden-directive cases, per-module drift, timeout classification, symlink rejection, tactic repair, one-byte reference invalidation |
| `v1_catalog_compose_screen_benchmark.py` | 10 | `≥136`-module scan across three layouts, collision names, conflict rejection, catalog counts and port indexing, composition operators, rejected dimensions and drivers, minimal Z3 core, deterministic diagrams, three bridge chains |
| `v1_lab_interval_benchmark.py` | 13 | `sqrt`/`exp`/`log` enclosures, budget exhaustion, 1D–3D Krawczyk with Neumann sensitivities, nonzero remainder enclosure, `system_ref@2` and `@1` with original rational bytes, registered evaluation, OED separation, interval evidence refused as proof, three empirical verdicts |
| `v1_cross_domain_discovery_benchmark.py` | 9 | Anti-degeneration reconstruction of six topologies across transport, electrode, and binding studies, Lean certification with zero lint warnings, exact-interval and SciPy numerical agreement |
| `v1_llm_replay_benchmark.py` | 10 | Offline proposer replay, discarded unknown operations, repair outcomes, `not_proved` exclusion, post-repair admission, statement mutation rejection |
| `v1_1_end_to_end_benchmark.py` | 35 | Codecs and bounded decoding, chat/Responses/Anthropic transports and cache identity, page-verified evidence, simulation criteria and isolation, trust-level downgrades, directed discovery, subgraph crossover certification, registry publication and replay, Lab export, supervisor rounds, every CLI subcommand |

All suites accept `--formalchem-root <PATH>` and `--json`, and exit non-zero on the first failing checkpoint. Suites 1, 2, 4, 5, and 6 require a compiled `chemlib@v0.5.0` checkout and the Lean `v4.36.0` toolchain; suite 3 is pure rational arithmetic.
