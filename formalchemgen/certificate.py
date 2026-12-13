"""Generate mechanism statements and audit Lean certificates against a frozen graph."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from textwrap import indent
import time

import z3

from .lean_backend import (
    DEFAULT_V04_BACKEND, detect_lean_library_backend, import_line, parent_namespaces,
    qualify_root_namespace,
)
from .schema import (
    CHECK_CERT_AXIOM_AUDIT_FAILED, CHECK_CERT_COMPILE_FAILED,
    CHECK_CERT_FORBIDDEN_STATEMENT_DECL, CHECK_CERT_GRAPH_FINGERPRINT,
    CHECK_CERT_PREFLIGHT, CHECK_CERT_REQUIRED_THEOREM_MISSING,
    CHECK_CERT_STATEMENT_HASH_MISMATCH, CHECK_CERT_TYPE_BINDING_MISMATCH,
    STATUS_CERT_AXIOM_AUDIT, STATUS_CERT_FORBIDDEN_STATEMENT_DECL,
    STATUS_CERT_GRAPH_FINGERPRINT, STATUS_CERT_HASH_LOCK, STATUS_CERT_LEAN_COMPILE,
    STATUS_CERT_MISSING_THEOREM, STATUS_CERT_PREFLIGHT_FAILED, STATUS_CERT_TYPE_BINDING,
    STATUS_CERT_VERIFIED, CheckResult, MechanismGraph, VerificationResult,
    required_theorems_for_mechanism,
)


def resolve_formalchem_root(formalchem_root: Path | str | None = None) -> Path:
    if formalchem_root is not None:
        return Path(formalchem_root).expanduser().resolve()
    configured = os.environ.get("CHEMLIB_ROOT") or os.environ.get("FORMALCHEM_ROOT")
    if configured:
        return Path(configured).expanduser().resolve()
    parent = Path(__file__).resolve().parents[2]
    sibling_chemlib = parent / "chemlib"
    if (sibling_chemlib / ".lake/build/lib/lean/Chemlib.olean").is_file():
        return sibling_chemlib.resolve()
    return (parent / "FormalChem").resolve()


def _lean_binary(root, toolchain):
    override = os.environ.get("LEAN_BIN")
    if override:
        found = shutil.which(os.path.expanduser(override))
        if not found:
            raise ValueError("LEAN_BIN does not name an executable")
        return Path(found).absolute()
    elan = shutil.which("elan") or Path.home() / ".elan/bin/elan"
    if os.access(elan, os.X_OK):
        lookup = subprocess.run([elan, "which", "lean"], cwd=root, capture_output=True,
                                text=True, timeout=60)
        if lookup.returncode == 0 and os.access(lookup.stdout.strip(), os.X_OK):
            return Path(lookup.stdout.strip()).absolute()
    escaped = toolchain.replace("/", "--").replace(":", "---")
    installed = Path.home() / ".elan/toolchains" / escaped / "bin/lean"
    if os.access(installed, os.X_OK):
        return installed
    found = shutil.which("lean")
    if not found:
        raise FileNotFoundError("Lean executable unavailable")
    return Path(found).absolute()


def _git_output(root, *args):
    try:
        run = subprocess.run(["git", "--no-optional-locks", "-C", root, *args],
                             capture_output=True, timeout=60, check=True)
    except (OSError, subprocess.SubprocessError):
        return None
    return run.stdout.strip()


def preflight_lean_env(formalchem_root: Path) -> dict:
    """Resolve the pinned compiler and read provenance without invoking Lake."""
    root = Path(formalchem_root).resolve()
    toolchain = (root / "lean-toolchain").read_text(encoding="utf-8").strip()
    version = toolchain.rsplit(":", 1)[-1].removeprefix("v")
    if version != "4.36.0":
        raise ValueError(f"unsupported Lean toolchain: {toolchain!r}")
    library = root / ".lake/build/lib/lean"
    backend = detect_lean_library_backend(root)
    lean = _lean_binary(root, toolchain)
    result = subprocess.run([lean, "--version"], cwd=root, capture_output=True, text=True,
                            timeout=60, env=dict(os.environ, ELAN_TOOLCHAIN=toolchain))
    if result.returncode or not re.search(rf"\bversion {re.escape(version)}(?=[, )]|$)", result.stdout):
        raise ValueError(f"expected Lean {version}, got {(result.stdout + result.stderr).strip()!r}")
    commit = _git_output(root, "rev-parse", "HEAD")
    dirty = _git_output(root, "status", "--porcelain", "-uno")
    packages = sorted(p for p in (root / ".lake/packages").glob("*/.lake/build/lib/lean") if p.is_dir())
    libraries = [library, backend.sentinel_path.parent]
    if backend.alpha_sentinel_path is not None:
        libraries.append(backend.alpha_sentinel_path.parent)
    return {
        "lean_bin": lean,
        "library_paths": tuple(dict.fromkeys([*libraries, *packages])),
        "formalchem_commit": commit.decode("ascii") if commit else None,
        "formalchem_dirty": bool(dirty) if dirty is not None else None,
        "lean_toolchain": toolchain,
        "lake_manifest_sha256": hashlib.sha256((root / "lake-manifest.json").read_bytes()).hexdigest(),
        "chempaperlib_olean_sha256": hashlib.sha256(backend.sentinel_path.read_bytes()).hexdigest(),
        "library_backend": backend.backend_kind,
        "library_root_namespace": backend.root_namespace,
        "chemlib_alpha_olean_sha256": backend.alpha_olean_sha256,
        "backend": backend,
    }


def _check_prefix(prefix):
    if not isinstance(prefix, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", prefix):
        raise ValueError("module_prefix must be a single ASCII Lean identifier")


def _matrix(rows):
    return "![" + ", ".join("![" + ", ".join(map(str, row)) + "]" for row in rows) + "]"


_PETRI_MODULES = ("Composition.PetriNet", "Composition.PlaceInvariants", "Composition.TInvariants")


def _surface_header(backend):
    imports = "\n".join(import_line(module, backend=backend) for module in _PETRI_MODULES)
    return f"""-- H0_surface_projection_reservoir: non-surface species are external reservoirs
