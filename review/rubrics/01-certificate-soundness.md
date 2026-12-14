# Rubric 01 — Certificate Soundness, Lexical Guards & Provenance (`v1.0.0`)

**Applies to:** `formalchemgen/canonical.py`, `formalchemgen/ir.py`, `formalchemgen/lean_backend.py`, `formalchemgen/lean_kernel.py`, `formalchemgen/repair.py`, `formalchemgen/discover.py`, `benchmarks/v1_kernel_security_benchmark.py`, `benchmarks/v1_llm_replay_benchmark.py`, and any PR touching Lean AST rendering, provenance manifests, lexical guards, or repair sandboxes.

---

## P0 Hard Blockers (Immediate Short-Circuit Reject)

### `01-P0-1`: Closed 11-Node `LeanTerm` AST & Construction-Time Anti-Injection
- Verify that every Lean statement proposition (`ProofObligation.lean_statement`, `BridgeLemma.wrapper_statement`) is constructed exclusively from the closed 11-node `LeanTerm` union in `formalchemgen/ir.py` (`LeanVar`, `LeanConst`, `LeanRat`, `LeanApp`, `LeanBinOp`, `LeanLam`, `LeanForall`, `LeanLet`, `LeanDimEq`, `LeanTendstoAtTop`, `LeanMemSet`)—zero raw unvalidated Lean strings.
- Confirm `check_lean_ident` (`formalchemgen/canonical.py`) enforces `[A-Za-z][A-Za-z0-9_]*`, rejects Lean keywords (`sorry`, `sorryAx`, `admit`, `axiom`, `opaque`, `macro`, `elab`, `syntax`, `theorem`, `def`, etc.), and rejects forbidden prefixes (`_audit`, `Lean`, `Mathlib`, `Init`, `Std`).
- **Fail (P0)** if raw string interpolation bypasses the 11-node AST or if invalid identifiers can be constructed on IR records.

### `01-P0-2`: Import Reverse-Check & Lexical Safety Guard (`check_proof_source_safety`)
- Verify that `_imports(bundle, backend)` in `formalchemgen/lean_kernel.py` reverse-checks every rendered import line via `extract_logical_module` against `bundle.imported_modules`, and that `verify_certificate` runs `check_proof_source_safety` on **both** `Statement.lean` and `Proof.lean`.
- Confirm `check_proof_source_safety`:
  1. Properly strips nested `/- ... -/` and `--` comments while rejecting unclosed comments;
  2. Extracts the contiguous import header, rejects stray `import` tokens or non-declaration continuations after the header, and enforces exact expected/optional import sets (`STATUS_CERT_IMPORT_MISMATCH`);
  3. Permits only scoped `set_option maxHeartbeats <N> in` and rejects `"`, `` ` ``, `«`, `»`, `#`, `@[`, `set_option`, `macro`, `macro_rules`, `elab`, `elab_rules`, `syntax`, `attribute`, `unsafe`, `implemented_by`, `extern`, `opaque`, `axiom`, `run_cmd`, `run_tac`, `initialize`, `builtin_initialize`, `meta`, `run_meta`, `by_elab`, `do`, `native_decide`, `notation`, `declare_syntax_cat`, `command_elab`, and `include_str` (`STATUS_CERT_FORBIDDEN_DECL`).
- **Fail (P0)** if extra imports, macros, custom syntax, `unsafe`, `native_decide`, or non-whitelisted `set_option` directives can pass into Lean compilation.

### `01-P0-3`: Standard Three Axioms Only, Module Ownership & Exact `Expr.const` Type Binding
- Verify that `_audit_source` in `formalchemgen/lean_kernel.py` inspects **every** declaration in both `stmtMod` and `proofMod`:
  - Rejects any `.axiomInfo` or `.opaqueInfo` declaration (`STATUS_CERT_FORBIDDEN_DECL`);
  - Confirms exact module ownership (`owner sn == some stmtMod`, `owner n == some proofMod`), proposition sort (`.sort .zero`), and exact `Expr.const sn []` type binding (`STATUS_CERT_TYPE_BINDING`);
  - Runs `collectAxioms` on every local declaration in both modules and rejects any axiom outside `{propext, Classical.choice, Quot.sound}` (`STATUS_CERT_AXIOM_AUDIT`), including `sorryAx`, `Lean.ofReduceBool`, and `Lean.trustCompiler`.
- **Fail (P0)** if `sorry`, `admit`, `native_decide`, local `axiom`/`opaque`, or weakened type binding can achieve `STATUS_CERT_VERIFIED`.

