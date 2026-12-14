# FormalChemGen `v1.0.0` Architecture Specification

This document specifies the public architecture, open chemical intermediate representation (IR), read-only `chemlib@v0.5.0` discovery backend, compositional Lean `v4.36.0` security kernel, dual-mode proof-repair sandbox, exact rational / Krawczyk interval engine, `FormalChemLab` `system_ref@2` bridge, and budgeted multi-generation discovery loop for **FormalChemGen `v1.0.0`**.

Earlier specifications remain preserved for historical reference alongside the archived `v0.5.0` git tag:
- [architecture_v0.3.md](architecture_v0.3.md) — `v0.3` `Composition` certificates, multiscale metadata, and initial `FormalChemLab` `@1` bridge.
- [architecture_v0.2.md](architecture_v0.2.md) — `v0.2` multi-domain models (`her_surface`, `oer_surface`, `catalytic_reactor`) and proof-repair security baseline.
- [architecture_v0.1.md](architecture_v0.1.md) — `v0.1` HER microkinetics specification and fault-injection baseline.

---

## 1. Ecosystem Boundaries & Five-Layer Acyclic Architecture

FormalChemGen maintains a strict zero-overlap separation across the FormalChem ecosystem (pinned to Lean `v4.36.0`):

1. **`FormalChem/chemlib` (`v0.5.0`):** Pure Lean 4 mathematical chemistry foundations (`136` compiled `.olean` modules in `Chemlib` core, plus optional `ChemlibAlpha` incubation) with zero Python, SMT, or numerical solver dependencies. Consumed strictly read-only without invoking `lake`.
2. **`FormalChem/FormalChem`:** Paper-specific Lean 4 formalizations and legacy `v0.4` `ChemPaperLib` checkouts.
3. **`FormalChemGen` (`v1.0.0`):** Open-ended Python composition, screening, Lean certificate synthesis/auditing, proof repair, exact rational & Krawczyk interval propagation, diagram rendering, and multi-generation discovery engine.
4. **`FormalChemLab`:** Experimental curation, contrapositive falsification, and laboratory safety pipelines exchanging immutable SHA-256-verified JSON sidecars (`system_ref@2` and `@1` contracts) with zero runtime import coupling.

### 1.1 Five-Layer, 16-Module DAG (`3,725` Lines)

Every internal dependency in `formalchemgen/` flows strictly downward with zero cycles (`v1.0.0` reduces package size by **62.4%** from `9,901` lines in `v0.5.0` to `3,725` lines):

```mermaid
flowchart TD
    L4["Layer 4: discover.py · __init__.py"]
    L3["Layer 3: lean_kernel.py · repair.py · backends.py · lab_bridge.py"]
    L2["Layer 2: catalog.py · compose.py · screen.py · diagram.py"]
    L1["Layer 1: ir.py"]
    L0["Layer 0: canonical.py · units.py · intervals.py · krawczyk.py · lean_backend.py"]
    L4 --> L3
    L4 --> L2
    L3 --> L2
    L3 --> L1
    L2 --> L1
    L1 --> L0
    L3 --> L0
    L2 --> L0
```

