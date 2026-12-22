"""Construct, compile and audit rational Lean certificates."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from contextvars import ContextVar
from fractions import Fraction
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
from dataclasses import dataclass
import tempfile
import time
import textwrap

from .canonical import CanonicalMixin, check_lean_ident, to_fraction
from .lean_backend import detect_lean_library_backend, import_line, resolve_formalchem_root

_compile_admission = ContextVar("lean_compile_admission", default=lambda: float("inf"))


class ForbiddenLeanSource(ValueError):
    """A declaration, axiom or piece of syntax is outside the proof policy."""


class LeanLintWarning(ValueError):
    """A warning disqualifies the certificate."""


def resolve_imports(backend, modules: Sequence[str]):
    """Resolve exact physical paths. Manifest keys never depend on namespace inference."""
    names = sorted(set(modules))
    if any(not m.startswith(("Chemlib.", "FormalChem.")) for m in names):
        raise ValueError("expected qualified chemistry module paths")
    lines = [import_line(m, backend=backend) for m in names]
    return lines, {m: backend.module_olean_sha256(m) for m in names}


def preflight_lean_env(formalchem_root: Path, *, expected_lean_version: str = "4.36.0") -> dict:
    root = Path(formalchem_root).resolve()
    toolchain = (root / "lean-toolchain").read_text().strip()
    if toolchain != f"leanprover/lean4:v{expected_lean_version}":
        raise ValueError(f"unexpected lean-toolchain: {toolchain}")
    installed = Path.home() / ".elan/toolchains" / toolchain.replace("/", "--").replace(":", "---") / "bin/lean"
    lean = os.environ.get("LEAN_BIN") or (installed if installed.is_file() else shutil.which("lean"))
    if not lean:
        raise FileNotFoundError("lean executable unavailable")
    version = subprocess.run([lean, "--version"], cwd=root, text=True, capture_output=True, check=True,
                             env=dict(os.environ, ELAN_TOOLCHAIN=toolchain), timeout=60).stdout
    if not re.search(rf"\bversion {re.escape(expected_lean_version)}(?=[,) ])", version):
        raise ValueError(f"unexpected lean executable version: {version.strip()}")
    backend = detect_lean_library_backend(root)
    paths = getattr(backend, "library_dirs", (root / ".lake/build/lib/lean", backend.sentinel_path.parent))
    packages = sorted((root / ".lake/packages").glob("*/.lake/build/lib/lean"))
    return dict(lean_bin=str(lean), lean_toolchain=toolchain, backend=backend,
                library_paths=tuple(dict.fromkeys(p.resolve() for p in (*paths, *packages))),
                core_olean_sha256=sha256(backend.sentinel_path.read_bytes()).hexdigest(),
                alpha_olean_sha256=backend.alpha_olean_sha256,
                lake_manifest_sha256=sha256((root / "lake-manifest.json").read_bytes()).hexdigest())


def check_proof_source_safety(proof_source: str, expected_imports: Sequence[str], *,
                              optional_imports: Sequence[str] = ()) -> CheckResult:
    # Remove nested Lean comments while preserving line boundaries. Custom syntax,
    # escaped identifiers and string literals are outside the certificate grammar.
    depth, chunks, pos = 0, [], 0
    while pos < len(proof_source):
        pattern = r"/-|-/|[^/-]+|." if depth else r"/-|--[^\n]*|[^/-]+|."
        token = re.compile(pattern, re.S).match(proof_source, pos)
        s, pos = token[0], token.end()
        if s == "/-":
            depth += 1
        elif depth and s == "-/":
            depth -= 1
        elif not depth and not s.startswith("--"):
            chunks.append(s)
            continue
        chunks.append(" " + "\n" * s.count("\n"))
    source = "".join(chunks)
    header = re.match(r"(?:\s*import[ \t]+[\w.]+[ \t]*(?:\n|$))*", source)
    imports = re.findall(r"\bimport[ \t]+([\w.]+)", header[0])
    declarations = source[header.end():].lstrip()
    required = {s.removeprefix("import ") for s in expected_imports}
    allowed = required | {s.removeprefix("import ") for s in optional_imports}
    if (not required <= set(imports) <= allowed or len(re.findall(r"\bimport\b", source)) != len(imports)):
        return CheckResult("IMPORT_MISMATCH", False, f"expected {sorted(allowed)}, got {imports}")
    source = re.sub(r"\bset_option[ \t]+maxHeartbeats[ \t]+[0-9]+[ \t]+in\b", "", source)
    forbidden = re.search(r'["`«»#]|@\[|\b(set_option|macro(?:_rules)?|elab(?:_rules)?|syntax|attribute|unsafe|'
                          r'implemented_by|extern|sorry|admit|opaque|axiom|run_cmd|run_tac|initialize|builtin_initialize|partial|'
                          r'infix[lr]?|prefix|postfix|meta|run_meta|by_elab|do|native_decide|notation|declare_syntax_cat|command_elab|include_str)\b', source)
    if depth or forbidden:
        return CheckResult("FORBIDDEN_DECL", False, "forbidden Lean syntax: " +
                           (forbidden[0] if forbidden else "invalid comment"))
    # A bare module token after a newline may continue a Lean import command.
    if declarations and not re.match(r"(?:open|namespace|section|end|set_option|noncomputable|"
                                     r"private|protected|def|lemma|theorem|example|abbrev)\b", declarations):
        return CheckResult("IMPORT_MISMATCH", False, "unexpected end of import header")
    return CheckResult("FORBIDDEN_DECL", True, "source and imports checked")


def _read_source(path: Path) -> bytes:
    directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
        with os.fdopen(fd, "rb") as stream:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise ValueError(f"not a regular file: {path}")
            return stream.read()
    finally:
        os.close(directory)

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


def _lean_run(env, build, args, timeout, stdin=None):
    timeout = min(timeout, _compile_admission.get()())
    paths = os.pathsep.join(map(str, (build, *env["library_paths"])))
    jobs = ["-j1"] if env.get("single_thread") else []
    return subprocess.run([env["lean_bin"], *jobs, "-DautoImplicit=false", "-DrelaxedAutoImplicit=false", *args],
                          env=dict(os.environ, LEAN_PATH=paths, ELAN_TOOLCHAIN=env["lean_toolchain"]),
                          cwd=build, input=stdin, text=True, capture_output=True, timeout=timeout)


def _compile(env, build, name, data, timeout, *, lint=False):
    (build / name).write_bytes(data)
    args = ["-Dweak.linter.mathlibStandardSet=true", "--json"] if lint else []
    result = _lean_run(env, build, [*args, "-o", Path(name).stem + ".olean", name], timeout)
    output = (result.stdout + result.stderr).strip()
    if result.returncode:
        raise ValueError(output or f"Lean failed to compile {name}")
    return output


@dataclass(frozen=True)
class CheckResult:
    check_id: str
    passed: bool
    message: str


@dataclass(frozen=True)
class CertificateResult(CanonicalMixin):
    cert_status: str
    module_prefix: str
    required_theorems: tuple[str, ...]
    lean_file_sha256: str
    manifest_path: str
    statement_path: str
    proof_path: str
    axioms_by_theorem: Mapping[str, tuple[str, ...]]
    lint_warnings: tuple[str, ...]
    elapsed_ms: int
    system_sha256: str


def _matrix(rows):
    return "!![" + ";\n    ".join(", ".join(str(x) for x in row) for row in rows) + "]"


def _balance(model):
    species = model.species
    if not species or not model.reactions:
        raise ValueError("stoichiometry requires species and reactions")
    elements = sorted({k for s in species for k, _ in s.composition})
    counts = [[dict(s.composition).get(e, 0) for s in species] for e in elements]
    counts.extend(([s.sites for s in species], [s.charge for s in species]))
    net = [[dict(r.products).get(s.name, 0) - dict(r.reactants).get(s.name, 0)
            for r in model.reactions] for s in species]
    return f"Chemlib.Foundations.Stoichiometry.ElementBalanced\n    {_matrix(counts)}\n    {_matrix(net)}"


def _q(x):
    x = to_fraction(x)
    return f"({x.numerator} / {x.denominator} : ℚ)"


def _claims(model, report, oed):
    claims = {"stoichiometry_balanced": _balance(model)}
    best = next(iter(report.dominating_candidates), report.baseline_eval if report.baseline_eval.admissible else None)
    if best is not None:
        u = best.operating_point
        bounds = [f"{_q(v.bounds.lower)} ≤ {_q(u[v.name])} ∧ {_q(u[v.name])} ≤ {_q(v.bounds.upper)}"
                  for v in model.operating_vars]
        for c in model.linear_constraints:
            lhs = " + ".join(f"{_q(w)} * {_q(u[k])}" for k, w in c.terms) or _q(0)
            bounds.append(f"{lhs} ≤ {_q(c.rhs)}")
        claims["hardware_bounds_satisfied"] = " ∧\n    ".join(bounds) or "True"
    if report.dominating_candidates:
        if report.dominance_mode == "paired":
            if best.paired_gain_interval is None or best.paired_gain_interval.lower <= 0:
                raise ValueError("missing positive paired gain for paired dominance certificate")
            claims["paired_dominance_certified"] = f"{_q(best.paired_gain_interval.lower)} > {_q(0)}"
        else:
            claims["robust_dominance_certified"] = (
                f"{_q(best.objective_interval.lower)} > {_q(report.baseline_eval.objective_interval.upper)}")
    if report.kinetic_failure_controls:
        upper = report.kinetic_failure_controls[0].intervals[report.failure_observable].upper
        claims["failure_control_certified"] = f"{_q(upper)} < {_q(report.failure_threshold)}"
    if oed and oed.discriminating and oed.max_gap > 0:
        a, b = oed.interval_a, oed.interval_b
        claims["oed_separation_certified"] = (
            f"{_q(a.lower)} > {_q(b.upper)} ∨\n    {_q(b.lower)} > {_q(a.upper)}")
    return claims


def _sources(model, report, oed, env, *, extra_modules=()):
    digest = model.canonical_sha256()
    prefix = check_lean_ident("M" + digest[:12])
    module = "Foundations.Stoichiometry"
    backend = env["backend"]
    main = backend.qualify_module(module)
    extra, hashes = resolve_imports(backend, [m for m in extra_modules if m != main])
    imports = ["import " + main, *extra, "import Mathlib.Tactic.NormNum"]
    statements = list(imports)
    proofs = [f"import {prefix}Statement"]
    pairs = []
    for name, term in _claims(model, report, oed).items():
        stmt = name + "_statement"
        pairs.append((name, stmt))
        term = "\n    ".join(textwrap.fill(line.strip(), width=90, subsequent_indent="    ",
                            break_long_words=False, break_on_hyphens=False) for line in term.splitlines())
        statements.append(f"\ndef {stmt} : Prop :=\n    {term}")
        tactic = ("unfold Chemlib.Foundations.Stoichiometry.ElementBalanced\n  decide"
                  if name == "stoichiometry_balanced" else "norm_num")
        proofs.append(f"\ntheorem {name} : {stmt} := by\n  unfold {stmt}\n  {tactic}")
    statement, proof = (("\n".join(lines) + "\n").encode() for lines in (statements, proofs))
    for data, expected in ((statement, imports), (proof, [prefix + "Statement"])):
        guard = check_proof_source_safety(data.decode(), expected)
        if not guard.passed:
            raise ValueError(guard.message)
    manifest = dict(system_sha256=digest, module_prefix=prefix, required_theorems=pairs,
                    statement_sha256=sha256(statement).hexdigest(), proof_sha256=sha256(proof).hexdigest(),
                    imported_module_olean_sha256={module: backend.module_olean_sha256(module), **hashes},
                    axiom_profile="standard_only", **{k: env[k] for k in (
                        "core_olean_sha256", "alpha_olean_sha256", "lake_manifest_sha256", "lean_toolchain")})
    files = {prefix + "Statement.lean": statement, prefix + "Proof.lean": proof,
             "certificate_manifest.json": (json.dumps(manifest, sort_keys=True, indent=2) + "\n").encode()}
    return manifest, files


def _compile_and_audit(env, files, prefix, pairs, timeout):
    """Compile guarded bytes in a fresh directory and check every local constant."""
    with tempfile.TemporaryDirectory() as temp:
        build = Path(temp)
        for name, data in files.items():
            if name.endswith(".lean"):
                output = _compile(env, build, name, data, timeout, lint=True)
                for line in output.splitlines():
                    severity = json.loads(line).get("severity")
                    if severity == "warning":
                        raise LeanLintWarning(line)
                    if severity == "error":
                        raise ValueError(line)
        audit = _audit_source(prefix + "Statement", prefix + "Proof", pairs)
        run = _lean_run(env, build, ["--json", "--stdin"], timeout, audit)
        messages = [json.loads(line) for line in run.stdout.splitlines() if line.strip()]
        infos = [m["data"] for m in messages if m.get("severity") == "information"]
        if (run.returncode or len(infos) != 3 or len(messages) != 3
                or infos[:2] != ["declarations checked", "types checked"]):
            diagnostic = run.stdout + run.stderr
            if "forbidden axiom" in diagnostic or "forbidden declaration" in diagnostic:
                raise ForbiddenLeanSource(diagnostic)
            raise ValueError(diagnostic or "incomplete kernel audit")
        axioms = {n: tuple(sorted(ax)) for n, ax in json.loads(infos[2])}
        required = tuple(n for n, _ in pairs)
        if sorted(axioms) != sorted(required):
            raise ValueError("missing theorem axiom report")
    return axioms


def verify_certificate(model, opt_report, *, oed_result=None, out_dir, formalchem_root=None,
                       timeout=180, extra_modules=()):
    """Regenerate from trusted inputs and compile only byte-identical sources."""
    start = time.monotonic_ns()
    directory = Path(out_dir)
    if directory.is_symlink():
        raise ValueError("symlink certificate directory")
    env = preflight_lean_env(resolve_formalchem_root(formalchem_root))
    manifest, files = _sources(model, opt_report, oed_result, env, extra_modules=extra_modules)
    for name, data in files.items():
        if _read_source(directory / name) != data:
            raise ValueError(f"certificate hash lock mismatch: {name}")
    prefix = manifest["module_prefix"]
    pairs = manifest["required_theorems"]
    axioms = _compile_and_audit(env, files, prefix, pairs, timeout)
    required = tuple(n for n, _ in pairs)
    return CertificateResult("certificate_verified", prefix, required, manifest["proof_sha256"],
                             str(directory / "certificate_manifest.json"),
                             str(directory / (prefix + "Statement.lean")),
                             str(directory / (prefix + "Proof.lean")), axioms, (),
                             (time.monotonic_ns() - start) // 10**6, manifest["system_sha256"])


def certify_v2_run(model, opt_report, *, oed_result=None, out_dir, formalchem_root=None, timeout=180,
                   extra_modules=()):
    root, directory = resolve_formalchem_root(formalchem_root), Path(out_dir).resolve()
    if any(directory.is_relative_to(p.resolve()) for p in (root, root.parent / "chemlib", root.parent / "FormalChem")):
        raise ValueError("certificate destination inside upstream library")
    extra_modules = tuple(extra_modules)
    _, files = _sources(model, opt_report, oed_result, preflight_lean_env(root), extra_modules=extra_modules)
    directory.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=directory) as temp:
        for name, data in files.items():
            (Path(temp) / name).write_bytes(data)
            (Path(temp) / name).replace(directory / name)
    return verify_certificate(model, opt_report, oed_result=oed_result, out_dir=directory,
                              formalchem_root=root, timeout=timeout, extra_modules=extra_modules)
