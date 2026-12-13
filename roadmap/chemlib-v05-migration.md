# `Chemlib` `v0.5` Zero-Breakage Migration Roadmap

- **Status:** `phase-4-verified`
- **Target Baseline:** `FormalChemGen` `v0.4.1` (consuming `FormalChem` `v0.4` `ChemPaperLib`) → `FormalChemGen` `v0.5.0` consuming published [**FormalChem/chemlib (`v0.5.0`)**](https://github.com/FormalChem/chemlib) (`Chemlib` core + optional `ChemlibAlpha` incubation) with seamless split-repo (`FormalChem/.lake/packages/chemlib`) and legacy `v0.4` (`ChemPaperLib`) compatibility
- **Ecosystem Note:** `FormalChemGen` is a Python package (`pyproject.toml`), not a Lean Lake library, so it does not publish directly to Lean Reservoir. Instead, it maintains read-only compatibility with prebuilt `.olean` artifacts from `FormalChem/chemlib@v0.5.0`.

---

## 1. Upstream Transition Context

The upstream Lean 4 chemistry foundation has transitioned from the monolithic `v0.4` repository to a split core-library and paper-suite architecture:

1. **`v0.4` (Frozen Legacy Baseline):** All chemistry modules resided in [**FormalChem/FormalChem**](https://github.com/FormalChem/FormalChem) under the single root namespace `ChemPaperLib` with root sentinel `.lake/build/lib/lean/ChemPaperLib.olean`.
2. **`v0.5.0` (Published Standalone Library [**FormalChem/chemlib**](https://github.com/FormalChem/chemlib)):** Core reusable chemistry foundations are published in `FormalChem/chemlib@v0.5.0` with empty root facades (`Chemlib.lean`, `ChemlibAlpha.lean`; downstream consumers import concrete module paths directly):
   - **`Chemlib`** (`Chemlib.olean`): Stable core mathematical chemistry foundations. Verified against upstream `catalog/v05_module_map.json` (`schema_version: 2`, `compat_tag: "v0.4.0"`) and `catalog/v05_fqn_map.json`, **all `18/18` logical modules consumed or reserved by `FormalChemGen` map to `repo: "chemlib"` under the `Chemlib.*` core namespace** (zero `ChemlibAlpha` dependency).
   - **`ChemlibAlpha`** (`ChemlibAlpha.olean`): Incubating domain modules whose theorem statements or organization may still evolve prior to promotion into `Chemlib`. `FormalChemGen`'s `lean_backend.py` retains fail-closed `ChemlibAlpha.olean` SHA-256 anchoring and override support in case future incubating modules are consumed.
   - **Paper-Suite Boundary (`FormalChem/FormalChem`):** Paper-specific modules remain in `FormalChem/FormalChem` (which depends on `chemlib` under `.lake/packages/chemlib`). In particular, `formalchemgen/cert_nh3_kernel.py` imports `Papers.NH3SynthesisDeepTheory.Statement` from `FormalChem/FormalChem`; this paper-suite dependency is outside the `chemlib` core namespace migration scope.

To guarantee **zero rework** and **zero breakage** of existing `v0.4.1` manifests, hashes, and benchmarks, `FormalChemGen` decouples logical module names from root namespace prefixes via a read-only backend adapter (`formalchemgen/lean_backend.py`).

---

## 2. Complete Upstream Module Inventory (`15` Imported + `3` NH3 Reserved)

`FormalChemGen` strictly distinguishes two module scopes that **must never be conflated**:

- **Global 18-Module Logical Registry (`KNOWN_LOGICAL_MODULES`):** All 15 modules currently imported across the five mechanism families plus the 3 modules reserved in the NH3 whitelist.
- **NH3-Specific 16-Module Narrow Guard (`NH3_ALLOWED_LOGICAL_MODULES` / `cert_nh3.ALLOWED_MODULES`):** Enforced by `formalchemgen/cert_nh3.py` and `benchmarks/v04_nh3_synthesis_benchmark.py`. It explicitly **excludes** `SurfaceAndCatalysis.LangmuirIsotherm` and `ChemicalEngineering.Reactors`. The global 18-module registry must **never** be used to relax this 16-module NH3 guard.

All `18/18` entries below have been verified directly against `FormalChem/chemlib@v0.5.0` `catalog/v05_module_map.json` (`schema_version: 2`) and `catalog/v05_fqn_map.json`: every module resolves to `repo: "chemlib"` and `Chemlib.<logical_module>`, with **0** modules in `ChemlibAlpha`.

### 2.1 Actively Imported Modules (`15`)

| # | Logical Module Name | Consuming Files & Families | In NH3 16-Module Guard? | `v0.4` Import | Confirmed `v0.5.0` Root (`FormalChem/chemlib`) |
| --- | --- | --- | --- | --- | --- |
| 1 | `Foundations.Units` | `certificate.py` (HER), `cert_multidomain.py` (OER, Reactor), `cert_nh3.py` (NH3 thermal & electro) | Yes | `ChemPaperLib.Foundations.Units` | `Chemlib` (`Chemlib.Foundations.Units`) |
| 2 | `Foundations.Stoichiometry` | `certificate.py` (HER), `cert_multidomain.py` (OER, Reactor), `cert_nh3.py` (NH3 thermal & electro) | Yes | `ChemPaperLib.Foundations.Stoichiometry` | `Chemlib` (`Chemlib.Foundations.Stoichiometry`) |
| 3 | `Composition.PetriNet` | `certificate.py` (HER), `cert_multidomain.py` (OER, Reactor), `cert_nh3.py` (NH3 thermal & electro) | Yes | `ChemPaperLib.Composition.PetriNet` | `Chemlib` (`Chemlib.Composition.PetriNet`) |
| 4 | `Composition.PlaceInvariants` | `certificate.py` (HER), `cert_multidomain.py` (OER, Reactor), `cert_nh3.py` (NH3 thermal & electro) | Yes | `ChemPaperLib.Composition.PlaceInvariants` | `Chemlib` (`Chemlib.Composition.PlaceInvariants`) |
| 5 | `Composition.TInvariants` | `certificate.py` (HER), `cert_multidomain.py` (OER, Reactor), `cert_nh3.py` (NH3 thermal & electro) | Yes | `ChemPaperLib.Composition.TInvariants` | `Chemlib` (`Chemlib.Composition.TInvariants`) |
| 6 | `Composition.OpenNetworks` | `cert_multidomain.py` (OER) | Yes | `ChemPaperLib.Composition.OpenNetworks` | `Chemlib` (`Chemlib.Composition.OpenNetworks`) |
| 7 | `Composition.WiringDiagrams` | `cert_multidomain.py` (CatalyticReactor) | Yes | `ChemPaperLib.Composition.WiringDiagrams` | `Chemlib` (`Chemlib.Composition.WiringDiagrams`) |
| 8 | `Kinetics.ArrheniusLaw` | `cert_multidomain.py` (OER, Reactor), `cert_nh3.py` (NH3 thermal) | Yes | `ChemPaperLib.Kinetics.ArrheniusLaw` | `Chemlib` (`Chemlib.Kinetics.ArrheniusLaw`) |
| 9 | `Electrochemistry.ButlerVolmer` | `certificate.py` (HER), `cert_multidomain.py` (OER), `cert_nh3.py` (NH3 electro) | Yes | `ChemPaperLib.Electrochemistry.ButlerVolmer` | `Chemlib` (`Chemlib.Electrochemistry.ButlerVolmer`) |
| 10 | `Electrochemistry.NernstEquation` | `cert_multidomain.py` (OER), `cert_nh3.py` (NH3 electro) | Yes | `ChemPaperLib.Electrochemistry.NernstEquation` | `Chemlib` (`Chemlib.Electrochemistry.NernstEquation`) |
| 11 | `SurfaceAndCatalysis.Simplex` | `certificate.py` (HER), `cert_multidomain.py` (OER), `cert_nh3.py` (NH3 thermal & electro) | Yes | `ChemPaperLib.SurfaceAndCatalysis.Simplex` | `Chemlib` (`Chemlib.SurfaceAndCatalysis.Simplex`) |
| 12 | `SurfaceAndCatalysis.LangmuirIsotherm` | `cert_multidomain.py` (CatalyticReactor) | **No** (excluded) | `ChemPaperLib.SurfaceAndCatalysis.LangmuirIsotherm` | `Chemlib` (`Chemlib.SurfaceAndCatalysis.LangmuirIsotherm`) |
| 13 | `SurfaceAndCatalysis.FowlerGuggenheim` | `cert_nh3.py` (NH3 thermal & Tier B witness `cert_nh3.py:416`) | Yes | `ChemPaperLib.SurfaceAndCatalysis.FowlerGuggenheim` | `Chemlib` (`Chemlib.SurfaceAndCatalysis.FowlerGuggenheim`) |
| 14 | `SurfaceAndCatalysis.MarsVanKrevelen` | `cert_nh3.py` (NH3 thermal `metal_lattice_mvk`) | Yes | `ChemPaperLib.SurfaceAndCatalysis.MarsVanKrevelen` | `Chemlib` (`Chemlib.SurfaceAndCatalysis.MarsVanKrevelen`) |
| 15 | `ChemicalEngineering.Reactors` | `cert_multidomain.py` (CatalyticReactor) | **No** (excluded) | `ChemPaperLib.ChemicalEngineering.Reactors` | `Chemlib` (`Chemlib.ChemicalEngineering.Reactors`) |

### 2.2 NH3 Whitelist-Reserved Modules (`3`)

These three modules are present in `cert_nh3.ALLOWED_MODULES` (bringing the NH3 narrow guard to `13 + 3 = 16` modules and the global registry to `15 + 3 = 18`) and are confirmed in `FormalChem/chemlib@v0.5.0` core for upcoming NH3 extensions:

| # | Logical Module Name | Reservation Context | In NH3 16-Module Guard? | `v0.4` Import | Confirmed `v0.5.0` Root (`FormalChem/chemlib`) |
| --- | --- | --- | --- | --- | --- |
| 16 | `SurfaceAndCatalysis.TemkinIsotherm` | `cert_nh3.ALLOWED_MODULES` (NH3 adsorption isotherm extension) | Yes | `ChemPaperLib.SurfaceAndCatalysis.TemkinIsotherm` | `Chemlib` (`Chemlib.SurfaceAndCatalysis.TemkinIsotherm`) |
| 17 | `OrganicAndInorganic.KineticIsotopeEffect` | `cert_nh3.ALLOWED_MODULES` (NH3 H2/D2 & 14N/15N KIE formalization) | Yes | `ChemPaperLib.OrganicAndInorganic.KineticIsotopeEffect` | `Chemlib` (`Chemlib.OrganicAndInorganic.KineticIsotopeEffect`) |
| 18 | `Thermodynamics.ActivityCoefficients` | `cert_nh3.ALLOWED_MODULES` (non-ideal activity/fugacity bridge) | Yes | `ChemPaperLib.Thermodynamics.ActivityCoefficients` | `Chemlib` (`Chemlib.Thermodynamics.ActivityCoefficients`) |

> **Deep NH3 Paper-Suite Note:** `formalchemgen/cert_nh3_kernel.py` imports `Papers.NH3SynthesisDeepTheory.Statement`, which stays in the `FormalChem/FormalChem` paper suite rather than `FormalChem/chemlib` and is therefore outside the `18`-module `chemlib` namespace migration inventory above.

---

## 3. Non-Import Provenance String References (`6` Sites)

Beyond Lean `import` and `open` directives, `FormalChemGen` stores **six** `ChemPaperLib.*` string literals inside `AssumedConstraint.reference` metadata. Because `AssumedConstraint` fields are serialized into `MechanismGraph.canonical_sha256()` (`graph_sha256`) and `structural_sha256(graph)`, **these six strings were deliberately preserved during Phase 4a**—changing them alters frozen graph digests and therefore constitutes a **Tier 3** schema migration under [DECISION_MAKING.md](../DECISION_MAKING.md) (tracked below as Phase 4b).

| # | File & Line | `AssumedConstraint` ID | `source_kind` | Exact String Reference (`v0.4.1` / `v0.5.0` Compat) | Digest Impact |
| --- | --- | --- | --- | --- | --- |
| 1 | `formalchemgen/schema.py:294` | `H2_butler_volmer_ratio` (`BV_RATIO`) | `derived_theorem` | `"ChemPaperLib.Electrochemistry.bv_ratio"` | Affects HER, OER, and NH3 electro `graph_sha256` & `structural_sha256` |
| 2 | `formalchemgen/oer_models.py:56` | `H1_nernst_reference` | `derived_theorem` | `"ChemPaperLib.Electrochemistry.NernstEquation.nernst_at_unit_quotient"` | Affects OER `graph_sha256` & `structural_sha256` |
| 3 | `formalchemgen/reactor_models.py:50` | `H1_arrhenius_positivity` | `derived_theorem` | `"ChemPaperLib.Kinetics.ArrheniusLaw.arrhenius_pos"` | Affects CatalyticReactor `graph_sha256` & `structural_sha256` |
| 4 | `formalchemgen/reactor_models.py:73` | `H2_competitive_adsorption` | `derived_theorem` | `"ChemPaperLib.SurfaceAndCatalysis.LangmuirIsotherm.competitiveCoverage_sum_lt_one"` | Affects CatalyticReactor `graph_sha256` & `structural_sha256` |
| 5 | `formalchemgen/reactor_models.py:86` | `H3_first_order_plug_cstr_sizing` | `modeling_assumption` | `"ChemPaperLib.ChemicalEngineering.Reactors.tauPFRFirstOrder_lt_tauNCSTRFirstOrder"` | Affects CatalyticReactor `graph_sha256` & `structural_sha256` |
| 6 | `formalchemgen/reactor_models.py:95` | `H4_lumped_semenov_proxy` | `modeling_assumption` | `"ChemPaperLib.ChemicalEngineering.Reactors.semenov_no_steady_of_gt"` | Affects CatalyticReactor `graph_sha256` & `structural_sha256` |

> **Archived Witness Artifact Note:** The committed Tier B witness file `examples/nh3_falsification/results/obs_du2022_linrr_highfe__bulk_loss_8_percent_disjoint_witness.lean:3` retains its `v0.4` `import ChemPaperLib.SurfaceAndCatalysis.FowlerGuggenheim` header for static archive stability until Phase 4b; live generation via `formalchemgen/cert_nh3.py` (`verify_disjointness_lean_witness`) automatically emits `import Chemlib.SurfaceAndCatalysis.FowlerGuggenheim` against `chemlib@v0.5.0`.

---

## 4. Dual-Root Detection & Compatibility Protocol (`formalchemgen/lean_backend.py`)

The read-only adapter module `formalchemgen/lean_backend.py` (pure Python standard library) mediates all upstream `.olean` detection, import qualification, and compound `open` rendering:

### 4.1 Root Resolution & Dual-Root Detection

**Root resolution precedence (`resolve_formalchem_root` in `formalchemgen/certificate.py`):**
1. Explicit `formalchem_root` argument (e.g., `--formalchem-root`).
2. `CHEMLIB_ROOT` environment variable.
3. `FORMALCHEM_ROOT` environment variable.
4. Adjacent sibling `../chemlib` when `../chemlib/.lake/build/lib/lean/Chemlib.olean` exists.
5. Fallback to adjacent sibling `../FormalChem`.

**Three-layout `.olean` detection (`detect_lean_library_backend` in `formalchemgen/lean_backend.py`, without invoking `lake`):**
1. **`<root>/.lake/build/lib/lean/Chemlib.olean` (Standalone `chemlib@v0.5.0`, priority 1):**
   - Selects `chemlib_v05` with primary root prefix `"Chemlib"`.
   - Simultaneously probes sibling `ChemlibAlpha.olean`; if present, records its path and SHA-256 digest (`chemlib_alpha_olean_sha256`) and falls back per-module only when absent from `Chemlib/` and present in `ChemlibAlpha/`.
2. **`<root>/.lake/packages/chemlib/.lake/build/lib/lean/Chemlib.olean` (Split-repo `FormalChem` layout, priority 2):**
   - Selects `chemlib_v05` with primary root prefix `"Chemlib"` from the vendored Lake package build tree (probing `ChemlibAlpha.olean` in local `.lake/build/lib/lean/` first, then in the `chemlib` package build directory).
3. **`<root>/.lake/build/lib/lean/ChemPaperLib.olean` (Legacy `v0.4` fallback, priority 3):**
   - Selects `chempaperlib_v04` with primary root prefix `"ChemPaperLib"` and `chemlib_alpha_olean_sha256 = None`.
4. **Fail-Closed Rejection:**
   - If none of the three sentinels exists—or if `ChemlibAlpha.olean` is present without `Chemlib.olean`—raise `FileNotFoundError` immediately.

### 4.2 Byte-Identical `v0.4` Provenance & `ChemlibAlpha.olean` Anchoring
- `preflight_lean_env` exposes read-only diagnostic keys (`library_backend`, `library_root_namespace`, `chemlib_alpha_olean_sha256`).
- **Strict `v0.4` backward compatibility:** Under `chempaperlib_v04` (`chemlib_alpha_olean_sha256 is None`), the manifest `_PROVENANCE` tuple retains its exact 5 keys (`formalchem_commit`, `formalchem_dirty`, `lean_toolchain`, `lake_manifest_sha256`, `chempaperlib_olean_sha256`), keeping `certificate_manifest.json` and every `Statement.lean` **byte-for-byte identical** to `v0.4.1`.
- **Mandatory `v0.5` Alpha pinning:** Under `chemlib_v05`, whenever `chemlib_alpha_olean_sha256` is non-null, `generate_certificate` writes `chemlib_alpha_olean_sha256` into `certificate_manifest.json` and `verify_certificate` requires an exact SHA-256 match, preventing silent drift of `ChemlibAlpha.olean`.

### 4.3 Root-Prefix-Only Rendering for Imports and Compound `open` Statements
- `import_line(logical_module, backend)` validates membership in the active whitelist (18 global vs. 16 NH3 narrow) and emits `import <resolved_root>.<logical_module>`.
- Compound `open` rendering parameterizes **only root-prefixed tokens**, leaving all bare sub-namespace tokens untouched so `v0.4` output remains 100% character-identical:
  - `open {root}.Composition PetriNet PlaceInvariants TInvariants`
  - `open {root}.Kinetics.ArrheniusLaw FowlerGuggenheim`
  - `open {root}.Electrochemistry NernstEquation`
  - `open WiringDiagrams CategoryTheory`
  - `open OpenNetworks`
- `extract_logical_module(line)` normalizes `import ChemPaperLib.<mod>`, `import Chemlib.<mod>`, and `import ChemlibAlpha.<mod>` back to `<mod>` so `benchmarks/v04_nh3_synthesis_benchmark.py` enforces the 16-module NH3 guard identically under both roots.

### 4.4 Generated Certificate Linter Readiness (`mathlibStandardSet`)
- Because `_lean_run` runs with `-DautoImplicit=false -DrelaxedAutoImplicit=false` and Lean warnings are non-fatal, `v0.5` readiness audits generated `Proof.lean` files across all five mechanism families with explicit `-Dweak.linter.mathlibStandardSet=true`, capturing full `stdout` + `stderr` and confirming **0 warnings and 0 errors on `Proof.lean`**. Existing `v0.4` `Statement.lean` files remain byte-frozen to preserve `statement_sha256` and retain their pre-existing style hints (such as `linter.style.longLine`).
- Linter cleanups in `Proof.lean` templates preserve:
  - Byte-identical `Statement.lean` under `v0.4` `ChemPaperLib`;
  - Column-0 `theorem` block boundaries parsed by `formalchemgen/repair.py:_theorem_blocks`;
  - The HER proof substring anchor `"intro eta\n  constructor"` exercised by `benchmarks/mutation_benchmark.py`;
  - Frozen NH3 proof comparison in `formalchemgen/certificate.py`.

---

## 5. Zero-Breakage Cutover Checklist

- [x] **Phase 1 — Dual-Root Abstraction:** Land `formalchemgen/lean_backend.py` and route `certificate.py`, `cert_multidomain.py`, `cert_nh3.py`, and `benchmarks/v04_nh3_synthesis_benchmark.py` through it while keeping all `v0.4` digests, statements, manifests, and benchmarks 100% unchanged.
- [x] **Phase 2 — Synthetic `v0.5` Verification:** Validate dual-root detection, `Chemlib`/`ChemlibAlpha` module fallback, fail-closed missing-core rejection, and `chemlib_alpha_olean_sha256` tamper rejection against synthetic `.olean` directory fixtures.
- [x] **Phase 3 — Generated `Proof.lean` Linter Cleanliness:** Verify all 5 mechanism families compile generated `Proof.lean` files with 0 warnings and 0 errors under `-Dweak.linter.mathlibStandardSet=true` on pinned Lean `v4.36.0` (keeping `v0.4` `Statement.lean` byte-frozen).
- [x] **Phase 4a — Live `chemlib@v0.5.0` Cutover & Split-Repo Compatibility:** Confirmed `18/18` logical modules in `Chemlib` core via `FormalChem/chemlib@v0.5.0` `catalog/v05_module_map.json` (`schema_version: 2`) and `catalog/v05_fqn_map.json`, verified all 5 mechanism families' certificates and full benchmark suites against the published `chemlib@v0.5.0` build, and added `.lake/packages/chemlib` split-repo detection plus `CHEMLIB_ROOT` resolution.
- [ ] **Phase 4b — Tier 3 Reference String & Archived Witness Migration:** Migrate the 6 `AssumedConstraint.reference` strings (`ChemPaperLib.*`) and static `v0.4` archived Tier B witness file in a dedicated Tier 3 PR with an explicitly versioned digest baseline, avoiding breakage of existing `graph_sha256` / `structural_sha256` compatibility.