| Layer | Module | Lines | Direct Internal Dependencies | Responsibility |
| --- | --- | --- | --- | --- |
| **0** | `canonical.py` | 99 | *(none)* | Exact `Fraction` coercion, `frozen_items`, `check_lean_ident`, deterministic `CanonicalMixin` JSON & SHA-256, `freeze_as` |
| **0** | `units.py` | 99 | `canonical` | `Dimension7D` 7-axis SI rational exponent algebra, 29 SI dimension constants, `format_si_unit`, Lean expression rendering |
| **0** | `intervals.py` | 299 | `canonical` | `Budget`, `BudgetExceeded`, `IntervalWork` (`ContextVar`), `RatInterval`, `outward_round`, `sqrt_interval`, `exp_rat_bounds`, `log_rat_bounds`, `parse_rat`/`format_rat` |
| **0** | `krawczyk.py` | 165 | `intervals` | General $n$-dimensional `solve_krawczyk` unique-root certification, Gauss-Jordan exact preconditioner, Neumann implicit sensitivities |
| **0** | `lean_backend.py` | 227 | *(none)* | Zero-`lake` three-layout `.olean` scanner, `O_NOFOLLOW` traversal, `lakefile.toml` auxiliary-root exclusion, per-module SHA-256 |
| **1** | `ir.py` | 419 | `canonical`, `intervals`, `units` | Frozen open chemical IR, 11-node `LeanTerm` AST, `ChemicalMorphism`, `ComposedSystem`, `ProofBundle`, `DiscoveryBudget`, `DiscoveryRun`, status/check constants |
| **2** | `catalog.py` | 186 | `ir`, `lean_backend` | Duplicate-key-safe YAML loader, `MorphismCatalog` inverted `(Dimension7D, quantity_kind)` index, `validate_against_backend` |
| **2** | `compose.py` | 320 | `canonical`, `ir` | `seed_system`, `seq`, `par`, `addition`, `substitution`, `crossover`, `ports_compatible`, multi-hop `derive_monotone_bridges` |
| **2** | `diagram.py` | 222 | `canonical`, `ir`, `units` | Deterministic `DiagramArtifacts` (`to_json`, `to_dot`, zero-dependency `to_svg`) with cycle-breaking layered layout |
| **2** | `screen.py` | 232 | `canonical`, `ir` | Typed port check, optional integer $E \cdot S = 0$, conserved `simplex_pool`, parameter bounds, Z3 `QF_LRA` minimal unsat core |
| **3** | `lean_kernel.py` | 420 | `canonical`, `ir`, `lean_backend` | `build_proof_bundle`, statement/proof rendering, `check_proof_source_safety`, `generate_certificate`, isolated `verify_certificate`, `lint_proof_lean` |
| **3** | `repair.py` | 181 | `ir`, `lean_kernel` | Memory-byte-locked sandboxed `run_proof_repair_loop`, atomic staging, `OfflineTacticProver`, `LLMProofRepairer` |
| **3** | `backends.py` | 223 | `catalog`, `compose`, `intervals`, `ir`, `krawczyk`, `repair` | `ProposerBackend`, `SimulationBackend`, `IntervalEvaluatorBackend`, `RuleBasedProposer`, `LLMProposer`, `ReplayLLMClient`, `RegistryEvaluatorBackend` |
| **3** | `lab_bridge.py` | 320 | `canonical`, `intervals`, `ir`, `__version__` | `system_ref@2` + historical `mechanism_ref@1` validation, `export_model_discrepancy_cert`, `export_competing_ensemble`, `apply_falsification_feedback` |
| **4** | `discover.py` | 241 | `backends`, `canonical`, `catalog`, `diagram`, `ir`, `lean_kernel`, `repair`, `screen` | Budgeted multi-generation `run_discovery`, `StructuralEvaluator`, verified-only Pareto ranking, `export_discovery_artifacts` |
| **4** | `__init__.py` | 72 | *(lazy PEP 562)* | Top-level public exports and `__version__ = "1.0.0"` |

---

## 2. Open Chemical IR & Closed 11-Node Lean AST (`ir.py`, `canonical.py`, `units.py`)

All IR contracts inherit from `_Record(CanonicalMixin)` (frozen dataclasses with `slots=True`) and recursively coerce and type-validate every field via `freeze_as` at construction time. Floating-point values are rejected by `to_fraction`, guaranteeing deterministic canonical JSON (`sort_keys=True`, `separators=(",", ":")`, `allow_nan=False`) and SHA-256 digests invariant across hosts and `PYTHONHASHSEED` values.

### 2.1 Closed 11-Node `LeanTerm` Expression Grammar

Lean statement propositions are never built from free-form raw strings. Every `ProofObligation.lean_statement` and `BridgeLemma.wrapper_statement` is an immutable tree over exactly **11 typed AST nodes**:

| AST Node | Fields | Rendered Lean 4 Form |
| --- | --- | --- |
| `LeanVar` | `name: _Ident` | `<name>` |
| `LeanConst` | `fqn: _Fqn` | `<Module.Symbol>` |
| `LeanRat` | `p: int, q: int = 1` (reduced via `Fraction`, `q != 0`) | `(p)` or `(p / q : ℚ)` |
| `LeanApp` | `fn: LeanTerm, args: tuple[LeanTerm, ...]` | `(fn arg1 arg2 ...)` |
| `LeanBinOp` | `op: Literal["+","-","*","/","^","=","<","≤",">","≥","∧","∨","↔","→"]`, `lhs`, `rhs` | `(lhs op rhs)` |
| `LeanLam` | `binders: tuple[tuple[_Ident, LeanTerm], ...]` (nonempty), `body` | `(fun (x : T) ... => body)` |
| `LeanForall` | inherits `LeanLam` | `(∀ (x : T) ..., body)` |
| `LeanLet` | `name: _Ident, val: LeanTerm, body: LeanTerm` | `(let name := val; body)` |
| `LeanDimEq` | `lhs: Dimension7D, rhs: Dimension7D` | `(lhs.to_lean_expr() = rhs.to_lean_expr())` |
| `LeanTendstoAtTop` | `fn: LeanTerm, limit: LeanTerm` | `(Filter.Tendsto fn Filter.atTop (nhds limit))` |
| `LeanMemSet` | `value`, `kind: Literal["Ioi","Ioo","Ioc","Icc"]`, `lower`, `upper` | `(value ∈ Set.<kind> lower [upper])` |

