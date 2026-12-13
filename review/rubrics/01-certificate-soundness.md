# Rubric 01 — Lean Certificate Soundness & Provenance

**Applies to:** `formalchemgen/certificate.py`, `formalchemgen/cert_multidomain.py`, `formalchemgen/cert_nh3.py`, `formalchemgen/lean_backend.py` (when present), `formalchemgen/repair.py`, `formalchemgen/schema.py`, and any PR touching Lean statement/proof templates, provenance manifests, or audit scripts.

---

## P0 Hard Blockers (Immediate Short-Circuit Reject)

### `01-P0-1`: Zero `sorry`, `sorryAx`, or `admit`
- Inspect all generated `Statement` and `Proof` Lean sources and any Tier B witness (`verify_disjointness_lean_witness`).
- **Fail (P0)** if `sorry`, `sorryAx`, or `admit` appears in any accepted proof or declaration, or if a benchmark skips Lean compilation while reporting `certificate_verified`.

### `01-P0-2`: Zero `native_decide`
- Inspect all generated Lean files and tactic templates for `native_decide` or `Lean.ofReduceBool` / `Lean.trustCompiler`.
- **Fail (P0)** if `native_decide` is introduced anywhere. Finite matrix, stoichiometric, and cycle checks must use kernel reduction (`decide`, `fin_cases`, `norm_num`, `linarith`, `ring`).

### `01-P0-3`: Standard Axioms Only & No Local `axiom` / `opaque`
- Verify that `_audit_source` in `formalchemgen/certificate.py` scans **every** declaration in both `statement_module` and `proof_module` (not just the top-level theorem names):
  - Rejects any `.axiomInfo` or `.opaqueInfo` declaration (`CHECK_CERT_FORBIDDEN_STATEMENT_DECL`).
  - Confirms exact module ownership (`owner sn == some stmtMod`, `owner n == some proofMod`), proposition sort (`.sort .zero`), and exact `Expr.const sn []` type binding (`CHECK_CERT_TYPE_BINDING_MISMATCH`).
  - Enforces `CollectAxioms` subset of `{propext, Classical.choice, Quot.sound}` (`axiom_profile == "standard_only"`).
- **Fail (P0)** if any non-standard axiom, local `axiom`/`opaque`, or weakened type-binding check is allowed.

### `01-P0-4`: Immutable `Statement` Hash Lock & Canonical Regeneration
- Verify that `verify_certificate` checks both:
  1. `statement_sha256` against `certificate_manifest.json`; and
  2. Byte-for-byte equality against fresh `render_statement_lean(expected_graph, prefix)` (`canonical_regeneration_verified == True` required for `STATUS_CERT_VERIFIED`).
- Verify that `run_proof_repair_loop` (`formalchemgen/repair.py`) locks statement and manifest bytes in memory, writes candidate proofs atomically via staging + `Path.replace()` without following symlinks, and returns `STATUS_REPAIR_TAMPER_REJECTED` upon any statement or manifest modification.
- **Fail (P0)** if `STATUS_CERT_VERIFIED` can be returned with skipped canonical regeneration, tampered statement/manifest bytes, or modified `ModelAssumptions`.

### `01-P0-5`: Graph-Driven Anti-Vacuity (No Hollow or Tautological Statements)
- Confirm that generated statements bind directly to the input `MechanismGraph` rather than proving ungrounded constants or vacuous `True` goals:
  - Stoichiometry matrices (`elemMatrix`, `stoichMatrix`) and `surfaceNet` / `fullNet` are synthesized directly from `graph.species` and `graph.all_reactions()`.
  - Zero-cycle graphs (e.g., HER `LangmuirTafel`, or NH3 graphs containing only `R1`/`R2` or `H1`/`H2`/`HER` without a productive `N2 -> 2 NH3` cycle) are rejected rather than certified with trivial statements.
  - Wired graphs emit concrete `Dimension7D` equalities for every wire plus family physical bridge identities.
  - Dual-site NH3 graphs (`metal_lattice_mvk`, `metal_cage_electride`, `alloy_sei`) prove `LinearIndependent ℤ ![w0, w1]` over both disjoint site pools.