-- at constant chemical potential. Only the Petri net is projected onto surface places.
{imports}"""


def _surface_open(backend, *extra_modules):
    parents = parent_namespaces(*_PETRI_MODULES, *extra_modules, backend=backend)
    return f"open {parents} PetriNet PlaceInvariants TInvariants"


def _foundations_open(backend):
    units = qualify_root_namespace("Foundations.Units", backend=backend)
    stoich = qualify_root_namespace("Foundations.Stoichiometry", backend=backend)
    return f"open {units} {stoich}"


def _her_open(backend):
    parents = parent_namespaces("SurfaceAndCatalysis.Simplex", "Electrochemistry.ButlerVolmer", backend=backend)
    return f"{_foundations_open(backend)}\nopen {parents}\n{_surface_open(backend)}"


def _surface_matrices(graph):
    if not graph.surface_species:
        raise ValueError(f"{graph.name}: surface projection requires at least one surface species")
    inputs = [r.reactant_map() for r in graph.all_reactions()]
    outputs = [r.product_map() for r in graph.all_reactions()]
    return tuple([[column.get(p, 0) for column in side] for p in graph.surface_species]
                 for side in (inputs, outputs))


def _surface_net(graph, name):
    inputs, outputs = _surface_matrices(graph)
    return f"""def {name} : Net (Fin {len(graph.surface_species)}) (Fin {len(graph.all_reactions())}) where
  input := {_matrix(inputs)}
  output := {_matrix(outputs)}"""


def surface_cycle_vectors(graph: MechanismGraph) -> tuple[tuple[int, ...], ...]:
    """Find the componentwise minimal nonzero natural vectors in the surface kernel."""
    ctx = z3.Context()
    counts = [z3.Int(f"count_{i}", ctx) for i in range(len(graph.all_reactions()))]
    if not counts:
        return ()
    solver = z3.Optimize(ctx=ctx)
    total = z3.Sum(counts)
    solver.add(*(x >= 0 for x in counts), total > 0)
    inputs, outputs = _surface_matrices(graph)
    for ins, outs in zip(inputs, outputs):
        solver.add(z3.Sum([(b - a) * x for a, b, x in zip(ins, outs, counts)]) == 0)
    solver.minimize(total)
    vectors = []
    while True:
        status = solver.check()
        if status == z3.unsat:
            break
        if status != z3.sat:
            raise ValueError(f"surface cycle solver: {solver.reason_unknown()}")
        model = solver.model()
        vector = tuple(model[x].as_long() for x in counts)
        vectors.append(vector)
        # Every vector dominating this one can be decomposed by subtracting it.
        solver.add(z3.Or([x < n for x, n in zip(counts, vector) if n]))
    return tuple(sorted(vectors, key=lambda v: (sum(v), v)))


def _site_conservation(net):
    return f"""IsPInvariant {net} (fun _ => 1) ∧ IsConservative {net} ∧
  (∀ m n, Reachable {net} m n →
    weightedMass (fun _ => 1) n = weightedMass (fun _ => 1) m)"""


def _site_conservation_proof(net):
    return f"""have hi : IsPInvariant {net} (fun _ => 1) := by
  funext t
  fin_cases t <;> decide