Every `_Ident` is validated by `check_lean_ident` against `[A-Za-z][A-Za-z0-9_]*`, rejecting Lean keywords (`by`, `let`, `fun`, `forall`, `theorem`, `lemma`, `def`, `axiom`, `opaque`, `sorry`, `sorryAx`, `admit`, `macro`, `elab`, `syntax`, etc.) and reserved prefixes (`_audit`, `Lean`, `Mathlib`, `Init`, `Std`). Every `_Fqn` validates each dot-separated component.

### 2.2 Core System, Monotonicity, Proof & Discovery Contracts

- **Typed Ports & Dimensional Algebra (`TypedPort`, `LinearBound`, `Dimension7D`):** Each port declares `name`, `direction` (`"in"` / `"out"`), `quantity_kind`, 7-axis SI `Dimension7D(L, M, T, I, Theta, N, J)`, `carrier`, `bounds: LinearBound`, and `required`. `Dimension7D.to_lean_expr()` maps rational exponents directly to `Chemlib.Foundations.Units.base`.
- **Optional Stoichiometry & Constraints (`SpeciesDecl`, `ReactionDecl`, `DomainConstraint`, `CalibratedParameterSpec`):** `SpeciesDecl` validates every element symbol against the full 118-element IUPAC table with positive integer atom counts, plus integer `sites` and `charge`. `DomainConstraint` supports `affine_le`, `affine_eq`, `simplex_pool`, `conservation`, and `theorem_assumption` tagged with `ScaleLayer` and `source_kind`.
- **Monotonicity Metadata (`HypothesisRef`, `MonotoneEdgeSpec`, `BridgeLemma`):** `MonotoneEdgeSpec` declares directed monotonicity (`increasing` / `decreasing`, `pointwise_lt` / `fun_strictMono` / `fun_strictAnti` / `fun_strictMonoOn` / `fun_strictAntiOn`) over `domain_kind` (`univ`, `Ioi_zero`, `Ioo_zero_one`, `Ioc_zero_one`, `rat_interval`) and `codomain_kind` (`univ`, `Ioi_zero`, `Ioo_zero_one`), enforcing direction consistency and requiring an explicit `not_chainable_reason` whenever `chainable=False`.
- **Morphisms & Composed Systems (`ChemicalMorphism`, `CompositionOp`, `ComposedSystem`, `IntervalResidualSpec`):** `ComposedSystem` pairs named `ChemicalMorphism` nodes, sorted `Wire` tuples, optional species/parameters/bounds/constraints, `lineage: CompositionOp` (`seed`, `seq`, `par`, `loop`, `addition`, `substitution`, `crossover`), optional `IntervalResidualSpec`, and derived `bridges: tuple[BridgeLemma, ...]`.
  - **`ComposedSystem.structural_sha256()`** normalizes `name=""`, `lineage=CompositionOp("seed", (), (), "")`, `parameter_values=()`, and canonical wire order so topology-equivalent systems discovered via different operator sequences share an exact structural identity.
- **Proof & Discovery Records (`ProofObligation`, `ProofBundle`, `VerificationResult`, `RepairAttemptRecord`, `RepairReport`, `DiscoveryBudget`, `DiscoveryCandidateRecord`, `DiscoveryRun`, `SystemRef`, `EmpiricalDiscoveryOverlay`):**
  - `ProofObligation` assigns `tier: Literal["structural", "emergent_auto", "emergent_ref"]` and derives `statement_name = f"{theorem_name}_stmt"`.
  - `VerificationResult` enforces at construction time that `STATUS_CERT_VERIFIED` is illegal unless `canonical_regeneration_verified == True`.
  - `DiscoveryBudget` bounds `max_rounds`, `max_candidates`, `max_lean_compiles`, `max_repair_attempts`, `max_wall_sec`, and nested `interval_budget: Budget`.

