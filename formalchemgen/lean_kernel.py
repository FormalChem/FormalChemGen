"""Construct, compile and audit compositional Lean certificates."""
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
import textwrap
import tempfile
import time

from . import ir
from .canonical import check_lean_ident
from .ir import CheckResult, ComposedSystem, ProofBundle, ProofObligation, VerificationResult
from .lean_backend import LeanLibraryBackend, detect_lean_library_backend, extract_logical_module, import_line

_compile_admission = ContextVar("lean_compile_admission", default=lambda: float("inf"))

def resolve_formalchem_root(formalchem_root=None) -> Path:
    root = formalchem_root if formalchem_root is not None else (
        os.environ.get("CHEMLIB_ROOT") or os.environ.get("FORMALCHEM_ROOT"))
    if root is not None:
        return Path(root).expanduser().resolve()
    parent = Path(__file__).resolve().parents[2]
    if (parent / "chemlib/.lake/build/lib/lean/Chemlib.olean").is_file():
        return parent / "chemlib"
    return parent / "FormalChem"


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


def _vector(entries):
    term = ir.LeanConst("Matrix.vecEmpty")
    for entry in reversed(entries):
        term = ir.LeanApp(ir.LeanConst("Matrix.vecCons"), (entry, term))
    return term


def _balance(species, reactions):
    names = {s.name for s in species}
    if len(names) != len(species) or any(n not in names or c <= 0 for r in reactions
                                        for n, c in (*r.products, *r.reactants)):
        raise ValueError("duplicate species or invalid stoichiometric coefficient/reference")
    elements = sorted({e for s in species for e, count in s.composition})
    counts = [[dict(s.composition).get(e, 0) for s in species] for e in elements]
    counts.extend(([s.sites for s in species], [s.charge for s in species]))
    net = [[dict(r.products).get(s.name, 0) - dict(r.reactants).get(s.name, 0)
            for r in reactions] for s in species]
    matrices = tuple(_vector([_vector([ir.LeanRat(x) for x in row]) for row in rows])
                     for rows in (counts, net))
    name = "Chemlib.Foundations.Stoichiometry.ElementBalanced"
    return ProofObligation("stoichiometry", "element_balanced", ir.LeanApp(ir.LeanConst(name), matrices),
                           "structural", "stoichiometry", ("Foundations.Stoichiometry",),
                           (f"unfold {name}", "decide"))


def build_proof_bundle(system: ComposedSystem, module_prefix: str, *,
                       extra_obligations: Sequence[ProofObligation] = ()) -> ProofBundle:
    nodes = dict(system.nodes)
    obligations = []
    for i, wire in enumerate(system.wires):
        source, = [p for p in nodes[wire.source_node].outputs if p.name == wire.source_port]
        target, = [p for p in nodes[wire.target_node].inputs if p.name == wire.target_port]
        obligations.append(ProofObligation(f"wire:{i}", f"wire_{i}_dimensions",
                           ir.LeanDimEq(source.dimension, target.dimension), "structural", "dimension",
                           ("Foundations.Units",), ("rfl",)))
    reactions = [r for node in nodes.values() for r in node.reactions]
    if reactions and system.species:
        obligations.append(_balance(system.species, reactions))
    for bridge in system.bridges:
        obligations.append(ProofObligation(bridge.bridge_id, bridge.theorem_name, bridge.wrapper_statement,
                           "structural", "bridge", bridge.imported_modules, bridge.wrapper_proof_steps))
    raw = [*obligations, *(o for node in nodes.values() for o in node.obligations), *extra_obligations]
    seen: dict[str, tuple[str, tuple[str, ...]]] = {}
    unique = []
    for o in raw:
        sig = (o.lean_statement.canonical_json(), o.required_modules)
        if seen.get(o.theorem_name) == sig:
            continue
        seen.setdefault(o.theorem_name, sig)
        unique.append(o)
    modules = tuple(dict.fromkeys(m for o in unique for m in o.required_modules))
    return ProofBundle(module_prefix, tuple(unique), modules, system.bridges)


def _imports(bundle, backend):
    modules = bundle.imported_modules
    if any(m not in modules for o in bundle.obligations for m in o.required_modules):
        raise ValueError("bundle omits an obligation's required module")
    lines = [import_line(m, backend=backend) for m in modules]
    if tuple(map(extract_logical_module, lines)) != tuple(modules):
        raise ValueError("unexpected qualified library imports")
    return lines

