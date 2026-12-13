# `Chemlib` `v0.5` Zero-Breakage Migration Roadmap

- **Status:** `in-progress`
- **Target Baseline:** `FormalChemGen` `v0.4.1` (consuming `FormalChem` `v0.4` `ChemPaperLib`) → `FormalChem` `v0.5` (`@FormalChem/chemlib`: `Chemlib` core + `ChemlibAlpha` incubation)
- **Ecosystem Note:** `FormalChemGen` is a Python package (`pyproject.toml`), not a Lean Lake library, so it does not publish directly to Lean Reservoir. Instead, it maintains read-only compatibility with prebuilt `.olean` artifacts from `@FormalChem/chemlib`.

---

## 1. Upstream Transition Context

The upstream Lean 4 foundation [**FormalChem**](https://github.com/FormalChem/FormalChem) follows a two-stage evolution:

1. **`v0.4` (Frozen Baseline):** All chemistry modules reside under the single root namespace `ChemPaperLib` with root sentinel `.lake/build/lib/lean/ChemPaperLib.olean`.
2. **`v0.5` (Reservoir Package `@FormalChem/chemlib`):** Modules are promoted into a two-tier hierarchy with empty root facades (`Chemlib.lean`, `ChemlibAlpha.lean`; downstream consumers import concrete module paths directly, pinned to Git `rev = "v0.5.0"` prior to Reservoir indexation):
   - **`Chemlib`** (`Chemlib.olean`): Stable core mathematical chemistry foundations. Under the finalized upstream `v0.5` layout, **all `18/18` logical modules consumed or reserved by `FormalChemGen` are targeted for `Chemlib`** (zero `ChemlibAlpha` dependency), backed by upstream `catalog/v05_module_map.json` and `catalog/v05_fqn_map.json`.
   - **`ChemlibAlpha`** (`ChemlibAlpha.olean`): Incubating domain modules whose theorem statements or organization may still evolve prior to promotion into `Chemlib`. `FormalChemGen`'s `lean_backend.py` retains fail-closed `ChemlibAlpha.olean` SHA-256 anchoring and override support in case future incubating modules are consumed.

To guarantee **zero rework** and **zero breakage** of existing `v0.4.1` manifests, hashes, and benchmarks, `FormalChemGen` decouples logical module names from root namespace prefixes via a read-only dual-root backend layer (`formalchemgen/lean_backend.py`) ahead of the upstream rename.

---

## 2. Complete Upstream Module Inventory (`15` Imported + `3` NH3 Reserved)

`FormalChemGen` strictly distinguishes two module scopes that **must never be conflated**:

- **Global 18-Module Logical Registry (`KNOWN_LOGICAL_MODULES`):** All 15 modules currently imported across the five mechanism families plus the 3 modules reserved in the NH3 whitelist.
- **NH3-Specific 16-Module Narrow Guard (`NH3_ALLOWED_LOGICAL_MODULES` / `cert_nh3.ALLOWED_MODULES`):** Enforced by `formalchemgen/cert_nh3.py` and `benchmarks/v04_nh3_synthesis_benchmark.py`. It explicitly **excludes** `SurfaceAndCatalysis.LangmuirIsotherm` and `ChemicalEngineering.Reactors`. The global 18-module registry must **never** be used to relax this 16-module NH3 guard.

### 2.1 Actively Imported Modules (`15`)

| # | Logical Module Name | Consuming Files & Families | In NH3 16-Module Guard? | `v0.4` Import | Anticipated `v0.5` Root (Pending Upstream Freeze) |
| --- | --- | --- | --- | --- | --- |
| 1 | `Foundations.Units` | `certificate.py` (HER), `cert_multidomain.py` (OER, Reactor), `cert_nh3.py` (NH3 thermal & electro) | Yes | `ChemPaperLib.Foundations.Units` | `Chemlib` |
| 2 | `Foundations.Stoichiometry` | `certificate.py` (HER), `cert_multidomain.py` (OER, Reactor), `cert_nh3.py` (NH3 thermal & electro) | Yes | `ChemPaperLib.Foundations.Stoichiometry` | `Chemlib` |
| 3 | `Composition.PetriNet` | `certificate.py` (HER), `cert_multidomain.py` (OER, Reactor), `cert_nh3.py` (NH3 thermal & electro) | Yes | `ChemPaperLib.Composition.PetriNet` | `Chemlib` |
| 4 | `Composition.PlaceInvariants` | `certificate.py` (HER), `cert_multidomain.py` (OER, Reactor), `cert_nh3.py` (NH3 thermal & electro) | Yes | `ChemPaperLib.Composition.PlaceInvariants` | `Chemlib` |
| 5 | `Composition.TInvariants` | `certificate.py` (HER), `cert_multidomain.py` (OER, Reactor), `cert_nh3.py` (NH3 thermal & electro) | Yes | `ChemPaperLib.Composition.TInvariants` | `Chemlib` |
| 6 | `Composition.OpenNetworks` | `cert_multidomain.py` (OER) | Yes | `ChemPaperLib.Composition.OpenNetworks` | `Chemlib` |
| 7 | `Composition.WiringDiagrams` | `cert_multidomain.py` (CatalyticReactor) | Yes | `ChemPaperLib.Composition.WiringDiagrams` | `Chemlib` |
| 8 | `Kinetics.ArrheniusLaw` | `cert_multidomain.py` (OER, Reactor), `cert_nh3.py` (NH3 thermal) | Yes | `ChemPaperLib.Kinetics.ArrheniusLaw` | `Chemlib` |
| 9 | `Electrochemistry.ButlerVolmer` | `certificate.py` (HER), `cert_multidomain.py` (OER), `cert_nh3.py` (NH3 electro) | Yes | `ChemPaperLib.Electrochemistry.ButlerVolmer` | `Chemlib` |
| 10 | `Electrochemistry.NernstEquation` | `cert_multidomain.py` (OER), `cert_nh3.py` (NH3 electro) | Yes | `ChemPaperLib.Electrochemistry.NernstEquation` | `Chemlib` |
| 11 | `SurfaceAndCatalysis.Simplex` | `certificate.py` (HER), `cert_multidomain.py` (OER), `cert_nh3.py` (NH3 thermal & electro) | Yes | `ChemPaperLib.SurfaceAndCatalysis.Simplex` | `Chemlib` |
| 12 | `SurfaceAndCatalysis.LangmuirIsotherm` | `cert_multidomain.py` (CatalyticReactor) | **No** (excluded) | `ChemPaperLib.SurfaceAndCatalysis.LangmuirIsotherm` | `Chemlib` |
| 13 | `SurfaceAndCatalysis.FowlerGuggenheim` | `cert_nh3.py` (NH3 thermal & Tier B witness `cert_nh3.py:416`) | Yes | `ChemPaperLib.SurfaceAndCatalysis.FowlerGuggenheim` | `Chemlib` (core target; Alpha-capable via `lean_backend.py`) |
| 14 | `SurfaceAndCatalysis.MarsVanKrevelen` | `cert_nh3.py` (NH3 thermal `metal_lattice_mvk`) | Yes | `ChemPaperLib.SurfaceAndCatalysis.MarsVanKrevelen` | `Chemlib` (core target; Alpha-capable via `lean_backend.py`) |
| 15 | `ChemicalEngineering.Reactors` | `cert_multidomain.py` (CatalyticReactor) | **No** (excluded) | `ChemPaperLib.ChemicalEngineering.Reactors` | `Chemlib` |

### 2.2 NH3 Whitelist-Reserved Modules (`3`)

These three modules are present in `cert_nh3.ALLOWED_MODULES` (bringing the NH3 narrow guard to `13 + 3 = 16` modules and the global registry to `15 + 3 = 18`) and prebuilt in `FormalChem` `v0.4`, reserved for upcoming NH3 extensions:

| # | Logical Module Name | Reservation Context | In NH3 16-Module Guard? | `v0.4` Import | Target `v0.5` Root |
| --- | --- | --- | --- | --- | --- |
| 16 | `SurfaceAndCatalysis.TemkinIsotherm` | `cert_nh3.ALLOWED_MODULES` (NH3 adsorption isotherm extension) | Yes | `ChemPaperLib.SurfaceAndCatalysis.TemkinIsotherm` | `Chemlib` (core target; Alpha-capable via `lean_backend.py`) |
| 17 | `OrganicAndInorganic.KineticIsotopeEffect` | `cert_nh3.ALLOWED_MODULES` (NH3 H2/D2 & 14N/15N KIE formalization) | Yes | `ChemPaperLib.OrganicAndInorganic.KineticIsotopeEffect` | `Chemlib` (core target; Alpha-capable via `lean_backend.py`) |
| 18 | `Thermodynamics.ActivityCoefficients` | `cert_nh3.ALLOWED_MODULES` (non-ideal activity/fugacity bridge) | Yes | `ChemPaperLib.Thermodynamics.ActivityCoefficients` | `Chemlib` (core target; Alpha-capable via `lean_backend.py`) |

---

## 3. Non-Import Provenance String References (`6` Sites)

Beyond Lean `import` and `open` directives, `FormalChemGen` stores **six** `ChemPaperLib.*` string literals inside `AssumedConstraint.reference` metadata. Because `AssumedConstraint` fields are serialized into `MechanismGraph.canonical_sha256()` (`graph_sha256`) and `structural_sha256(graph)`, **these six strings must NOT be blindly rewritten during `v0.4` dual-root preparation**—changing them alters frozen graph digests and therefore constitutes a **Tier 3** schema migration under [DECISION_MAKING.md](../DECISION_MAKING.md).

| # | File & Line | `AssumedConstraint` ID | `source_kind` | Exact String Reference (`v0.4.1`) | Digest Impact |
| --- | --- | --- | --- | --- | --- |
| 1 | `formalchemgen/schema.py:294` | `H2_butler_volmer_ratio` (`BV_RATIO`) | `derived_theorem` | `"ChemPaperLib.Electrochemistry.bv_ratio"` | Affects HER, OER, and NH3 electro `graph_sha256` & `structural_sha256` |
| 2 | `formalchemgen/oer_models.py:56` | `H1_nernst_reference` | `derived_theorem` | `"ChemPaperLib.Electrochemistry.NernstEquation.nernst_at_unit_quotient"` | Affects OER `graph_sha256` & `structural_sha256` |
| 3 | `formalchemgen/reactor_models.py:50` | `H1_arrhenius_positivity` | `derived_theorem` | `"ChemPaperLib.Kinetics.ArrheniusLaw.arrhenius_pos"` | Affects CatalyticReactor `graph_sha256` & `structural_sha256` |
| 4 | `formalchemgen/reactor_models.py:73` | `H2_competitive_adsorption` | `derived_theorem` | `"ChemPaperLib.SurfaceAndCatalysis.LangmuirIsotherm.competitiveCoverage_sum_lt_one"` | Affects CatalyticReactor `graph_sha256` & `structural_sha256` |
| 5 | `formalchemgen/reactor_models.py:86` | `H3_first_order_plug_cstr_sizing` | `modeling_assumption` | `"ChemPaperLib.ChemicalEngineering.Reactors.tauPFRFirstOrder_lt_tauNCSTRFirstOrder"` | Affects CatalyticReactor `graph_sha256` & `structural_sha256` |
| 6 | `formalchemgen/reactor_models.py:95` | `H4_lumped_semenov_proxy` | `modeling_assumption` | `"ChemPaperLib.ChemicalEngineering.Reactors.semenov_no_steady_of_gt"` | Affects CatalyticReactor `graph_sha256` & `structural_sha256` |

> **Generated Witness Artifact Note:** The committed Tier B witness file `examples/nh3_falsification/results/obs_du2022_linrr_highfe__bulk_loss_8_percent_disjoint_witness.lean:3` contains `import ChemPaperLib.SurfaceAndCatalysis.FowlerGuggenheim`, generated by `formalchemgen/cert_nh3.py:416` (`verify_disjointness_lean_witness`). It will transition automatically via `lean_backend.py` when regenerated against a `v0.5` checkout.

---

## 4. Dual-Root Detection & Compatibility Protocol (`formalchemgen/lean_backend.py`)

The planned read-only adapter module `formalchemgen/lean_backend.py` (pure Python standard library) mediates all upstream `.olean` detection, import qualification, and compound `open` rendering:

### 4.1 Fail-Closed `.olean` Root Detection
Inspect `<FORMALCHEM_ROOT>/.lake/build/lib/lean/` without invoking `lake`:
1. **`chemlib_v05` (Priority when `Chemlib.olean` exists):**
   - Primary root prefix: `"Chemlib"`.
   - Simultaneously probes `ChemlibAlpha.olean`; if present, records its path and SHA-256 digest (`chemlib_alpha_olean_sha256`).
   - Per-module resolution checks `Chemlib/<mod>.olean` first; if absent there and present in `ChemlibAlpha/<mod>.olean` (or explicitly overridden), qualifies as `ChemlibAlpha.<mod>` and verifies that `ChemlibAlpha.olean` exists (fail-closed).
2. **`chempaperlib_v04` (Current `v0.4` baseline when `ChemPaperLib.olean` exists):**
   - Primary root prefix: `"ChemPaperLib"`, `chemlib_alpha_olean_sha256 = None`.
3. **Fail-Closed Rejection:**
   - If `ChemlibAlpha.olean` is present without `Chemlib.olean`, or if neither `Chemlib.olean` nor `ChemPaperLib.olean` exists, raise `FileNotFoundError` immediately.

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
- [ ] **Phase 4 — Upstream `v0.5` Tag & Cutover (Tier 3 Decision):** Once `FormalChem` publishes the `v0.5.0` tag (`catalog/v05_module_map.json`, `catalog/v05_fqn_map.json`), test against the real `v0.5` build, decide in a dedicated Tier 3 PR whether to migrate the 6 `AssumedConstraint.reference` strings with a new versioned digest baseline, and regenerate committed witness artifacts.
