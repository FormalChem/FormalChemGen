"""Replay dual-library discovery, declaration checks and kernel certification."""

import argparse
from collections import Counter
from importlib.resources import files
import json
from pathlib import Path
import tempfile

from ... import cert
from ..contracts import MechanismCandidate, aggregate_verdict, seal, validate_contract
from ..contracts.verdict import L3, L4
from .catalog import CATALOG, ELEMENT_BALANCED, POSITIVE_BALANCING, SUPPORT_MODULES
from .obligations import verify_obligations


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def check_discovery(root, backend):
    modules = backend.qualified_modules
    counts = Counter(m.partition(".")[0] for m in modules)
    require(counts.keys() == {"Chemlib", "FormalChem"}, "missing chemistry library")
    require(len(modules) == len({m.partition(".")[2] for m in modules}), "ambiguous logical module")
    orphans = 0
    for ns, project in (("FormalChem", root), ("Chemlib", root / ".lake/packages/chemlib")):
        build = project / ".lake/build/lib/lean"
        for path in (build / ns).rglob("*.olean"):
            relative = path.relative_to(build)
            module = ".".join(relative.with_suffix("").parts)
            if module == "Chemlib.LintAll":
                require(module not in modules, "lint module was trusted")
                continue
            if not (project / relative.with_suffix(".lean")).is_file():
                orphans += 1
                require(module not in modules, "orphan module was trusted")
    require(orphans == backend.orphan_oleans_excluded, "incorrect orphan count")
    print(f"Chemlib={counts['Chemlib']} FormalChem={counts['FormalChem']} "
          f"orphan_oleans_excluded={orphans} collisions=0", flush=True)


def check_declarations(env):
    modules = {c.module_path for c in CATALOG} | set(SUPPORT_MODULES)
    imports, _ = cert.resolve_imports(env["backend"], sorted(modules))
    source = "\n".join([*imports, *(f"#check {c.declaration}" for c in CATALOG)]) + "\n"
    with tempfile.TemporaryDirectory() as temp:
        run = cert._lean_run(env, Path(temp), ["--json", "--stdin"], 180, source)
    require(not run.returncode and not run.stderr, run.stderr or run.stdout)
    messages = [json.loads(line) for line in run.stdout.splitlines()]
    require(len(messages) == len(CATALOG) and all(m["severity"] == "information" for m in messages),
            run.stdout)
    print(f"{len(modules)} imports and {len(messages)} declaration checks passed", flush=True)


def check_rejections(env, fields, root):
    empty = MechanismCandidate.build(**dict(fields, proof_obligations=[]))
    layer = verify_obligations(empty, formalchem_root=root)[L4]
    require(layer["status"] == "failed" and layer["reason_codes"] == ["L4_EMPTY_OBLIGATIONS_REJECTED"],
            "empty obligations accepted")
    for fragment in ("axiom unsound : False", "theorem fake : False := by sorry",
                     "theorem fake : True := by native_decide", "set_option warningAsError false"):
        require(not cert.check_proof_source_safety(fragment, ()).passed, "forbidden syntax accepted")

    # The local statement and proof contain no axiom declaration. CollectAxioms
    # must still catch a nonstandard dependency inherited from a third module.
    negative = {
        "ProbeDependency.lean": b"axiom probeAssumption : False\n",
        "ProbeStatement.lean": b"import ProbeDependency\ndef probeStatement : Prop := False\n",
        "ProbeProof.lean": b"import ProbeStatement\ntheorem probeProof : probeStatement := probeAssumption\n",
    }
    try:
        cert._compile_and_audit(env, negative, "Probe", [("probeProof", "probeStatement")], 180)
    except cert.ForbiddenLeanSource as exc:
        require("forbidden axiom" in str(exc) and "probeAssumption" in str(exc), str(exc))
    else:
        raise AssertionError("transitive nonstandard axiom accepted")
    print("Empty obligations, forbidden syntax and transitive nonstandard axiom rejected", flush=True)


def check_candidate(records, fields, root):
    row = fields["proof_obligations"][0]
    positive = dict(row, obligation_id="positive", module_path=POSITIVE_BALANCING.module_path,
                    declaration=POSITIVE_BALANCING.declaration)
    unknown = dict(row, obligation_id="unbound", premise_bindings={"reaction": "unspecified"})
    candidate = MechanismCandidate.build(**dict(fields, proof_obligations=[row, positive, unknown]))
    with tempfile.TemporaryDirectory() as temp:
        result = verify_obligations(candidate, out_dir=temp, formalchem_root=root)
        layer = result[L4]
        require(layer["status"] == "verified" and layer["proved_obligations"] == ["balance", "positive"]
                and layer["unproved_obligations"] == ["unbound"], result)
        manifest = json.loads((Path(temp) / "certificate_manifest.json").read_bytes())
        require(set(manifest["imported_module_olean_sha256"]) ==
                {ELEMENT_BALANCED.module_path, POSITIVE_BALANCING.module_path}, "missing import lock")
    axioms = result["axioms_by_theorem"]
    require(len(axioms) == 2 and all(set(a) <= {"propext", "Classical.choice", "Quot.sound"}
                                      for a in axioms.values()), "incorrect axiom profile")
    verdict = records["verdict"]
    verdict["layers"][L4] = layer
    verdict["system_ref_id"] = "fcg:" + candidate.revision_sha256
    verdict["input_digests"].update(candidate_sha256=candidate.candidate_sha256,
                                    oracle_request_sha256s=[], oracle_response_sha256s=[])
    verdict["layers"][L3].update(status="not_run", reason_codes=["L3_NOT_RUN"])
    verdict["tool_versions"] = result["tool_versions"]
    verdict.update(aggregate_verdict(verdict["layers"]))
    validate_contract(seal(verdict), candidate=candidate.to_dict())
    print(json.dumps(result, sort_keys=True), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--formalchem-root", type=Path)
    args = parser.parse_args()
    root = cert.resolve_formalchem_root(args.formalchem_root, prefer_dual=True)
    env = cert.preflight_lean_env(root)
    env["single_thread"] = True
    check_discovery(root, env["backend"])
    check_declarations(env)
    records = json.loads(files("formalchemgen.v3.contracts").joinpath("golden_vectors.json").read_bytes())["positive"]
    fields = {k: v for k, v in records["candidate"].items()
              if k not in ("schema", "candidate_sha256", "revision_sha256", "structural_sha256")}
    check_candidate(records, fields, root)
    check_rejections(env, fields, root)
    print("v3 Lean verification passed")


if __name__ == "__main__":
    main()