def _qualify(source, bundle, backend):
    for module in sorted(bundle.imported_modules, key=len, reverse=True):
        source = re.sub(r"\bChemlib\." + re.escape(module) + r"\b", backend.qualify_module(module), source)
    return source

def render_statement_lean(bundle: ProofBundle, *, backend: LeanLibraryBackend) -> str:
    lines = _imports(bundle, backend)
    if any("(nhds " in o.lean_statement.render() for o in bundle.obligations):
        lines.append("open scoped Topology")
    for o in bundle.obligations:
        term = _qualify(o.lean_statement.render(), bundle, backend)
        lines.extend(("", f"def {check_lean_ident(o.statement_name)} : Prop := {term}"))
    return "\n".join(lines) + "\n"

def render_initial_proof_lean(bundle: ProofBundle, *, backend: LeanLibraryBackend,
                              reference_proofs: Mapping[str, str] | None = None) -> str:
    reference = (reference_proofs or {}).get(
        sha256(render_statement_lean(bundle, backend=backend).encode()).hexdigest(), "by sorry")
    lines = [f"import {check_lean_ident(bundle.module_prefix)}Statement"]
    for o in bundle.obligations:
        header = f"theorem {check_lean_ident(o.theorem_name)} : {check_lean_ident(o.statement_name)} :="
        if o.tier == "emergent_ref":
            body = reference
            if not re.match(r"by\b", body.strip()):
                body = "by\n  " + body.strip().replace("\n", "\n  ")
        elif o.hint_tactics:
            formatted = []
            for line in "\n".join(o.hint_tactics).splitlines():
                if len(line) <= 96 or not (o.kind == "bridge" or line.startswith("exact ")):
                    formatted.append(line)
                    continue
                head, sep, tactics = line.partition(" := by ")
                parts = [head + " := by", *("  " + t for t in tactics.split("; "))] if sep else [line]
                for part in parts:
                    indent = len(part) - len(part.lstrip())
                    formatted.append(textwrap.fill(part, width=96, subsequent_indent=" " * (indent + 4),
                        break_long_words=False, break_on_hyphens=False))
            steps = "\n  ".join(formatted)
            body = f"by\n  unfold {o.statement_name}\n  {steps}"
        else:
            tactics = "first | rfl | decide" + (" | norm_num" if bundle.imported_modules else "")
            body = f"by\n  unfold {o.statement_name}\n  {tactics}"
        if len(header) + 3 > 100:
            header = header.replace(" : ", " :\n    ")
        lines.extend(("", header + " " + _qualify(body, bundle, backend)))
    source = "\n".join(lines) + "\n"
    guard = check_proof_source_safety(source, (bundle.module_prefix + "Statement",))
    if not guard.passed:
        raise ValueError(guard.message)
    return source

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
        return CheckResult(ir.CHECK_CERT_IMPORT_MISMATCH, False, f"expected {sorted(allowed)}, got {imports}")
    source = re.sub(r"\bset_option[ \t]+maxHeartbeats[ \t]+[0-9]+[ \t]+in\b", "", source)
    forbidden = re.search(r'["`«»#]|@\[|\b(set_option|macro(?:_rules)?|elab(?:_rules)?|syntax|attribute|unsafe|'
                          r'implemented_by|extern|opaque|axiom|run_cmd|run_tac|initialize|builtin_initialize|partial|'
                          r'infix[lr]?|prefix|postfix|meta|run_meta|by_elab|do|native_decide|notation|declare_syntax_cat|command_elab|include_str)\b', source)
    if depth or forbidden:
        return CheckResult(ir.CHECK_CERT_FORBIDDEN_DECL, False, "forbidden Lean syntax: " +
                           (forbidden[0] if forbidden else "invalid comment"))
    # A bare module token after a newline may continue a Lean import command.
    if declarations and not re.match(r"(?:open|namespace|section|end|set_option|noncomputable|"
                                     r"private|protected|def|lemma|theorem|example|abbrev)\b", declarations):
        return CheckResult(ir.CHECK_CERT_IMPORT_MISMATCH, False, "unexpected end of import header")
    return CheckResult(ir.CHECK_CERT_FORBIDDEN_DECL, True, "source and imports checked")