---

## 3. Read-Only Three-Layout `.olean` Discovery (`lean_backend.py`)

`detect_lean_library_backend(formalchem_root, module_root_overrides=None)` discovers upstream compiled Lean libraries purely read-only without invoking `lake`:

1. **Three-Layout Precedence:**
   - Priority 1: `<root>/.lake/build/lib/lean/Chemlib.olean` (standalone `chemlib@v0.5.0`, `backend_kind="chemlib_v05"`, `root_namespace="Chemlib"`).
   - Priority 2: `<root>/.lake/packages/chemlib/.lake/build/lib/lean/Chemlib.olean` (split-repo `FormalChem` layout, `backend_kind="chemlib_v05"`, `root_namespace="Chemlib"`).
   - Priority 3: `<root>/.lake/build/lib/lean/ChemPaperLib.olean` (legacy `v0.4` layout, `backend_kind="chempaperlib_v04"`, `root_namespace="ChemPaperLib"`).
   - Fail-closed: if none exists—or if `ChemlibAlpha.olean` exists without `Chemlib.olean`—raise `FileNotFoundError`.
2. **Symlink-Safe Traversal:** Every directory open and regular-file read uses `os.O_NOFOLLOW` (`_directory`, `_file`), rejecting symbolic links and non-regular files.
3. **Auxiliary-Root Exclusion & Full-Path Collision Safety:** Reads `lakefile.toml` (falling back to `<root>.LintAll` when absent) to exclude non-library auxiliary targets (`LintAll`, test libraries, etc.). On `chemlib@v0.5.0`, this discovers all **136** compiled domain modules cleanly, preserving full logical paths to disambiguate colliding leaf names (such as dual `ArrheniusLaw` and `DetailedBalance` modules across subdomains).
4. **Cross-Directory Conflict Detection & Per-Module SHA-256 Anchoring:** If the same `(namespace, logical_module)` appears in multiple search directories with different SHA-256 digests, discovery raises `ValueError("conflicting compiled modules: ...")`. For every discovered module, `LeanLibraryBackend.module_olean_sha256(logical_module)` hashes its exact `.olean` file; `lean_kernel.py` writes `imported_module_olean_sha256` for every imported module into `certificate_manifest.json` alongside `core_olean_sha256` and optional `alpha_olean_sha256`.

---

## 4. Declarative Catalog, Composition, Screening & Diagrams

### 4.1 Morphism Catalog (`catalog.py`, `catalogs/chemlib_v05_core.yaml`)

- `_Loader(yaml.SafeLoader)` rejects duplicate YAML mapping keys during parsing.
- The bundled `chemlib_v05_core.yaml` defines **50 chemical morphisms** (36 primary laws + 14 connectors and specializations) covering **16 `chemlib` subdomains** (`analytical_chemistry`, `biochemistry`, `chemical_engineering`, `computational_chemistry`, `electrochemistry`, `environmental_and_geochemistry`, `kinetics`, `materials_and_solid_state`, `nuclear_and_radiochemistry`, `organic_and_inorganic`, `polymer_and_soft_matter`, `quantum_chemistry`, `spectroscopy_and_photochemistry`, `statistical_mechanics`, `surface_and_catalysis`, `thermodynamics`) and **36 compiled modules**, with 10 `MonotoneEdgeSpec` entries and 9 node-level `ProofObligation` entries.
- `MorphismCatalog` builds immutable inverted indices keyed by `(direction, Dimension7D, quantity_kind, carrier | None)` (`find_producers`, `find_consumers`) and port-signature equivalence classes (`compatible_substitutions`), plus `validate_against_backend(backend)` to confirm every referenced module and monotonicity theorem module exists in the compiled upstream library.

### 4.2 Compositional Operators & Multi-Hop `BridgeLemma` Synthesis (`compose.py`)

