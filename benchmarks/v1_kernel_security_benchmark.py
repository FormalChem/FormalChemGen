"""Check certificate integrity with isolated, disposable proof fixtures."""
import argparse
from hashlib import sha256
import json
import shutil
from pathlib import Path
import tempfile

import formalchemgen as f


def check(condition, message):
    if not condition:
        raise AssertionError(message)


def benchmark_cli(suite):
    parser = argparse.ArgumentParser(description=suite.__doc__)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--formalchem-root", type=Path)
    args = parser.parse_args()
    passed = list(suite(args.formalchem_root))
    result = {"passed": len(passed), "checks": passed}
    print(json.dumps(result, sort_keys=True) if args.json else f"{len(passed)} passed\n" + "\n".join(passed))


def security(root):
    catalog = f.load_default_catalog()
    m = catalog.get("stokes_einstein")
    system = f.seed_system("diffusion", m.domain_tag, {"law": m})
    bundle = f.build_proof_bundle(system, "Baseline")
    with tempfile.TemporaryDirectory() as tmp:
        directory = Path(tmp)
        manifest = f.generate_certificate(bundle, directory, formalchem_root=root)
        statement = directory / "BaselineStatement.lean"
        proof = directory / "BaselineProof.lean"
        original = proof.read_text()
        stmt = statement.read_bytes()

        def verify(**kwargs):
            return f.verify_certificate(directory, manifest, bundle, formalchem_root=root, **kwargs)
        result = verify()
        check(result.status == f.STATUS_CERT_VERIFIED and result.verified_theorems, result.checks)
        yield "canonical certificate and kernel audit"
        ok, warnings = f.lint_proof_lean(directory, bundle, formalchem_root=root)
        check(ok and not warnings, warnings)
        yield "zero proof lint warnings"
        statement.write_bytes(stmt + b" ")
        check(verify().status == f.STATUS_CERT_HASH_LOCK, "statement lock")
        statement.write_bytes(stmt)
        yield "changed statement rejected"

        cases = [("import", "import Mathlib\n" + original, f.STATUS_CERT_IMPORT_MISMATCH),
                 ("macro", original + "\nmacro", f.STATUS_CERT_FORBIDDEN_DECL),
                 ("option", original + "\nset_option autoImplicit true", f.STATUS_CERT_FORBIDDEN_DECL),
                 ("axiom", original + "\naxiom sample : True", f.STATUS_CERT_FORBIDDEN_DECL)]
        name, prop = bundle.required_theorems[0]
        header = "import BaselineStatement\n"
        cases += [("sorry", header + f"theorem {name} : {prop} := by sorry\n", None),
                  ("binding", header + f"theorem {name} : True := True.intro\n", f.STATUS_CERT_TYPE_BINDING)]
        for label, candidate, expected in cases:
            proof.write_text(candidate)
            result = verify()
            allowed = {expected} if expected else {f.STATUS_CERT_AXIOM_AUDIT, f.STATUS_CERT_NOT_PROVED}
            check(result.status in allowed, (label, result))
            yield f"{label} rejected"
        proof.write_text(original)
        # Change a copied compiled module while preserving the facade, sources and manifest.
        with tempfile.TemporaryDirectory() as tmp_root:
            upstream = f.resolve_formalchem_root(root)
            backend = f.detect_lean_library_backend(upstream)
            shadow = Path(tmp_root)
            library = shadow / ".lake/build/lib/lean"
            library.mkdir(parents=True)
            for filename in ("lean-toolchain", "lake-manifest.json"):
                shutil.copyfile(upstream / filename, shadow / filename)
            shutil.copyfile(backend.sentinel_path, library / backend.sentinel_path.name)
            for logical in bundle.imported_modules:
                relative = Path(*backend.qualify_module(logical).split(".")).with_suffix(".olean")
                copy = library / relative
                copy.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(backend.module_olean_path(logical), copy)
            with copy.open("ab") as stream:
                stream.write(b"drift")
            drift = f.verify_certificate(directory, manifest, bundle, formalchem_root=shadow)
            check(drift.status == f.STATUS_CERT_HASH_LOCK and
                  "imported_module_olean_sha256" in drift.checks[-1].message, drift.checks)
        yield "per-module compiled library drift rejected"
        check(verify(timeout=0).status == f.STATUS_CERT_NOT_RUN, "compile timeout")
        yield "timeout classified as not_run"
        copy = directory / "saved-proof"
        proof.rename(copy)
        proof.symlink_to(copy.name)
        check(verify().status != f.STATUS_CERT_VERIFIED, "symlink accepted")
        yield "symbolic link rejected"

        # A separate small obligation exercises genuine tactic repair and the exact-byte lookup.
        ob = f.ProofObligation("identity", "identityLaw", f.LeanBinOp("=", f.LeanRat(1), f.LeanRat(1)),
                               "emergent_ref", "identity", ())
        simple = f.ProofBundle("Repair", (ob,))
        initial = "import RepairStatement\ntheorem identityLaw : identityLaw_stmt := by sorry\n"
        report = f.run_proof_repair_loop(simple, initial, f.OfflineTacticProver(), formalchem_root=root,
                                         max_attempts=1)
        check(report.status == f.STATUS_REPAIR_VERIFIED and len(report.attempts) == 2, report)
        yield "offline tactic repair"
        reference = f.OfflineTacticProver({sha256(stmt).hexdigest(): original})
        check(reference(stmt.decode(), "", "", 1) == original and
              reference(stmt.decode() + " ", "", "", 1) != original, "reference lock")
        yield "one-byte statement change invalidates reference"


if __name__ == "__main__":
    benchmark_cli(security)
