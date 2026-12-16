"""Exercise compiled layouts, the morphism catalog and three independent monotonicity chains."""
from dataclasses import replace
from pathlib import Path
import tempfile

import formalchemgen as f
from benchmarks.v1_kernel_security_benchmark import benchmark_cli, check


def rejects(fn, *args):
    try:
        fn(*args)
    except ValueError:
        return
    raise AssertionError("expected rejection")


def catalog_suite(root):
    backend = f.detect_lean_library_backend(f.resolve_formalchem_root(root))
    modules = backend.discovered_modules
    check(len(modules) >= 136 and all("LintAll" not in m for m in modules), len(modules))
    for name in ("ArrheniusLaw", "DetailedBalance"):
        check(sum(m.endswith("." + name) for m in modules) == 2, name)
    yield f"{len(modules)} compiled modules, full-path collision names and lint exclusion"
    for packaged, ns in ((False, "Chemlib"), (True, "Chemlib"), (False, "ChemPaperLib")):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            build = Path(".lake/build/lib/lean")
            library = (project / ".lake/packages/chemlib" if packaged else project) / build
            (library / ns).mkdir(parents=True)
            (library / (ns + ".olean")).write_bytes(b"root")
            (library / ns / "Law.olean").write_bytes(b"law")
            detected = f.detect_lean_library_backend(project)
            check(detected.qualify_module("Law") == ns + ".Law", (packaged, ns))
            if ns == "Chemlib" and not packaged:
                other = project / ".lake/packages/chemlib" / build / ns
                other.mkdir(parents=True)
                (other / "Law.olean").write_bytes(b"conflict")
                rejects(f.detect_lean_library_backend, project)
    yield "three layouts and cross-directory conflict rejection"
    catalog = f.load_default_catalog()
    morphisms = catalog.all_morphisms()
    counts = (len(morphisms), len({m.domain_tag for m in morphisms}), len(catalog.validate_against_backend(backend)))
    check(all(a >= b for a, b in zip(counts, (36, 16, 34))), counts)
    for m in morphisms:
        for p in (*m.inputs, *m.outputs):
            lookup = catalog.find_consumers if p.direction == "in" else catalog.find_producers
            check((m.morphism_id, p.name) in lookup(p.dimension, p.quantity_kind, carrier=p.carrier), p.name)
    yield f"catalog laws/domains/modules {counts}, all ports indexed"
    def seed(mid):
        return f.seed_system(mid, "open", {mid: catalog.get(mid)})
    a, b = seed("adair_1site"), seed("perrin_mixture")
    wire = f.Wire("adair_1site", "coverage", "perrin_mixture", "coverage", "scalar")
    pair = f.seq(a, b)
    add = f.addition(a, "perrin_mixture", catalog.get("perrin_mixture"), (wire,))
    check(add.structural_sha256() == pair.structural_sha256(), "serial and addition disagree")
    sub = f.substitution(pair, "adair_1site", catalog.get("adair_2site"))
    cross = f.crossover(pair, seed("adair_2site"), "adair_1site", "adair_2site")
    check(sub.structural_sha256() == cross.structural_sha256() and len(f.par(a, b).nodes) == 2, "mutation")
    yield "seq, par, addition, substitution and crossover"
    rejects(f.substitution, a, "adair_1site", catalog.get("adair_1site"))
    rejects(f.addition, a, "perrin_mixture", catalog.get("perrin_mixture"), (wire, wire))
    rejects(f.seq, seed("stokes_einstein"), seed("nernst"))
    yield "dimension mismatch, dual driver and empty mutation rejected"
    constraints = tuple(f.DomainConstraint(key, "affine_le", {"z": c}, r) for key, c, r in
                        (("lower", -1, -2), ("upper", 1, 1), ("redundant", 1, 4)))
    report = f.screen_system(replace(a, system_constraints=constraints, parameter_bounds={"z": f.LinearBound()}))
    check(set(report.unsat_core) == {"lower", "upper"}, report)
    yield "minimal QF_LRA conflict"
    diagram = f.render_diagram(sub)
    check(diagram == f.render_diagram(sub) and all((diagram.svg_text, diagram.dot_text, diagram.json_text)), diagram)
    yield "deterministic SVG, DOT and JSON"
    for chain in (("stokes_einstein", "fick_slab_flux"), ("first_order_decay", "nernst"),
                  ("first_order_decay", "langmuir_activity", "pfr_conversion")):
        system = seed(chain[0])
        for mid in chain[1:]:
            system = f.seq(system, seed(mid))
        check(any(len(b.edge_specs) == len(chain) for b in system.bridges), chain)
        with tempfile.TemporaryDirectory() as tmp:
            bundle = f.build_proof_bundle(system, "Chain")
            manifest = f.generate_certificate(bundle, tmp, formalchem_root=root)
            result = f.verify_certificate(tmp, manifest, bundle, formalchem_root=root)
            check(result.status == f.STATUS_CERT_VERIFIED, result.checks)
            ok, messages = f.lint_proof_lean(tmp, bundle, formalchem_root=root)
            check(ok and not messages, messages)
        yield " -> ".join(chain) + " verified, zero lint warnings"


if __name__ == "__main__":
    benchmark_cli(catalog_suite)