- `ports_compatible(src, dst)` verifies `("out", "in")` directionality, identical `(dimension, quantity_kind, carrier)`, and non-empty bound overlap (respecting strictness).
- Operators `seed_system`, `seq`, `par`, `addition`, `substitution`, and `crossover` preserve immutability, resolve node-name collisions deterministically, reject dual-driven inputs, reject ambiguous auto-serial wiring, and reject no-op `substitution`/`crossover` mutations (`Empty substitution` / `Empty crossover`).
- `derive_monotone_bridges(system)` traverses chains of length $\ge 2$ along wired `chainable=True` `MonotoneEdgeSpec` entries whose producer `codomain_kind` is accepted by the consumer `domain_kind` (`_accepts`). For each chain it synthesizes a complete `BridgeLemma` with flipped/preserved `net_direction` (`StrictMono`/`StrictAnti`/`StrictMonoOn`/`StrictAntiOn`), interior promotion for `Ioc_zero_one` $\to$ `Ioo_zero_one` where required by the frozen domain enum, `Set.MapsTo` range discharge via `codomain_lemma_fqn` (or node `chemlib_symbols`), and structured tactic steps ready for Tier 1 Lean verification.

### 4.3 Structural & Z3 `QF_LRA` Screening (`screen.py`)

`screen_system(system)` runs five deterministic checks and returns an immutable `ScreenReport`:
1. `screen:port_type`: port uniqueness, wire endpoint existence, 7D SI dimension/quantity/carrier equality, single-driver input enforcement.
2. `screen:stoichiometry`: when reactions are declared, verifies exact integer $E \cdot S = 0$ conservation across all declared IUPAC elements, surface `sites`, and electrical `charge`.
3. `screen:simplex_structure`: validates positive weights/RHS on `simplex_pool` constraints and verifies every reaction conserves each species-backed simplex pool inventory.
4. `screen:param_bounds`: checks assigned `parameter_values` against declared calibration and system bounds.
5. `screen:z3_linear_feasibility`: encodes port bounds, wire equalities, parameter bounds/values, calibration bounds, and `affine_le`/`affine_eq`/`simplex_pool` constraints in Z3 `QF_LRA` with `smt.core.minimize = True`, returning an exact minimal `unsat_core` on conflict.

### 4.4 Deterministic Wiring Diagrams (`diagram.py`)

`render_diagram(system)` produces `DiagramArtifacts(json_text, dot_text, svg_text, system_sha256)` using pure Python with zero external rendering dependencies—breaking feedback cycles in stable node order, color-coding domains deterministically from `sha256(domain_tag)`, highlighting `lineage.changed_node_ids`, and escaping XML/DOT control characters safely.

---

## 5. Lean `v4.36.0` Security Kernel, Proof Tiers & Sandboxed Repair (`lean_kernel.py`, `repair.py`)

### 5.1 Certificate Generation & Security Defenses

1. **Deduplicated Bundle Assembly (`build_proof_bundle`):** Collects structural wire-dimension obligations (`wire_<i>_dimensions` via `rfl`), optional `element_balanced` (`Foundations.Stoichiometry.ElementBalanced` via `decide`), all derived `BridgeLemma` obligations, all node obligations, and caller-supplied `extra_obligations`, deduplicating identical `(theorem_name, canonical_statement, required_modules)` entries.
2. **Import Reverse-Check & Lexical Safety Guard (`check_proof_source_safety`):**
   - Strips nested Lean block (`/- ... -/`) and line (`-- ...`) comments while tracking unclosed comment depth.
   - Extracts the contiguous import header and verifies that `Statement.lean` imports match `_imports(bundle, backend)` via `extract_logical_module`, while `Proof.lean` imports strictly `<Prefix>Statement` (plus optional statement imports only).
   - Rejects any non-declaration continuation after the import header (preventing multi-line import smuggling).
   - Permits only scoped `set_option maxHeartbeats <N> in` and rejects all occurrences of `"`, `` ` ``, `«`, `»`, `#`, `@[`, `set_option`, `macro`, `macro_rules`, `elab`, `elab_rules`, `syntax`, `attribute`, `unsafe`, `implemented_by`, `extern`, `opaque`, `axiom`, `run_cmd`, `run_tac`, `initialize`, `builtin_initialize`, `meta`, `run_meta`, `by_elab`, `do`, `native_decide`, `notation`, `declare_syntax_cat`, `command_elab`, and `include_str`.
