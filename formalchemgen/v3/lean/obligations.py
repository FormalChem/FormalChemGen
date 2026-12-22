"""Compile only closed, candidate-bound propositions from trusted templates."""

from __future__ import annotations

import json
from pathlib import Path
import re
import subprocess

from ... import cert
from ..contracts import MechanismCandidate
from ..contracts.verdict import L4
from .catalog import CATALOG, ELEMENT_BALANCED, POSITIVE_BALANCING, Constraint


def _commit(project):
    if not (project / ".git").exists():
        return None
    try:
        result = subprocess.run(["git", "rev-parse", "--verify", "HEAD"], cwd=project,
                                text=True, capture_output=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return None
    value = result.stdout.strip()
    return value if not result.returncode and re.fullmatch("[0-9a-f]{40}", value) else None


def _conservation_rows(species):
    elements = sorted({key for s in species for key in s["composition"]})
    rows = [[s["composition"].get(e, 0) for s in species] for e in elements]
    rows.extend([s[key] for s in species] for key in ("sites", "charge"))
    return rows


def _element_balance(name, species, reactions, counts):
    net = [[r["products"].get(s["name"], 0) - r["reactants"].get(s["name"], 0)
            for r in reactions] for s in species]
    declaration = ELEMENT_BALANCED.declaration
    statement = f"""def {name}_statement : Prop :=
    {declaration}
    {cert._matrix(counts)}
    {cert._matrix(net)}"""
    proof = f"""theorem {name} : {name}_statement := by
  unfold {name}_statement {declaration}
  decide"""
    return statement, proof


def _positive_balance(name, species, reaction, counts):
    # Use the supplied coefficients as witnesses for the forward implication
    # of Stiemke's alternative. The conclusion rules out a separating weight.
    defs, witnesses = [], []
    for side in ("reactants", "products"):
        coeffs = reaction[side]
        cols = [i for i, s in enumerate(species) if s["name"] in coeffs]
        matrix = cert._matrix([[row[i] for i in cols] for row in counts])
        defs.append(f"def {name}_{side} : Matrix (Fin {len(counts)}) (Fin {len(cols)}) ℤ :=\n    {matrix}")
        witnesses.append("![" + ", ".join(str(coeffs[species[i]["name"]]) for i in cols) + "]")
    left, right = (f"{name}_{s}" for s in ("reactants", "products"))
    defs.append(f"""def {name}_statement : Prop :=
    ¬ ∃ w : Fin {len(counts)} → ℝ,
      ((∀ r, 0 ≤ ((castReal {left})ᵀ *ᵥ w) r) ∧
       (∀ p, ((castReal {right})ᵀ *ᵥ w) p ≤ 0)) ∧
      ((∃ r, 0 < ((castReal {left})ᵀ *ᵥ w) r) ∨
       (∃ p, ((castReal {right})ᵀ *ᵥ w) p < 0))""")
    proof = f"""theorem {name} : {name}_statement := by
  unfold {name}_statement
  apply ({POSITIVE_BALANCING.declaration}
    {left} {right}).mp
  refine ⟨{witnesses[0]}, {witnesses[1]}, ?_, ?_, ?_⟩
  · decide
  · decide
  · unfold FormalChem.Foundations.ReactionBalancing.IsBalancedReaction
    decide"""
    return "\n\n".join(defs), proof


def _claims(record):
    network = record["stoichiometry"]
    species, reactions = network["species"], network["reactions"]
    counts = _conservation_rows(species)
    for i, row in enumerate(record["proof_obligations"]):
        constraint = Constraint(row["module_path"], row["declaration"])
        if constraint not in CATALOG:
            raise cert.ForbiddenLeanSource("unapproved module and declaration pair")
        bindings = row["premise_bindings"]
        if bindings.keys() - {"reaction"}:
            continue
        selected = [r for r in reactions if not bindings or r["name"] == bindings["reaction"]]
        if not selected or not any(map(any, counts)):
            continue
        name = f"obligation{i}"
        if constraint == ELEMENT_BALANCED:
            parts = _element_balance(name, species, selected, counts)
        elif (constraint == POSITIVE_BALANCING and "reaction" in bindings and len(selected) == 1
              and selected[0]["reactants"] and selected[0]["products"]):
            parts = _positive_balance(name, species, selected[0], counts)
        else:
            continue
        yield row["obligation_id"], constraint, name, parts


def _sources(candidate, claims, env):
    prefix = "V" + candidate.candidate_sha256[:12]
    modules = {constraint.module_path for _, constraint, _, _ in claims}
    modules.add(ELEMENT_BALANCED.module_path)
    imports, hashes = cert.resolve_imports(env["backend"], sorted(modules))
    statements = ["\n".join(imports)]
    if POSITIVE_BALANCING.module_path in modules:
        statements.append("open Matrix Chemlib.Foundations.Stoichiometry")
    proofs = [f"import {prefix}Statement"]
    pairs, ids = [], {}
    for key, _, name, (statement, proof) in claims:
        statements.append(statement)
        proofs.append(proof)
        pairs.append((name, name + "_statement"))
        ids[name] = key
    files = {}
    for suffix, lines, required in (("Statement", statements, imports),
                                    ("Proof", proofs, [prefix + "Statement"])):
        source = "\n\n".join(lines) + "\n"
        guard = cert.check_proof_source_safety(source, required)
        if not guard.passed:
            raise cert.ForbiddenLeanSource(guard.message)
        files[prefix + suffix + ".lean"] = source.encode()
    manifest = dict(candidate_sha256=candidate.candidate_sha256, module_prefix=prefix,
                    required_theorems=pairs, obligation_ids=ids, imported_module_olean_sha256=hashes,
                    core_olean_sha256=env["core_olean_sha256"], alpha_olean_sha256=env["alpha_olean_sha256"],
                    lean_toolchain=env["lean_toolchain"], lake_manifest_sha256=env["lake_manifest_sha256"],
                    axiom_profile="standard_only")
    files["certificate_manifest.json"] = (json.dumps(manifest, sort_keys=True, indent=2) + "\n").encode()
    return manifest, files


def _save_or_compare(directory, root, files):
    """Never replace supplied evidence or write into the upstream Lake projects."""
    raw_dir = Path(directory)
    if raw_dir.is_symlink():
        raise ValueError("certificate destination must not be a symlink")
    target = raw_dir.resolve()
    if any(target.is_relative_to(p.resolve()) for p in (root, root.parent / "chemlib", root.parent / "FormalChem")):
        raise ValueError("certificate destination inside upstream library")
    target.mkdir(parents=True, exist_ok=True)
    if any((target / name).exists() or (target / name).is_symlink() for name in files):
        try:
            return all(cert._read_source(target / name) == data for name, data in files.items())
        except (OSError, ValueError):
            return False
    for name, data in files.items():
        with (target / name).open("xb") as stream:
            stream.write(data)
    return True


def verify_obligations(candidate: MechanismCandidate, *, formalchem_root=None, out_dir=None,
                       timeout=180, random_seed=0) -> dict:
    """Return the verdict layer, tool versions and an independent theorem audit.

    An empty binding on ElementBalanced selects the entire network. A reaction
    binding selects exactly one named reaction. Other premises remain uncovered
    until a corresponding candidate-specific proof template is available.
    """
    if not isinstance(candidate, MechanismCandidate):
        raise TypeError("expected MechanismCandidate")
    if type(random_seed) is not int or random_seed < 0 or random_seed.bit_length() > 256:
        raise ValueError("invalid random seed")
    record = candidate.to_dict()
    ids = [row["obligation_id"] for row in record["proof_obligations"]]
    versions = dict(lean_toolchain=None, formalchem_commit=None, chemlib_commit=None,
                    z3_version=None, random_seed=random_seed)

    def result(status, reason=None, *, proved=(), axioms=None, diagnostic=""):
        layer = dict(status=status, reason_codes=[reason] if reason else [],
                     proved_obligations=list(proved), unproved_obligations=[i for i in ids if i not in proved])
        return {L4: layer, "tool_versions": versions, "axioms_by_theorem": axioms or {},
                "diagnostic": diagnostic}

    if not ids:
        return result("failed", "L4_EMPTY_OBLIGATIONS_REJECTED")
    try:
        claims = list(_claims(record))
        if not claims:
            return result("not_run", "L4_LEAN_NOT_RUN")
        root = cert.resolve_formalchem_root(formalchem_root, prefer_dual=True)
        env = cert.preflight_lean_env(root)
        env["single_thread"] = True
        backend = env["backend"]
        dual = any(m.startswith("FormalChem.") for m in backend.qualified_modules)
        package = root / ".lake/packages/chemlib"
        chemlib = package if backend.sentinel_path.is_relative_to(package) else root
        versions.update(lean_toolchain=env["lean_toolchain"],
                        formalchem_commit=_commit(root) if dual else None,
                        chemlib_commit=_commit(chemlib) if backend.root_namespace == "Chemlib" else None)
        manifest, files = _sources(candidate, claims, env)
        axioms = cert._compile_and_audit(env, files, manifest["module_prefix"],
                                         manifest["required_theorems"], timeout)
        if out_dir is not None and not _save_or_compare(out_dir, root, files):
            return result("failed", "L4_HASH_LOCK_MISMATCH")
        proved = list(manifest["obligation_ids"].values())
        return result("verified", proved=proved, axioms=axioms)
    except cert.ForbiddenLeanSource as exc:
        return result("failed", "L4_FORBIDDEN_AXIOM_OR_SYNTAX", diagnostic=str(exc))
    except cert.LeanLintWarning as exc:
        return result("failed", "L4_LINTER_WARNING", diagnostic=str(exc))
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        return result("failed", "L4_LEAN_COMPILE_FAILED", diagnostic=str(exc))