have hk : IsLeftKernel {net} (fun _ => 1) := (isLeftKernel_intCast_iff _).2 hi
have hc := isLeftKernel_iff_conserved.mp hk
exact ⟨hi, ⟨_, fun _ => zero_lt_one, hc⟩, hc⟩"""


_CYCLE_PROOF = """apply (cyclicallyRealizable_iff _).2
funext p
fin_cases p <;> decide"""


def _matrices(graph, *, include_charge=True):
    species = graph.species
    names = {s.name for s in species}
    if len(names) != len(species):
        raise ValueError("duplicate species in element matrix")
    elements = sorted({symbol for s in species for symbol, _ in s.composition})
    rows = [[s.composition_map().get(symbol, 0) for s in species] for symbol in elements]
    rows.append([s.sites for s in species])
    if include_charge:
        rows.append([s.charge for s in species])
    if any(type(x) is not int for row in rows for x in row):
        raise ValueError("the element matrix requires integer counts")
    reactions = graph.all_reactions()
    stoich = [[] for _ in species]
    for reaction in reactions:
        terms = (*reaction.products, *reaction.reactants)
        if any(name not in names or type(n) is not int for name, n in terms):
            raise ValueError("reaction terms must use declared species and integer coefficients")
        products, reactants = reaction.product_map(), reaction.reactant_map()
        for s, row in zip(species, stoich):
            row.append(products.get(s.name, 0) - reactants.get(s.name, 0))
    return f"""def elemMatrix : ElementMatrix (Fin {len(rows)}) (Fin {len(species)}) :=
  {_matrix(rows)}
def stoichMatrix : StoichMatrix (Fin {len(species)}) (Fin {len(reactions)}) :=
  {_matrix(stoich)}"""


def _wire_equalities(graph):
    outputs = {(n.node_id, p.name): p.dimension for n in graph.nodes for p in n.outputs}
    inputs = {(n.node_id, p.name): p.dimension for n in graph.nodes for p in n.inputs}
    equalities = []
    for wire in graph.wires:
        source = outputs[wire.source_node, wire.source_port]
        target = inputs[wire.target_node, wire.target_port]
        equalities.append(f"{source.to_lean_expr()} = {target.to_lean_expr()}")
    return equalities


def _check_render_inputs(graph, module_prefix):
    _check_prefix(module_prefix)
    if len(graph.node_map()) != len(graph.nodes):
        raise ValueError("duplicate node_id in mechanism graph")


def _bv_steps(spec):
    if spec.has_volmer:
        yield spec.kV0, spec.kmV0, spec.alpha_V
    if spec.has_heyrovsky:
        yield spec.kH0, spec.kmH0, spec.alpha_H


def _bv_statement(spec):
    claims = []
    for kp, km, alpha in _bv_steps(spec):
        f = f"({spec.f_factor} : ℝ)"
        forward = f"bvForward ({kp} : ℝ) ({alpha} : ℝ) {f} (-eta)"
        reverse = f"bvReverse ({km} : ℝ) ({alpha} : ℝ) {f} (-eta)"
        claims.append(f"(0 < {forward} ∧ 0 < {reverse} ∧\n"
                      f"     {forward} / {reverse} = (({kp} : ℝ) / ({km} : ℝ)) * Real.exp ({f} * (-eta)))")
    return "∀ eta : ℝ,\n    " + " ∧\n    ".join(claims) if claims else "True"


def render_statement_lean(graph: MechanismGraph, module_prefix: str, *, backend=DEFAULT_V04_BACKEND) -> str:
    _check_render_inputs(graph, module_prefix)
    family = graph.kinetic_spec.family
    wires = _wire_equalities(graph)
    if family in ("nh3_thermal", "nh3_electro"):
        from . import cert_nh3
        return cert_nh3.render_statement(graph, _matrices(graph), wires, backend=backend)
    if family != "her_surface":
        from . import cert_multidomain

        matrices = _matrices(graph, include_charge=family != "catalytic_reactor")
        return cert_multidomain.render_statement(graph, matrices, wires, backend=backend)
    vectors = surface_cycle_vectors(graph)
    if not vectors:
        raise ValueError(f"{graph.name}: no nonzero nonnegative surface T-invariant")
    cycles = " ∧\n  ".join("CyclicallyRealizable herSurfaceNet ![" + ", ".join(map(str, v)) + "]"
                            for v in vectors)
    dimensions = " ∧\n  ".join(wires) or "True"
    rates = "∀ kV kmV kH kmH kT kmT : ℝ,\n    0 < kV + kmH ∧ 0 < kmV + kH ∧ 0 ≤ kT ∧ 0 ≤ kmT →"
    return f"""{_surface_header(backend)}
{import_line("Foundations.Units", backend=backend)}
{import_line("Foundations.Stoichiometry", backend=backend)}
{import_line("SurfaceAndCatalysis.Simplex", backend=backend)}
{import_line("Electrochemistry.ButlerVolmer", backend=backend)}
import Mathlib.Analysis.Real.Sqrt
import Mathlib.Data.Fin.VecNotation