3. **Read-Only Upstream Protection & Atomic Writes:** `generate_certificate` rejects any `cert_dir` inside `formalchem_root`, `../chemlib`, or `../FormalChem`, and atomically stages `Statement.lean`, `Proof.lean`, and `certificate_manifest.json` via a temporary directory and `Path.replace`.
4. **Isolated Verification & Exhaustive Kernel Audit (`verify_certificate`):**
   - Verifies pinned Lean `v4.36.0` toolchain (`preflight_lean_env`), enforces `O_NOFOLLOW` regular-file reads (`_read_source`), checks optional in-memory locks (`locked_statement_bytes`, `locked_manifest_bytes`), matches every manifest field including `imported_module_olean_sha256`, and requires byte-for-byte canonical regeneration (`verify_canonical_regeneration=True`).
   - Copies exact verified bytes into a fresh `tempfile.TemporaryDirectory` and invokes `lean -DautoImplicit=false -DrelaxedAutoImplicit=false`.
   - Runs `_audit_source` via `--json --stdin` to check:
     - Every declaration in both `stmtMod` and `proofMod` has zero `.axiomInfo` and zero `.opaqueInfo`;
     - Every `(theorem_name, statement_name)` pair has exact module ownership (`stmtMod` / `proofMod`), proposition sort `.sort .zero`, and exact `Expr.const sn []` theorem type binding;
     - `collectAxioms` over **every** local declaration in both modules is a subset of `{propext, Classical.choice, Quot.sound}`.
   - Classifies compile timeouts cleanly as `STATUS_CERT_NOT_RUN` (`not_run`).
5. **Proof Linting (`lint_proof_lean`):** Compiles exact `Proof.lean` bytes against freshly rendered canonical `Statement.lean` with `-Dweak.linter.mathlibStandardSet=true --json` and requires **0 warnings and 0 errors**.

### 5.2 Honest Two-Tier Proof Stratification & Dual-Mode Sandboxed Repair

| Proof Tier | IR `tier` Tag | Generation & Discharge Mechanism | Failure / Unproved Handling |
| --- | --- | --- | --- |
| **Tier 1 (Structural)** | `"structural"` | Synthesized directly from `ComposedSystem` (7D SI wire dimensions, optional `ElementBalanced`, multi-hop `BridgeLemma` chains, node structural laws); discharged automatically by structured tactics | Hard verification failure (`rejected_by_*`) |
| **Tier 2a (Emergent Algebraic)** | `"emergent_auto"` | Algebraic properties attached as `ProofObligation` with `hint_tactics` or repaired via `OfflineTacticProver` progressive tactic groups (`rfl`/`decide`/`norm_num`/`ring`, `positivity`/`linarith`/`nlinarith`, `field_simp`/`div_lt_div_iff₀`) | Repaired up to `max_repair_attempts`; otherwise rejected/excluded |
| **Tier 2b (Emergent Reference / LLM)** | `"emergent_ref"` | Deeper analysis obligations (e.g., calculus derivatives, asymptotic limits) starting from `by sorry`, discharged either by `statement_sha256`-locked reference proofs (`OfflineTacticProver` keyed strictly by exact `Statement.lean` SHA-256—a single-byte statement change invalidates the reference) or by pluggable `LLMProofRepairer` | `sorryAx` during axiom audit is classified in `discover.py` as `STATUS_CERT_NOT_PROVED` (`not_proved`) and strictly excluded from `pareto_front` |

`run_proof_repair_loop` (`repair.py`) holds an `O_NOFOLLOW` directory file descriptor (`directory_fd`) plus in-memory `stmt_bytes` and `manifest_bytes`, checks `os.path.samestat` and byte equality before and after every strategy invocation, writes candidate proofs via `O_WRONLY | O_EXCL | O_CREAT` + `os.replace`, verifies snapshots in a fresh temporary directory against the memory locks, and immediately returns `STATUS_REPAIR_TAMPER_REJECTED` if any locked file or sandbox directory changes.

---

## 6. Exact Rational Intervals, $n$-D Krawczyk & `FormalChemLab` Bridge

### 6.1 Pure-`Fraction` Interval Arithmetic (`intervals.py`)