- **Fail (P0)** if a theorem statement reduces to `True` when wires/steps exist, decouples from `graph`, or accepts a non-productive cycle.

### `01-P0-6`: Upstream Provenance & `ChemlibAlpha.olean` Hash Anchoring
- Confirm `preflight_lean_env` verifies the pinned Lean toolchain (`4.36.0`) and upstream `.lake/build/lib/lean` sentinels without invoking `lake`.
- Under `v0.4` (`ChemPaperLib.olean`), `_PROVENANCE` (`formalchem_commit`, `formalchem_dirty`, `lean_toolchain`, `lake_manifest_sha256`, `chempaperlib_olean_sha256`) must remain byte-compatible and verified strictly against `certificate_manifest.json`.
- Under `v0.5` (`Chemlib.olean` + `ChemlibAlpha.olean`):
  - Presence of `ChemlibAlpha.olean` without `Chemlib.olean` must fail closed (`FileNotFoundError`).
  - Whenever `ChemlibAlpha.olean` is present/used, `chemlib_alpha_olean_sha256` must be written to `certificate_manifest.json` and strictly checked by `verify_certificate` so Alpha `.olean` drift cannot pass undetected.
- **Fail (P0)** if Alpha `.olean` provenance is unanchored under `v0.5` or if `v0.4` manifest/statement bytes drift silently.

### `01-P0-7`: Preservation of NH3 16-Module Narrow Whitelist
- Confirm that NH3 certificate generation (`formalchemgen/cert_nh3.py`) and verification (`benchmarks/v04_nh3_synthesis_benchmark.py`) continue enforcing the 16-module narrow guard (`ALLOWED_MODULES` / `NH3_ALLOWED_LOGICAL_MODULES`), explicitly excluding `SurfaceAndCatalysis.LangmuirIsotherm` and `ChemicalEngineering.Reactors`.
- **Fail (P0)** if a global 18-module registry is accidentally substituted into the NH3 import check.

---

## P1 Material Risks (Fix Before Merge)

### `01-P1-1`: `weak.linter.mathlibStandardSet` Zero Warnings on Generated `Proof.lean`
- Because `_lean_run` executes with `-DautoImplicit=false -DrelaxedAutoImplicit=false` and warnings do not trigger a non-zero exit code, verify generated `Proof.lean` files across all modified mechanism families with explicit:
  ```bash
  lean -DautoImplicit=false -DrelaxedAutoImplicit=false -Dweak.linter.mathlibStandardSet=true ...
  ```
- Inspect combined `stdout` + `stderr` for **0 warnings and 0 errors on `Proof.lean`**.
- **Frozen `Statement.lean` boundary:** Existing `v0.4` `Statement.lean` files are byte-frozen to preserve `statement_sha256` and may retain pre-existing style hints (such as `linter.style.longLine`); record those statement hints transparently rather than reformatting frozen `Statement.lean` bytes.

### `01-P1-2`: Proof-Repair & Benchmark Anchor Stability
- When refactoring `Proof.lean` templates (e.g., to clear linter warnings), confirm preservation of:
  1. Column-0 `theorem` block boundaries parsed by `formalchemgen/repair.py:_theorem_blocks`;
  2. The HER proof substring anchor `"intro eta\n  constructor"` required by `benchmarks/mutation_benchmark.py`;
  3. Frozen NH3 proof byte comparison in `formalchemgen/certificate.py`.

### `01-P1-3`: Build Directory Isolation
- Confirm `verify_certificate` copies inspected source bytes into a fresh `tempfile.TemporaryDirectory` before invoking `lean`, ensuring stale `.olean` files in `cert_dir` cannot contaminate verification.

---

## P2 Quality Checks
- Compound `open` lines parameterize only root-prefixed tokens without rewriting bare sub-namespace tokens.
- Failure codes (`CHECK_CERT_*`, `STATUS_CERT_*`) remain specific and deterministic across failure stages.
