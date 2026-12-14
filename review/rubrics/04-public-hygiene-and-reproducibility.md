# Rubric 04 — Public Hygiene, Provenance & Reproducibility (`v1.0.0`)

**Applies to:** All pull requests—code (`formalchemgen/`), YAML catalogs (`formalchemgen/catalogs/`), benchmarks (`benchmarks/v1_*.py`), examples (`examples/v1_open_discovery/`), and public documentation (`README.md`, `CONTRIBUTING.md`, `GOVERNANCE.md`, `DECISION_MAKING.md`, `AI-POLICY.md`, `CITATION.cff`, `docs/`, `roadmap/`, `review/rubrics/`).

---

## P0 Hard Blockers (Immediate Short-Circuit Reject)

### `04-P0-1`: Canonical JSON & `PYTHONHASHSEED` Determinism
- Verify that all canonical serializations (`CanonicalMixin.canonical_json`, `canonical_sha256`, `ComposedSystem.structural_sha256`, `lab_canonical_sha256`, `certificate_manifest.json`, and `render_diagram` SVG/DOT/JSON) are **byte-for-byte deterministic** across repeated runs and different `PYTHONHASHSEED` values:
  - `sort_keys=True`, `allow_nan=False`, exact rational string encoding (zero floats inside hashed fields);
  - Zero wall-clock timestamps, process IDs, random tokens, unsorted set iteration, or host-dependent paths inside canonical payloads or exported artifacts (`export_discovery_artifacts`).
- Verify `examples/v1_open_discovery/run_v1_discovery.py` produces **byte-for-byte identical** `summary.json` and `diagram.{svg,dot,json}` files when executed into two separate fresh temporary directories under distinct `PYTHONHASHSEED` values.
- **Fail (P0)** if two identical runs differ by even one byte in canonical JSON, digests, or exported diagram/summary artifacts.

### `04-P0-2`: Public Sanitization — Zero Private, Path, Machine, or Agent Leakage
- Scan every added or modified file (including docstrings, comments, YAML, JSON fixtures, and Markdown) for:
  - Local absolute filesystem paths (e.g., user home directories, mount paths, local worktree paths);
  - Private workstation, cluster, or GPU hostnames;
  - AI model or coding-agent/harness names;
  - External internal planning/ledger filenames, private repository/project names, or internal shorthand codes;
  - Unmeasured or fabricated benchmark numbers, runtimes, or capabilities.
- **Fail (P0)** if any local path, private hostname, agent/model name, external internal filename, or unverified claim appears in any public file.

### `04-P0-3`: Strictly Read-Only Upstream `chemlib` / `FormalChem` Usage & Zero `lake` Invocations
- Confirm `FormalChemGen` treats `CHEMLIB_ROOT`, `FORMALCHEM_ROOT`, `../chemlib`, and `../FormalChem` as strictly **read-only**:
  - Zero calls to `lake` or `lake build` anywhere in `formalchemgen/`, `benchmarks/`, or `examples/`;
  - `generate_certificate` (`formalchemgen/lean_kernel.py`) rejects any `cert_dir` resolving inside `formalchem_root`, `../chemlib`, or `../FormalChem`;
  - `detect_lean_library_backend` (`formalchemgen/lean_backend.py`) uses `O_NOFOLLOW` read-only file descriptors exclusively.
- **Fail (P0)** if any code path invokes `lake` or writes into an upstream `chemlib` or `FormalChem` checkout.

### `04-P0-4`: Honest Provenance Labeling of Synthetic vs. Empirical Inputs
- Synthetic benchmark observations (such as fixtures in `benchmarks/v1_lab_interval_benchmark.py`) must declare `uncertainty_type="simulated_benchmark"` and honest synthetic provenance; they must never be presented as experimental measurements.
- Unexecuted verification checks or timed-out Lean builds must be recorded honestly as `not_run` (or `not_proved` for `sorryAx`) rather than skipped silently.
- **Fail (P0)** if synthetic fixtures impersonate experimental measurements or if unexecuted checks report as passed.

---

## P1 Material Risks (Fix Before Merge)

### `04-P1-1`: Version, Module, CLI Flag & Link Parity
- Confirm `pyproject.toml` (`version`), `formalchemgen/__init__.py` (`__version__`), and `CITATION.cff` (`version`) agree on `1.0.0`.
- Confirm every relative Markdown link across the repository resolves to an existing file.
- Confirm every file path, module name, benchmark name (`benchmarks/v1_*.py`), CLI flag (`--output-dir`, `--formalchem-root`, `--skip-certificates`, `--json`), and count referenced in `README.md`, `docs/architecture_v1.0.md`, `GOVERNANCE.md`, `CONTRIBUTING.md`, `review/rubrics/`, and `roadmap/` matches the live repository state 100% (excluding legacy names explicitly labeled in historical `v0.5.0` migration tables).

### `04-P1-2`: Clean Working Tree & Temporary Directory Hygiene
- Verify no `__pycache__`, `.pyc`, stray `.olean`, or temporary output directories appear in `git status` or diffs.
- Verify `git diff --cached --check` exits with code 0 (zero whitespace errors or conflict markers).
- Verify all benchmarks run cleanly inside `tempfile.TemporaryDirectory` with zero residual untracked files.

---

## P2 Quality Checks
- Public documentation remains clear, concise, and accessible to external chemistry and formal-methods researchers without internal jargon.