noncomputable section

{_her_open(backend)}

{_matrices(graph)}

{_surface_net(graph, 'herSurfaceNet')}

def vhtRHS (kV kmV kH kmH kT kmT h : ℝ) : ℝ :=
  (kV + kmH) * (1 - h) - (kmV + kH) * h +
    2 * kmT * (1 - h)^2 - 2 * kT * h^2

def vhtSteady (kV kmV kH kmH kT kmT : ℝ) : ℝ :=
  let A := kV + kmH
  let B := kmV + kH
  let C := A + 2 * kmT
  let D := B + 2 * kT
  2 * C / (2 * C + (B - A) + Real.sqrt ((B - A)^2 + 4 * C * D))

def element_charge_balanced_stmt : Prop := ElementBalanced elemMatrix stoichMatrix

def port_dimensions_consistent_stmt : Prop :=
  {dimensions}

def bv_rates_positive_and_ratio_stmt : Prop :=
  {_bv_statement(graph.kinetic_spec)}

def simplex_inward_boundary_stmt : Prop :=
  {rates}
    0 < vhtRHS kV kmV kH kmH kT kmT 0 ∧ vhtRHS kV kmV kH kmH kT kmT 1 < 0 ∧
    ∀ h ∈ Set.Icc (0 : ℝ) 1,
      ClosedSimplex (Option (Fin 1)) (withVacancy (fun _ : Fin 1 => h))

def steady_state_in_simplex_and_root_stmt : Prop :=
  {rates}
    let s := vhtSteady kV kmV kH kmH kT kmT
    0 < s ∧ s < 1 ∧ vhtRHS kV kmV kH kmH kT kmT s = 0 ∧
    ∀ z ∈ Set.Icc (0 : ℝ) 1, vhtRHS kV kmV kH kmH kT kmT z = 0 → z = s

def her_surface_site_conservation_stmt : Prop :=
  {_site_conservation('herSurfaceNet')}

def her_surface_cycle_realizable_stmt : Prop :=
  {cycles}

end
"""


def render_proof_lean(graph: MechanismGraph, module_prefix: str, *, backend=DEFAULT_V04_BACKEND) -> str:
    _check_render_inputs(graph, module_prefix)
    if graph.kinetic_spec.family in ("nh3_thermal", "nh3_electro"):
        from . import cert_nh3
        return cert_nh3.render_proof(graph, module_prefix, backend=backend)
    if graph.kinetic_spec.family != "her_surface":
        from . import cert_multidomain

        return cert_multidomain.render_proof(graph, module_prefix, backend=backend)
    dimensions = "exact True.intro"
    if graph.wires:
        dimensions = ("funext i <;> cases i <;>\n"
                      "    norm_num [base, Pi.add_apply, Pi.sub_apply, Pi.neg_apply, Pi.smul_apply, Pi.zero_apply]")
        if len(graph.wires) > 1:
            holes = ", ".join(["?_"] * len(graph.wires))
            dimensions = f"refine ⟨{holes}⟩ <;> " + dimensions
    steps = list(_bv_steps(graph.kinetic_spec))
    positivity = "exact True.intro"
    if steps:
        split = "constructor <;> " if len(steps) == 2 else ""
        positivity = ("intro eta\n  " + split +
                      "refine ⟨bvForward_pos ?_ .., bvReverse_pos ?_ .., bv_ratio ..⟩ <;> norm_num")
    cycle_proof = _CYCLE_PROOF
    if len(surface_cycle_vectors(graph)) > 1:
        cycle_proof = "repeat' apply And.intro\nall_goals\n" + indent(_CYCLE_PROOF, "  ")
    return f"""import {module_prefix}Statement