### `01-P0-4`: Per-Module `.olean` SHA-256 & Upstream Provenance Anchoring
- Confirm `detect_lean_library_backend` (`formalchemgen/lean_backend.py`) uses `O_NOFOLLOW` traversal, rejects missing core sentinels (including `ChemlibAlpha.olean` without `Chemlib.olean`), rejects cross-directory `.olean` digest conflicts, and computes per-module digests via `module_olean_sha256`.
- Confirm `_manifest` and `verify_certificate` (`formalchemgen/lean_kernel.py`) anchor and verify **all** provenance hashes: `core_olean_sha256`, optional `alpha_olean_sha256`, `lake_manifest_sha256`, `lean_toolchain` (`leanprover/lean4:v4.36.0`), `statement_sha256`, and `imported_module_olean_sha256` for every imported module (verified by the drift test in `benchmarks/v1_kernel_security_benchmark.py`).
- **Fail (P0)** if modifying a single imported `.olean` file while keeping `Chemlib.olean` and `Statement.lean` unchanged is not rejected with `STATUS_CERT_HASH_LOCK`.

### `01-P0-5`: In-Memory Byte Locks, Canonical Regeneration & Symlink Rejection
- Confirm `verify_certificate` enforces `verify_canonical_regeneration == True` (and `VerificationResult._validate` forbids `STATUS_CERT_VERIFIED` without `canonical_regeneration_verified=True`), reads files strictly via `_read_source` (`O_NOFOLLOW` + regular-file `S_ISREG` check), and checks `locked_statement_bytes` and `locked_manifest_bytes`.
- Confirm `run_proof_repair_loop` (`formalchemgen/repair.py`) locks `stmt_bytes` and `manifest_bytes` in memory, holds an `O_NOFOLLOW` directory descriptor checked with `os.path.samestat`, stages candidate proofs via `O_WRONLY | O_EXCL | O_CREAT` + `os.replace`, and returns `STATUS_REPAIR_TAMPER_REJECTED` on any statement, manifest, or directory mutation (verified by `benchmarks/v1_llm_replay_benchmark.py`).
- Confirm `OfflineTacticProver` matches whole-source references strictly by exact `Statement.lean` SHA-256 (one-byte statement change invalidates the reference).
- **Fail (P0)** if symlinks are accepted, canonical regeneration is bypassable, or mid-repair statement mutation is not rejected.

### `01-P0-6`: `not_proved` Excluded from Verified Pareto Front
- Confirm that in `formalchemgen/discover.py`, when `verify_certificates=True`, unproved Tier 2b obligations (`sorryAx` in axiom audit) are classified honestly as `STATUS_CERT_NOT_PROVED` (`not_proved`), never enter evaluation, and never appear in `DiscoveryRun.pareto_front` (verified by `benchmarks/v1_llm_replay_benchmark.py`).
- **Fail (P0)** if an unproved or timed-out (`STATUS_CERT_NOT_RUN`) candidate enters `pareto_front` when `verify_certificates=True`.

---

## P1 Material Risks (Fix Before Merge)

### `01-P1-1`: `weak.linter.mathlibStandardSet` Zero Warnings on Generated `Proof.lean`
- Confirm `lint_proof_lean(cert_dir, bundle, formalchem_root=...)` returns `(True, ())` (**0 warnings and 0 errors**) across `benchmarks/v1_kernel_security_benchmark.py`, `benchmarks/v1_catalog_compose_screen_benchmark.py`, and all 6 certified cross-domain studies in `benchmarks/v1_cross_domain_discovery_benchmark.py`.
- Confirm `lint_proof_lean` re-checks `check_proof_source_safety` and canonical `Statement.lean` equality before running `lean -Dweak.linter.mathlibStandardSet=true --json`.

### `01-P1-2`: Isolated Build Directory & Timeout Classification
- Confirm `verify_certificate` compiles verified bytes inside a fresh `tempfile.TemporaryDirectory` so stale `.olean` files in `cert_dir` cannot contaminate verification.
- Confirm compile timeouts return `STATUS_CERT_NOT_RUN` (`not_run`) rather than an uncaught exception or misleading compile failure (verified by `benchmarks/v1_kernel_security_benchmark.py`).

---

## P2 Quality Checks
- Failure codes (`STATUS_CERT_*`, `CHECK_CERT_*`, `STATUS_REPAIR_*`) remain deterministic and specific across every verification stage.
- Proof formatting line-wrapping in `render_initial_proof_lean` preserves column-0 `theorem` headers parsed by `formalchemgen/repair.py:_blocks`.