- `Budget(max_bits=4096, max_leaves=512, max_depth=24, max_sec=60)` and `ContextVar`-scoped `IntervalWork` (`bounded`) ensure nested interval calls share a single resource envelope and fail closed with `BudgetExceeded` (`ArithmeticError`).
- `RatInterval` implements exact `Fraction` `+`, `-`, `*`, `/` (rejecting divisor intervals containing 0), integer powers, `intersect`, `hull`, `disjoint`, `gap`, `mid`, `width`, `contains`, and `outward_round(max_den=10**12)`.
- `sqrt_interval` uses integer `isqrt` with exact floor/ceiling verification; `log_rat_bounds` uses binary reduction $x = y \cdot 2^m$ and exact arctanh series remainder; `exp_rat_bounds` uses argument halving $r = |x| / 2^k$, Taylor series with certified geometric tail, repeated squaring, and **relative-scaled outward rounding for negative exponents** (`scale = 2^(-binary_exponent(reciprocal.lower))`) so steep negative exponents like $\exp(-100)$ retain tight relative enclosures without underflowing to `[0, 1/max_den]`.

### 6.2 General $n$-Dimensional Krawczyk & Neumann Sensitivities (`krawczyk.py`)

`solve_krawczyk(residual_and_jacobian, initial_box, *, param_jacobian=None, budget=Budget())` certifies unique roots over arbitrary $n$-dimensional closed rational boxes:
- Rejects cells immediately if any residual component excludes `0` or if $K(X)$ is disjoint from $X$.
- Computes an exact Gauss-Jordan midpoint inverse preconditioner $Y = J(m)^{-1}$, interval defect matrix $R = I - Y J(X)$, infinity-norm contraction bound $\rho = \|R\|_\infty$, and Krawczyk image $K(X) = m - Y F(m) + R (X - m)$.
- Certifies `certified_unique` on a leaf only when $\rho < 1$ and $K(X) \subset \operatorname{int}(X)$ strictly in every coordinate.
- When `param_jacobian` is supplied, encloses implicit sensitivities $dx/dp = \sum_{k \ge 0} R^k (-Y F_p)$ by summing the first two exact interval terms and enclosing the infinite tail with radius $\frac{\rho}{1 - \rho} \|R (-Y F_p)\|_\infty$.
- Bisects inconclusive cells along their widest axis until the entire `initial_box` is covered; returns `certified_unique` only if **exactly one** non-excluded leaf remains and is `certified_unique`, returning `excluded`, `inconclusive`, or `budget_exhausted` otherwise.

### 6.3 Open `system_ref@2` Contract & Read-Only Empirical Overlays (`lab_bridge.py`)

- Validates seven immutable JSON contracts: **`system_ref@2`** (open `domain_tag`, `system_ref_id = "fcg:" + system_sha256`, `producer_version`), historical **`mechanism_ref@1`** (read-only backward compatibility), `parameter_interval@1`, `observable_observation@1`, `model_discrepancy_cert@1`, `discrimination_task@1`, and `discrimination_result@1`.
- **Verbatim External Digests:** `validate_lab_contract` validates rational syntax without normalizing strings so `lab_canonical_sha256` hashes original external bytes (preserving `"2/4"` vs. `"1/2"`).
- **Strict Epistemic Boundaries:**
  - `export_model_discrepancy_cert` forbids `proof_status="verified"` when `checker_backend="python_interval"` or when `lean_certificate_path` is not an existing `.lean` file, and enforces exact 5-field validation for `vector_field_bound`.
  - `export_competing_ensemble` computes exact rational pairwise separation matrices across condition grids, selects the optimal witness condition, and sets `degenerate_separation=True` when all separations vanish.
  - `apply_falsification_feedback` produces an immutable `EmpiricalDiscoveryOverlay` with `certificates_untouched=True`, strictly separating `falsified_hard_bound` (re-verified disjointness against `hard_bound`), `inconsistent_at_coverage` (`expanded_uncertainty` / `standard_uncertainty`), `claimed_falsified_unverified`, `consistent`, and `not_evaluated`.

---

## 7. Pluggable Backends & Budgeted Multi-Generation Discovery (`backends.py`, `discover.py`)

### 7.1 Backends (`backends.py`)

- **`RuleBasedProposer`:** Zero domain branches. Iterates frontier systems, matches unwired inputs/outputs via `catalog.find_producers`/`find_consumers`, applies `addition`, `seq`, `substitution` (`catalog.compatible_substitutions`), and two-parent `crossover`, deduplicating by `canonical_sha256`.
- **`LLMProposer` & `ReplayLLMClient`:** Sends only canonical JSON catalog/frontier summaries and expects a JSON array of single-mutation plans (`addition`, `seq`, `substitution`, `crossover`) referencing registered catalog morphisms and frontier hashes; malformed JSON, unknown operations, unregistered morphisms, and incompatible ports are discarded without raising. `ReplayLLMClient` supports exact-prompt or sequential deterministic offline replay.
- **`RegistryEvaluatorBackend`:** Dispatches numeric `SimulationBackend` evaluations via node `semantics_ref` (rejecting ambiguity) and interval `solve` / `predict_observables` via `system.interval_spec.evaluator_ref`.