import Mathlib.Tactic.FinCases
import Mathlib.Tactic.FieldSimp
import Mathlib.Tactic.Linarith
import Mathlib.Tactic.LinearCombination
import Mathlib.Tactic.Positivity

{_her_open(backend)}

theorem element_charge_balanced : element_charge_balanced_stmt := by
  intro e r
  fin_cases e <;> fin_cases r <;> decide

theorem port_dimensions_consistent : port_dimensions_consistent_stmt := by
  {dimensions}

theorem bv_rates_positive_and_ratio : bv_rates_positive_and_ratio_stmt := by
  {positivity}

theorem simplex_inward_boundary : simplex_inward_boundary_stmt := by
  rintro kV kmV kH kmH kT kmT ⟨ha, hb, ht, hmt⟩
  refine ⟨?_, ?_, ?_⟩
  · simp [vhtRHS]
    linarith
  · simp [vhtRHS]
    linarith
  · intro h hI
    apply (withVacancy_closed_iff _).2
    exact ⟨fun _ => hI.1, by simpa [vacancy] using sub_nonneg.mpr hI.2⟩

private theorem root_formula (C D x : ℝ) (hC : 0 < C) (hD : 0 < D) :
    let t := x + Real.sqrt (x^2 + 4*C*D)
    let s := 2*C / (2*C + t)
    0 < s ∧ s < 1 ∧ C*(1-s)^2 - x*s*(1-s) - D*s^2 = 0 := by
  let t := x + Real.sqrt (x^2 + 4*C*D)
  have h4 : 0 < 4*C*D := by positivity
  have hsq := Real.sq_sqrt (show 0 ≤ x^2 + 4*C*D by positivity)
  have ht : 0 < t := by
    have hx := Real.lt_sqrt_of_sq_lt (show (-x)^2 < x^2 + 4*C*D by nlinarith only [h4])
    dsimp [t]
    linarith only [hx]
  have hquad : t^2 - 2*x*t - 4*C*D = 0 := by
    dsimp [t]
    linear_combination hsq
  have hd : 0 < 2*C + t := by positivity
  change 0 < 2*C / (2*C+t) ∧ 2*C / (2*C+t) < 1 ∧ _
  refine ⟨div_pos (by positivity) hd, (div_lt_one hd).2 (by linarith only [ht]), ?_⟩
  change C*(1-2*C/(2*C+t))^2 - x*(2*C/(2*C+t))*(1-2*C/(2*C+t)) -
    D*(2*C/(2*C+t))^2 = 0
  rw [show 1-2*C/(2*C+t) = t/(2*C+t) by field_simp [ne_of_gt hd]; ring]
  simp only [div_eq_mul_inv]
  linear_combination C * (2*C+t)⁻¹^2 * hquad

theorem steady_state_in_simplex_and_root : steady_state_in_simplex_and_root_stmt := by
  rintro kV kmV kH kmH kT kmT ⟨ha, hb, ht, hmt⟩
  let A := kV + kmH
  let B := kmV + kH
  let C := A + 2*kmT
  let D := B + 2*kT
  let s := vhtSteady kV kmV kH kmH kT kmT
  have hC : 0 < C := by dsimp [C,A]; linarith
  have hD : 0 < D := by dsimp [D,B]; linarith
  have hform : 0 < s ∧ s < 1 ∧ C*(1-s)^2 - (B-A)*s*(1-s) - D*s^2 = 0 := by
    simpa only [s, vhtSteady, A, B, C, D, add_assoc] using root_formula C D (B-A) hC hD
  obtain ⟨hs, hs1, heq⟩ := hform
  have hr : vhtRHS kV kmV kH kmH kT kmT s = 0 := by
    simp only [vhtRHS, C, D, A, B] at heq ⊢
    linear_combination heq
  refine ⟨hs, hs1, hr, ?_⟩
  intro z hz hzroot
  have hz0 := hz.1
  have hz1 := sub_nonneg.mpr hz.2
  have hs0 := sub_nonneg.mpr (le_of_lt hs1)
  have hcoef : 0 < A+B + 2*kmT*((1-s)+(1-z)) + 2*kT*(s+z) := by
    dsimp [A,B]
    positivity
  have hprod : (s-z)*(A+B + 2*kmT*((1-s)+(1-z)) + 2*kT*(s+z)) = 0 := by
    simp only [vhtRHS, A, B] at hzroot hr ⊢
    linear_combination hzroot - hr
  exact (sub_eq_zero.mp ((mul_eq_zero.mp hprod).resolve_right (ne_of_gt hcoef))).symm

