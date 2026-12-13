# Rubric 04 — Public Hygiene, Provenance & Reproducibility

**Applies to:** All pull requests—code, benchmarks, examples, JSON/Lean artifacts, and public documentation (`README.md`, `CONTRIBUTING.md`, `GOVERNANCE.md`, `DECISION_MAKING.md`, `roadmap/`, `review/rubrics/`, `docs/`).

---

## P0 Hard Blockers (Immediate Short-Circuit Reject)

### `04-P0-1`: Byte-for-Byte Deterministic Canonical JSON & Reproducible Exports
- Every canonical serialization (`_Canonical.to_canonical_json`, `canonical_sha256`, `structural_sha256`, `lab_canonical_sha256`, `certificate_manifest.json`, string diagrams, and archived example outputs) must be **byte-for-byte deterministic** across runs and hosts:
  - `sort_keys=True`, `allow_nan=False`, exact rational string encoding (no `float` drift inside hashed fields).
  - Zero wall-clock timestamps, process IDs, random seeds, unsorted set iterations, or host-dependent paths inside canonical payloads or exported artifacts.
- Re-running replay generators (e.g., `examples/nh3_falsification/run_nh3_falsification.py` checked by `benchmarks/v04_nh3_synthesis_benchmark.py:compare_outputs`) must reproduce committed files byte-for-byte.
- **Fail (P0)** if two identical runs produce different hashes or exported artifact bytes, or if non-deterministic fields leak into canonical JSON.

### `04-P0-2`: Zero Internal Paths, Hardware/Machine Identifiers, or Private Metadata Leakage
- Inspect all added or modified files (including docstrings, comments, JSON fixtures, and Markdown) for:
  - Local filesystem paths (e.g., user home directories, mount paths, local workspace directories);
  - Private workstation or GPU/hardware names;
  - Internal planning filenames, private orchestration identifiers, or personal usernames outside explicit `CITATION.cff` / Git commit metadata;
  - Unmeasured or fabricated execution times, memory footprints, or byte counts.
- **Fail (P0)** if any internal path, private identifier, machine name, or unmeasured performance number appears in a public file.

### `04-P0-3`: Honest Labeling of Synthetic vs. Literature Observations
- Synthetic benchmark observations (such as those in `examples/v03_lab_bridge/run_v03_demo.py`) must explicitly declare `uncertainty_type="simulated_benchmark"` and honest provenance notes; they must **never** be presented as experimental measurements.
- Literature-derived observations (such as `examples/nh3_falsification/observations/*.json`) must link to audited excerpt files (`sources/*.excerpt.json`) with exact `data_sha256 = lab_canonical_sha256(src)` and `dataset_doi`, clearly distinguishing:
  - `instrument_spec` hard bounds (`bound_interpretation="hard_bound"`, `coverage_factor=None`);
  - `reported_error_bar` / `replicate_spread` expanded intervals (`expanded_uncertainty`);
  - `assumed` intervals (`standard_uncertainty`); and
  - Fitted calibration conditions vs. held-out observables (e.g., explicit calibration note on `ye2020`).
- **Fail (P0)** if synthetic data impersonates experimental data, if excerpt hashes do not match, or if fitted parameters are presented as blind predictions.

### `04-P0-4`: Strictly Read-Only Downstream `FormalChem` Baseline
- `FormalChemGen` must treat `FORMALCHEM_ROOT` as strictly **read-only**:
  - Never invoke `lake`, `lake build`, `git`, or any write operation that modifies files inside `FORMALCHEM_ROOT`.
  - Enforce path-containment rejection (`Path.resolve().is_relative_to(root)`) before writing any certificate or Tier B witness (`generate_certificate`, `verify_disjointness_lean_witness`).
  - Keep `git --no-optional-locks` strictly read-only when reading `formalchem_commit` and `formalchem_dirty`.
- **Fail (P0)** if any code path writes into `FORMALCHEM_ROOT` or invokes `lake`.

---

## P1 Material Risks (Fix Before Merge)

### `04-P1-1`: Version, Module Name & Entry-Point Consistency
- Verify that every file path, CLI command, CLI flag, benchmark case count, theorem count, and upstream `ChemPaperLib`/`Chemlib` module name referenced in `README.md`, `CONTRIBUTING.md`, `roadmap/`, and `review/rubrics/` matches the actual repository state 100%.
- Confirm `pyproject.toml`, `formalchemgen/__init__.py` (`__version__`), and `CITATION.cff` agree on the release version.

### `04-P1-2`: Clean Working Tree & Scope Discipline
- Verify no stray `__pycache__`, `.pyc`, temporary directories, or out-of-scope file edits are included in the PR diff.
- Confirm Python execution uses clean temporary directories (`tempfile.TemporaryDirectory`) and leaves no untracked residue after running benchmarks.

---

## P2 Quality Checks
- Markdown links resolve cleanly to existing relative repository paths.
- Public documentation remains concise, precise, and accessible to external researchers without internal jargon.
