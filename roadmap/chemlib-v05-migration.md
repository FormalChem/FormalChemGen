# `Chemlib` `v0.5.0` Migration Roadmap

- **Status:** `completed` (completed in `FormalChemGen v1.0.0`)
- **Completed Baseline:** Full cutover to published [**FormalChem/chemlib (`v0.5.0`)**](https://github.com/FormalChem/chemlib) with zero-`lake` discovery of all **136 compiled modules**, per-module `.olean` SHA-256 anchoring, three-layout compatibility (standalone `chemlib`, split-repo `.lake/packages/chemlib`, legacy `v0.4` `ChemPaperLib`), 0-warning `mathlibStandardSet` linting, and retirement of all legacy static `ChemPaperLib.*` string references.
- **Ecosystem Note:** `FormalChemGen` is a Python package (`pyproject.toml`), not a Lean Lake library. It consumes prebuilt `.olean` artifacts from `FormalChem/chemlib@v0.5.0` strictly read-only without invoking `lake`.

---

## 1. Completion Summary (`v1.0.0`)

The migration from the monolithic `v0.4` `ChemPaperLib` namespace to standalone **`FormalChem/chemlib@v0.5.0`** is complete:

1. **Zero-`lake` Discovery of All 136 Compiled Modules (`formalchemgen/lean_backend.py`):**
   - Replaced the static 18-module registry and 16-module NH3 whitelist from `v0.5.0` with automatic read-only `.olean` tree discovery via `O_NOFOLLOW` directory/file traversal.
   - Reads `lakefile.toml` (falling back to `<root>.LintAll` when absent) to exclude auxiliary non-library targets (`LintAll`, etc.), discovering all **136** compiled `chemlib@v0.5.0` domain modules cleanly.
   - Preserves full logical module paths to eliminate leaf-name collisions (e.g., dual `ArrheniusLaw` and `DetailedBalance` modules across subdomains) and rejects cross-directory `.olean` digest conflicts.
2. **Three-Layout Compatibility & Optional `ChemlibAlpha` Anchoring:**
   - Priority 1: `<root>/.lake/build/lib/lean/Chemlib.olean` (standalone `chemlib@v0.5.0`).
   - Priority 2: `<root>/.lake/packages/chemlib/.lake/build/lib/lean/Chemlib.olean` (split-repo `FormalChem` layout).
   - Priority 3: `<root>/.lake/build/lib/lean/ChemPaperLib.olean` (legacy `v0.4` fallback).
   - Fail-closed rejection whenever none exists or when `ChemlibAlpha.olean` exists without `Chemlib.olean`. When `ChemlibAlpha.olean` is present, its digest (`alpha_olean_sha256`) is anchored in `certificate_manifest.json`.
3. **Per-Module `.olean` SHA-256 Anchoring (`formalchemgen/lean_kernel.py`):**
   - `certificate_manifest.json` now records `imported_module_olean_sha256` for **every** imported module alongside `core_olean_sha256`, optional `alpha_olean_sha256`, `lake_manifest_sha256`, and `lean_toolchain` (`leanprover/lean4:v4.36.0`).
   - Verified by the per-module drift negative test in `benchmarks/v1_kernel_security_benchmark.py`.
4. **Declarative Catalog Built Directly on `chemlib@v0.5.0` (`formalchemgen/catalogs/chemlib_v05_core.yaml`):**
   - Encodes 50 chemical morphisms across 16 `chemlib` subdomains and 36 compiled modules, validated directly against `LeanLibraryBackend` in `benchmarks/v1_catalog_compose_screen_benchmark.py`.
5. **Complete Retirement of the 6 Legacy `ChemPaperLib.*` Reference Strings (Former Phase 4b):**
   - During `v0.5.0`, six static `ChemPaperLib.*` provenance strings were preserved to avoid silent digest drift on the legacy five-family schemas.
   - As part of the explicit **`v0.5.0 → v1.0.0` Major Tier A contract migration** documented in [GOVERNANCE.md](../GOVERNANCE.md), those legacy five-family modules and their six `ChemPaperLib.*` strings were cleanly retired from the `v1.0.0` core (remaining permanently archived and reproducible at git tag `v0.5.0`). All `v1.0.0` catalog entries and IR terms reference `chemlib@v0.5.0` modules cleanly via `lean_backend.py`.

---

## 2. Root Resolution Precedence (`resolve_formalchem_root`)

`formalchemgen/lean_kernel.py:resolve_formalchem_root` resolves the upstream Lean library root in exact order:
1. Explicit `formalchem_root` argument / `--formalchem-root` CLI flag;
2. `CHEMLIB_ROOT` environment variable;
3. `FORMALCHEM_ROOT` environment variable;
4. Adjacent sibling `../chemlib` when `../chemlib/.lake/build/lib/lean/Chemlib.olean` exists;
5. Fallback to adjacent sibling `../FormalChem`.

---

## 3. Completed Cutover Checklist

- [x] **Phase 1 — Dual-Root Abstraction:** Landed `formalchemgen/lean_backend.py` with read-only root detection and import qualification.
- [x] **Phase 2 — Synthetic Layout & Conflict Verification:** Verified all three layouts (`Chemlib`, `.lake/packages/chemlib`, `ChemPaperLib`), fail-closed missing-core rejection, and cross-directory `.olean` conflict rejection (`benchmarks/v1_catalog_compose_screen_benchmark.py`).
- [x] **Phase 3 — Generated `Proof.lean` Linter Cleanliness:** Verified `lint_proof_lean` (`-Dweak.linter.mathlibStandardSet=true --json`) passes with **0 warnings and 0 errors** across `benchmarks/v1_kernel_security_benchmark.py`, `benchmarks/v1_catalog_compose_screen_benchmark.py`, and all 6 certified cross-domain studies in `benchmarks/v1_cross_domain_discovery_benchmark.py`.
- [x] **Phase 4a — Live `chemlib@v0.5.0` Cutover & 136-Module Auto-Discovery:** Verified zero-`lake` discovery of all 136 compiled `chemlib@v0.5.0` modules, `LintAll` exclusion, full-path leaf-name collision safety (`ArrheniusLaw`, `DetailedBalance`), and per-module `imported_module_olean_sha256` drift detection.
- [x] **Phase 4b — Retirement of Legacy Static `ChemPaperLib.*` References:** Completed via the `v1.0.0` Major Tier A migration (with `v0.5.0` archived intact at tag `v0.5.0`), eliminating all legacy static `ChemPaperLib.*` strings from the active `v1.0.0` codebase.