theorem her_surface_site_conservation : her_surface_site_conservation_stmt := by
{indent(_site_conservation_proof('herSurfaceNet'), '  ')}

theorem her_surface_cycle_realizable : her_surface_cycle_realizable_stmt := by
{indent(cycle_proof, '  ')}
"""


_PROVENANCE = ("formalchem_commit", "formalchem_dirty", "lean_toolchain",
               "lake_manifest_sha256", "chempaperlib_olean_sha256")


def certificate_modules(graph, prefix):
    _check_prefix(prefix)
    if graph.kinetic_spec.family in ("nh3_thermal", "nh3_electro"):
        return prefix, prefix + "_check"
    return prefix + "Statement", prefix + "Proof"


def generate_certificate(
    graph: MechanismGraph, cert_dir: Path | str, module_prefix: str, *,
    formalchem_root: Path | str | None = None,
) -> Path:
    root = resolve_formalchem_root(formalchem_root)
    directory = Path(cert_dir).resolve()
    if directory.is_relative_to(root):
        raise ValueError("certificate destination is inside the FormalChem baseline")
    environment = preflight_lean_env(root)
    statement = render_statement_lean(graph, module_prefix, backend=environment["backend"]).encode("utf-8")
    proof = render_proof_lean(graph, module_prefix, backend=environment["backend"]).encode("utf-8")
    stmt_mod, proof_mod = certificate_modules(graph, module_prefix)
    manifest = {
        **{key: environment[key] for key in _PROVENANCE},
        "statement_module": stmt_mod,
        "proof_module": proof_mod,
        "statement_file": stmt_mod + ".lean",
        "proof_file": proof_mod + ".lean",
        "statement_sha256": hashlib.sha256(statement).hexdigest(),
        "graph_canonical_sha256": graph.canonical_sha256(),
        "spec_sha256": graph.kinetic_spec.canonical_sha256(),
        "required_theorems": required_theorems_for_mechanism(graph),
        "axiom_profile": "standard_only",
    }
    if environment["chemlib_alpha_olean_sha256"] is not None:
        manifest["chemlib_alpha_olean_sha256"] = environment["chemlib_alpha_olean_sha256"]
    manifest_name = "certificate_manifest.json"
    directory.mkdir(parents=True, exist_ok=True)
    # Publish complete files, with the manifest last. replace() also avoids
    # following a pre-existing symlink at an output filename.
    with tempfile.TemporaryDirectory(dir=directory) as temporary:
        stage = Path(temporary)
        (stage / manifest["statement_file"]).write_bytes(statement)
        (stage / manifest["proof_file"]).write_bytes(proof)
        (stage / manifest_name).write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n",
                                          encoding="utf-8")
        for name in (manifest["statement_file"], manifest["proof_file"], manifest_name):
            (stage / name).replace(directory / name)
    return directory / manifest_name


def _manifest_prefix(manifest, graph):
    statement = manifest["statement_module"]
    _check_prefix(statement)
    prefix = (statement if graph.kinetic_spec.family in ("nh3_thermal", "nh3_electro")
              else statement.removesuffix("Statement"))
    stmt, proof = certificate_modules(graph, prefix)
    if (statement, manifest["proof_module"], manifest["statement_file"], manifest["proof_file"]) != (
        stmt, proof, stmt + ".lean", proof + ".lean",
    ):
        raise ValueError("inconsistent module names or source filenames")
    return prefix


def _audit_source(statement, proof, required):
    # prefix is validated and the pairs come only from the frozen schema.
    pairs = ", ".join(f"(`{theorem}, `{stmt})" for theorem, stmt in required)
    return f"""import {proof}
import Lean.Util.CollectAxioms
import Lean.Elab.Command

open Lean Elab Command