def _manifest(bundle, env, statement, system_hash):
    prefix = check_lean_ident(bundle.module_prefix)
    return dict(statement_module=prefix + "Statement", proof_module=prefix + "Proof",
                statement_file=prefix + "Statement.lean", proof_file=prefix + "Proof.lean",
                imported_modules=list(bundle.imported_modules), system_sha256=system_hash,
                imported_module_olean_sha256={m: env["backend"].module_olean_sha256(m) for m in bundle.imported_modules},
                statement_sha256=sha256(statement).hexdigest(), axiom_profile="standard_only",
                required_theorems=list(map(list, bundle.required_theorems)),
                **{k: env[k] for k in ("core_olean_sha256", "alpha_olean_sha256", "lake_manifest_sha256",
                                        "lean_toolchain") if env[k] is not None})


def generate_certificate(bundle: ProofBundle, cert_dir: Path | str, *, formalchem_root=None,
                         system_sha256: str = "", initial_proof_source: str | None = None,
                         reference_proofs: Mapping[str, str] | None = None) -> Path:
    root, directory = resolve_formalchem_root(formalchem_root), Path(cert_dir).resolve()
    if any(directory.is_relative_to(p.resolve()) for p in (root, root.parent / "chemlib", root.parent / "FormalChem")):
        raise ValueError("certificate destination inside upstream library")
    env = preflight_lean_env(root)
    statement = render_statement_lean(bundle, backend=env["backend"]).encode()
    proof = initial_proof_source if initial_proof_source is not None else render_initial_proof_lean(
        bundle, backend=env["backend"], reference_proofs=reference_proofs)
    manifest = _manifest(bundle, env, statement, system_sha256)
    files = {manifest["statement_file"]: statement, manifest["proof_file"]: proof.encode(),
             "certificate_manifest.json": (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode()}
    directory.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=directory) as temp:
        for name, data in files.items():
            (Path(temp) / name).write_bytes(data)
        for name in files:
            (Path(temp) / name).replace(directory / name)
    return directory / "certificate_manifest.json"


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
    return subprocess.run([env["lean_bin"], "-DautoImplicit=false", "-DrelaxedAutoImplicit=false", *args],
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


def verify_certificate(cert_dir, manifest_path, expected_bundle: ProofBundle, *, formalchem_root=None,
                       verify_canonical_regeneration: bool = True, timeout: int = 180,
                       locked_statement_bytes: bytes | None = None,
                       locked_manifest_bytes: bytes | None = None) -> VerificationResult:
    start = time.monotonic_ns()
    bundle, raw_dir = expected_bundle, Path(cert_dir)
    stage, checks, digest, system_hash = "PREFLIGHT", [], "", ""
    regenerated, axioms, names = False, (), ()
    try:
        env = preflight_lean_env(resolve_formalchem_root(formalchem_root))
        stage = "HASH_LOCK"
        if raw_dir.is_symlink():
            raise ValueError("certificate directory is a symbolic link")
        directory = raw_dir.resolve()
        path = Path(manifest_path)
        if path.is_symlink():
            raise ValueError("manifest path is a symbolic link")
        path = directory / path if path.parent == Path(".") else path.parent.resolve() / path.name
        if path != directory / "certificate_manifest.json":
            raise ValueError("unexpected manifest location")
        raw = _read_source(path)
        if locked_manifest_bytes is not None and raw != locked_manifest_bytes:
            raise ValueError("manifest differs from memory lock")
        manifest = json.loads(raw)
        prefix = check_lean_ident(bundle.module_prefix)
        stmt, proof = prefix + "Statement", prefix + "Proof"
        statement = _read_source(directory / (stmt + ".lean"))
        if locked_statement_bytes is not None and statement != locked_statement_bytes:
            raise ValueError("statement differs from memory lock")
        digest = sha256(statement).hexdigest()
        system_hash = manifest["system_sha256"]
        if not isinstance(system_hash, str):
            raise ValueError("invalid system digest")
        expected = _manifest(bundle, env, statement, system_hash)
        stage = "IMPORT_MISMATCH"
        if expected["imported_modules"] != manifest["imported_modules"]:
            raise ValueError("manifest imports differ from expected bundle")
        candidate = _read_source(directory / (proof + ".lean"))
        allowed = _imports(bundle, env["backend"])
        for data, imports, optional in ((statement, allowed, ()), (candidate, (stmt,), allowed)):
            check = check_proof_source_safety(data.decode(), imports, optional_imports=optional)
            if not check.passed:
                stage = "IMPORT_MISMATCH" if check.check_id == ir.CHECK_CERT_IMPORT_MISMATCH else "FORBIDDEN_DECL"
                raise ValueError(check.message)
        stage = "HASH_LOCK"
        if expected != manifest:
            raise ValueError("certificate manifest mismatch: " + ", ".join(
                k for k in expected.keys() | manifest.keys() if expected.get(k) != manifest.get(k)))
        if not verify_canonical_regeneration or statement != render_statement_lean(bundle, backend=env["backend"]).encode():
            raise ValueError("canonical statement regeneration required")
        regenerated = True
        checks.append(CheckResult(ir.CHECK_CERT_HASH_LOCK, True, "canonical bytes and library digests matched"))
        stage = "COMPILE_FAILED"
        with tempfile.TemporaryDirectory() as temp:
            build = Path(temp)
            for mod, data in ((stmt, statement), (proof, candidate)):
                _compile(env, build, mod + ".lean", data, timeout)
            audit = _audit_source(stmt, proof, bundle.required_theorems)
            run = _lean_run(env, build, ["--json", "--stdin"], timeout, audit)
            messages = [json.loads(line) for line in run.stdout.splitlines() if line.strip()]
            infos = [m["data"] for m in messages if m.get("severity") == "information"]
            errors = [m["data"] for m in messages if m.get("severity") == "error"]
            for i, (stage, marker) in enumerate((("FORBIDDEN_DECL", "declarations checked"),
                                                 ("TYPE_BINDING", "types checked"))):
                if infos[i:i + 1] != [marker]:
                    raise ValueError("\n".join(errors) or run.stderr or "incomplete kernel audit")
            stage = "AXIOM_AUDIT"
            if run.returncode or errors or len(infos) != 3:
                raise ValueError("\n".join(errors) or run.stderr or "incomplete axiom audit")
            report = json.loads(infos[2])
            required = tuple(n for n, _ in bundle.required_theorems)
            if sorted(n for n, _ in report) != sorted(required):
                raise ValueError("missing theorem axiom report")
            names, axioms = required, tuple((n, tuple(sorted(ax))) for n, ax in report)
        checks.append(CheckResult(ir.CHECK_CERT_AXIOM_AUDIT, True, "kernel types, owners and axioms checked"))
        status, failed = ir.STATUS_CERT_VERIFIED, None
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        if isinstance(exc, subprocess.TimeoutExpired):
            stage = "NOT_RUN"
        status, failed = getattr(ir, "STATUS_CERT_" + ("PREFLIGHT_FAILED" if stage == "PREFLIGHT" else stage)), getattr(ir, "CHECK_CERT_" + stage)
        checks.append(CheckResult(failed, False, str(exc)))
    return VerificationResult(status, failed, tuple(checks), digest, names, axioms, system_hash,
                              Fraction(time.monotonic_ns() - start, 10**9), regenerated)


def lint_proof_lean(cert_dir, bundle: ProofBundle, *, formalchem_root=None, timeout=180) -> tuple[bool, tuple[str, ...]]:
    """Lint the exact Proof.lean bytes against a freshly compiled canonical statement."""
    try:
        env = preflight_lean_env(resolve_formalchem_root(formalchem_root))
        directory = Path(cert_dir)
        stmt = check_lean_ident(bundle.module_prefix) + "Statement"
        name = bundle.module_prefix + "Proof.lean"
        proof = _read_source(directory / name)
        guard = check_proof_source_safety(proof.decode(), (stmt,), optional_imports=_imports(bundle, env["backend"]))
        if not guard.passed:
            raise ValueError(guard.message)
        canonical = render_statement_lean(bundle, backend=env["backend"]).encode()
        if _read_source(directory / (stmt + ".lean")) != canonical:
            raise ValueError("statement differs from canonical regeneration")
        with tempfile.TemporaryDirectory() as temp:
            _compile(env, Path(temp), stmt + ".lean", canonical, timeout)
            output = _compile(env, Path(temp), name, proof, timeout, lint=True)
            problems = tuple(line for line in output.splitlines()
                             if json.loads(line).get("severity") in ("warning", "error"))
            return not problems, problems
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        return False, (str(exc),)