### 7.2 Multi-Generation Discovery Loop (`discover.py`)

`run_discovery(seeds, catalog, ...)` executes up to `budget.max_rounds` generations after round 0 (seeds):
1. Enforces hard limits on `max_candidates`, `max_lean_compiles` (via `_compile_admission` `ContextVar` around Lean subprocesses), `max_wall_sec` (monotonic clock plus main-thread `ITIMER_REAL` guard and subprocess timeouts), and `max_rounds`, recording the exact `stop_reason`.
2. Deduplicates candidates by `canonical_sha256`, tracks `unique_topologies` via `structural_sha256`, screens via `screen_system`, certifies via `_certify` (with optional `proof_strategy` repair up to `max_repair_attempts`), and evaluates via `evaluator` (default `StructuralEvaluator`: maximize domain `coverage`, minimize `complexity = |nodes| + |wires|`).
3. **Verified-Only Frontier Admission:** Candidates failing screening or Lean verification (including `not_proved`) never reach evaluation or `pareto_front`. Next-generation frontiers advance with newly passing unique topologies plus the current exact rational Pareto front.
4. `export_discovery_artifacts` writes `summary.json` and per-Pareto-candidate `diagram.{svg,dot,json}` deterministically after verifying every frontier digest.

---

## 8. Migration Summary: `v0.5.0` Archive Tag $\to$ `v1.0.0`

| Area | `v0.5.0` (Preserved at Tag `v0.5.0`) | `v1.0.0` (Current Open Architecture) |
| --- | --- | --- |
| **Core Package Footprint** | 26 modules (`9,901` lines) with 5 hardcoded mechanism families | 16 acyclic modules in 5 layers (`3,725` lines, `-62.4%`) |
| **Data & Unit Contracts** | `schema.py` (`MechanismGraph`, family-specific 35-theorem map) | `canonical.py` + `units.py` + `ir.py` (`ComposedSystem`, 11-node `LeanTerm` AST, `ProofBundle`) |
| **Domain Knowledge** | Hardcoded `her_models.py`, `oer_models.py`, `reactor_models.py`, `nh3_*_models.py` | Declarative `catalog.py` + `catalogs/chemlib_v05_core.yaml` (50 morphisms, 16 subdomains, 36 modules) + `backends.py` |
| **Lean Library Discovery** | Static 18-module registry + 16-module NH3 guard (`lean_backend.py`) | Zero-`lake` auto-discovery of all 136 `chemlib@v0.5.0` modules + per-module `.olean` SHA-256 |
| **Composition & Mutation** | `mutate.py` (`addition`, `substitution`, `crossover`) | `compose.py` (`seed_system`, `seq`, `par`, `addition`, `substitution`, `crossover`, `derive_monotone_bridges`) |
| **Lean Certificates** | `certificate.py`, `cert_multidomain.py`, `cert_nh3.py`, `cert_nh3_kernel.py` | Unified `lean_kernel.py` (Tier 1 structural + Tier 2a/2b emergent, lexical guard, `lint_proof_lean`) |
| **Proof Repair** | `repair.py` (`DiagnosticProofRepairer`) | `repair.py` (`OfflineTacticProver`, `LLMProofRepairer`, `O_NOFOLLOW` + memory byte lock) |
| **Interval & Krawczyk Engine** | `intervals.py` + `krawczyk_interval.py` + `uncertainty.py` + `joint_falsification.py` | `intervals.py` (relative-scaled negative `exp`) + general $n$-D `krawczyk.py` + `RegistryEvaluatorBackend` |
| **`FormalChemLab` Bridge** | `lab_bridge.py` (`mechanism_ref@1` + `@1` sidecars) | `lab_bridge.py` (`system_ref@2` + read-only historical `mechanism_ref@1` + `@1` sidecars) |
| **Verification Suite** | 7 `v0.1`–`v0.5` family benchmarks | 5 `v1_*` architecture, security, interval/lab, cross-domain discovery & LLM replay benchmarks + `examples/v1_open_discovery/run_v1_discovery.py` |