run_cmd do
  let env ← getEnv
  let stmtMod := `{statement}
  let proofMod := `{proof}
  let mut localDecls : Array Name := #[]
  for mod in #[stmtMod, proofMod] do
    let some idx := env.header.moduleNames.idxOf? mod
      | throwError "missing certificate module {{mod}}"
    for info in env.header.moduleData[idx]!.constants do
      match info with
      | .axiomInfo _ | .opaqueInfo _ => throwError "forbidden declaration {{info.name}}"
      | _ => localDecls := localDecls.push info.name
  logInfo "declarations checked"
  let pairs : Array (Name × Name) := #[{pairs}]
  let owner := fun n => (env.getModuleIdxFor? n).map (fun i => env.header.moduleNames[i]!)
  for (n, sn) in pairs do
    unless owner sn == some stmtMod do throwError "incorrect statement owner: {{sn}}"
    let some (.defnInfo si) := env.find? sn | throwError "expected definition: {{sn}}"
    unless si.type == .sort .zero do throwError "expected proposition: {{sn}}"
    unless owner n == some proofMod do throwError "incorrect proof owner: {{n}}"
    let some (.thmInfo info) := env.find? n | throwError "expected theorem: {{n}}"
    unless info.type == Expr.const sn [] do throwError "incorrect theorem type: {{n}}"
  logInfo "types checked"
  let allowed := #[`propext, `Classical.choice, `Quot.sound]
  let mut report : Array (String × Array String) := #[]
  for n in localDecls do
    let axioms ← collectAxioms n
    unless axioms.all allowed.contains do throwError "forbidden axiom: {{n}} {{axioms}}"
    if pairs.any (fun pair => pair.1 == n) then
      report := report.push (n.toString, axioms.map Name.toString)
  logInfo (toJson report).compress
"""


_FAILURE_STATUS = {
    CHECK_CERT_PREFLIGHT: STATUS_CERT_PREFLIGHT_FAILED,
    CHECK_CERT_GRAPH_FINGERPRINT: STATUS_CERT_GRAPH_FINGERPRINT,
    CHECK_CERT_REQUIRED_THEOREM_MISSING: STATUS_CERT_MISSING_THEOREM,
    CHECK_CERT_STATEMENT_HASH_MISMATCH: STATUS_CERT_HASH_LOCK,
    CHECK_CERT_COMPILE_FAILED: STATUS_CERT_LEAN_COMPILE,
    CHECK_CERT_FORBIDDEN_STATEMENT_DECL: STATUS_CERT_FORBIDDEN_STATEMENT_DECL,
    CHECK_CERT_TYPE_BINDING_MISMATCH: STATUS_CERT_TYPE_BINDING,
    CHECK_CERT_AXIOM_AUDIT_FAILED: STATUS_CERT_AXIOM_AUDIT,
}


def _lean_run(env, directory, args, stdin=None):
    paths = (*env["library_paths"], directory)
    process_env = dict(os.environ, LEAN_PATH=os.pathsep.join(map(str, paths)),
                       ELAN_TOOLCHAIN=env["lean_toolchain"])
    return subprocess.run([env["lean_bin"], "-DautoImplicit=false", "-DrelaxedAutoImplicit=false",
                           "-R", directory, *args], cwd=directory,
                          env=process_env, input=stdin, text=True, encoding="utf-8",
                          capture_output=True, timeout=180)


def verify_certificate(
    cert_dir: Path | str, manifest_path: Path | str, expected_graph: MechanismGraph, *,
    formalchem_root: Path | str | None = None, verify_canonical_regeneration: bool = True,
) -> VerificationResult:
    """Compare the source bytes, compile fresh modules, then audit the imported declarations."""
    start = time.monotonic()
    graph_sha = expected_graph.canonical_sha256()
    statement_sha = ""
    regenerated = False
    checks = []
    env = {}
    axioms = ()
    verified = ()

    def result(failure=None):
        return VerificationResult(
            _FAILURE_STATUS[failure] if failure else STATUS_CERT_VERIFIED, failure, tuple(checks),
            statement_sha, graph_sha, regenerated, verified, axioms,
            env.get("formalchem_commit"), env.get("formalchem_dirty"), time.monotonic() - start,
        )

    stage = CHECK_CERT_PREFLIGHT
    try:
        directory = Path(cert_dir).resolve()
        env = preflight_lean_env(resolve_formalchem_root(formalchem_root))
        path = Path(manifest_path)
        if path.parent == Path("."):
            path = directory / path
        manifest = json.loads(path.read_text(encoding="utf-8"))
        prefix = _manifest_prefix(manifest, expected_graph)
        nh3 = expected_graph.kinetic_spec.family in ("nh3_thermal", "nh3_electro")
        for key in _PROVENANCE:
            if type(manifest[key]) is not type(env[key]) or manifest[key] != env[key]:
                raise ValueError(f"baseline mismatch: {key}")
        alpha_key = "chemlib_alpha_olean_sha256"
        if (alpha_key in manifest) != (env[alpha_key] is not None) or manifest.get(alpha_key) != env[alpha_key]:
            raise ValueError(f"baseline mismatch: {alpha_key}")
        if manifest["axiom_profile"] != "standard_only":
            raise ValueError("unsupported axiom profile")
        checks.append(CheckResult(stage, True, "Lean version and FormalChem provenance matched"))

        stage = CHECK_CERT_GRAPH_FINGERPRINT
        if manifest.get("graph_canonical_sha256") != graph_sha:
            raise ValueError("graph fingerprint mismatch")
        if manifest.get("spec_sha256") != expected_graph.kinetic_spec.canonical_sha256():
            raise ValueError("kinetic specification fingerprint mismatch")
        checks.append(CheckResult(stage, True, "Graph and kinetic specification fingerprints matched"))

        stage = CHECK_CERT_REQUIRED_THEOREM_MISSING
        required = required_theorems_for_mechanism(expected_graph)
        if manifest.get("required_theorems") != [list(pair) for pair in required]:
            raise ValueError("required theorem bindings differ from the expected ordered pairs")
        checks.append(CheckResult(stage, True, "Required theorem bindings matched"))

        stage = CHECK_CERT_STATEMENT_HASH_MISMATCH
        statement = (directory / manifest["statement_file"]).read_bytes()
        statement_sha = hashlib.sha256(statement).hexdigest()
        statement.decode("utf-8")
        if statement_sha != manifest.get("statement_sha256"):
            raise ValueError("statement SHA-256 mismatch")
        if verify_canonical_regeneration or nh3:
            canonical = render_statement_lean(expected_graph, prefix, backend=env["backend"]).encode("utf-8")
            if canonical != statement:
                raise ValueError("statement differs from canonical regeneration")
            regenerated = True
        hash_check = len(checks)
        hash_message = "Statement SHA-256 matched. " + (
            "Canonical bytes matched." if regenerated else "Canonical regeneration skipped.")
        checks.append(CheckResult(stage, True, hash_message))

        stage = CHECK_CERT_COMPILE_FAILED
        # Use a private copy of exactly the inspected sources. Concurrent verifications
        # and old .olean files in the supplied directory cannot influence the imports.
        proof = (directory / manifest["proof_file"]).read_bytes()
        if nh3 and proof != render_proof_lean(expected_graph, prefix, backend=env["backend"]).encode("utf-8"):
            raise ValueError("NH3 proof or imports differ from the frozen template")
        with tempfile.TemporaryDirectory(prefix="formalchemgen-lean-") as temporary:
            build = Path(temporary)
            for module, source in ((manifest["statement_module"], statement),
                                   (manifest["proof_module"], proof)):
                name = module + ".lean"
                (build / name).write_bytes(source)
                run = _lean_run(env, build, ["-o", module + ".olean", name])
                if run.returncode or not (build / (module + ".olean")).is_file():
                    raise ValueError(f"{name}: {(run.stdout + run.stderr).strip()}")
            checks.append(CheckResult(stage, True, "Compiled statement and proof modules"))

            stage = CHECK_CERT_FORBIDDEN_STATEMENT_DECL
            audit = _audit_source(manifest["statement_module"], manifest["proof_module"], required)
            run = _lean_run(env, build, ["--json", "--stdin"], audit)
            messages = [json.loads(line) for line in run.stdout.splitlines() if line]
            infos = [m["data"] for m in messages if m.get("severity") == "information"]
            errors = [m["data"] for m in messages if m.get("severity") == "error"]
            diagnostic = "\n".join(errors) or run.stderr.strip() or "incomplete Lean kernel audit"
            if not infos or infos[0] != "declarations checked":
                raise ValueError(diagnostic)
            checks.append(CheckResult(stage, True, "Scanned all declarations in both certificate modules"))

            stage = CHECK_CERT_TYPE_BINDING_MISMATCH
            if infos[1:2] != ["types checked"]:
                raise ValueError(diagnostic)
            checks.append(CheckResult(stage, True, "Kernel theorem owners and exact statement types matched"))

            stage = CHECK_CERT_AXIOM_AUDIT_FAILED
            if run.returncode or errors or len(infos) != 3:
                raise ValueError(diagnostic)
            report = json.loads(infos[2])
            names = tuple(n for n, _ in required)
            if sorted(n for n, _ in report) != sorted(names):
                raise ValueError("incomplete kernel axiom report")
            checks.append(CheckResult(stage, True, "All certificate declarations use only standard axioms"))

        if not regenerated:
            stage = CHECK_CERT_STATEMENT_HASH_MISMATCH
            checks[hash_check] = CheckResult(stage, False, "Canonical regeneration required; verification incomplete")
            return result(stage)
        axioms = tuple((n, tuple(sorted(axs))) for n, axs in report)
        verified = names
        return result()
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        checks.append(CheckResult(stage, False, str(exc)))
        return result(stage)
