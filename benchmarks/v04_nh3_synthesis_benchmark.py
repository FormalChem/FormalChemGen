"""End-to-end NH3 graph, interval, empirical feedback and OED benchmark."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from fractions import Fraction as Q
from pathlib import Path
import sys
import tempfile

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from benchmarks import v04_nh3_core_check as core
from examples.nh3_falsification import run_nh3_falsification as experiment
from examples.v03_lab_bridge.run_v03_demo import audit_certificate, interval_inputs
from formalchemgen import (
    RatInterval, apply_falsification_feedback, export_mechanism_ref, export_model_discrepancy_cert,
    export_parameter_intervals, generate_certificate, lab_canonical_sha256, nh3_objectives,
    predict_interval, run_discovery, screen_mechanism, simulate_mechanism, validate_lab_bundle,
    validate_lab_contract, verify_disjointness_lean_witness,
)
from formalchemgen import nh3_electro_models as el, nh3_thermal_models as th
from formalchemgen.cert_nh3 import ALLOWED_MODULES, ammonia_cycle
from formalchemgen.certificate import render_statement_lean, resolve_formalchem_root
from formalchemgen.discover import generate_her_candidates, generate_oer_candidates, generate_reactor_candidates
from formalchemgen.lean_backend import (
    NH3_ALLOWED_LOGICAL_MODULES, detect_lean_library_backend, extract_logical_module, import_line,
)
from formalchemgen.schema import (
    STATUS_CERT_VERIFIED, STATUS_SCREEN_FEASIBLE, STATUS_SIM_PASSED, certificate_module_prefix,
)


def legacy():
    core.legacy()
    # Canonical @1 input_digests from the three v0.3.0 parents at a5cf0c8.
    for factory, expected in (
        (generate_her_candidates, "dc5145cc418d87a9529ec45783dd5597573df084fcfa33a7d9313aa316978f9b"),
        (generate_oer_candidates, "a2abe37efb7d40cb6a4bcbebd0b9d15d9009fcd09b238279ccbcd30334ee0894"),
        (generate_reactor_candidates, "f26741fa20441b2453f2854c35ef1b42bf4dcf9db0ecad08542903bf7aa68ab3"),
    ):
        graph = factory()[0]
        ref = export_mechanism_ref(graph)
        assert ref == export_mechanism_ref(graph, sibling_repo_ref="FormalChemGen@0.3.0")
        box, delta = interval_inputs(graph)
        params = export_parameter_intervals(graph, box)
        pred = predict_interval(graph, param_intervals=box, discrepancy=delta)
        cert = export_model_discrepancy_cert(ref, params, [], pred, cert_id="compat",
                                             operating_domain={}, discrepancy=delta)
        assert lab_canonical_sha256(cert["input_digests"]) == expected
        assert export_mechanism_ref(graph, sibling_repo_ref="FormalChemGen@0.4.1") != ref
    for family in ("elementary_kinetics", "electrolysis_polarization"):
        validate_lab_contract(dict(ref, family=family, source_type="standalone_literature",
                                   equation_sha256=ref["spec_sha256"], spec_sha256=None,
                                   graph_sha256=None, module_prefix=None, required_theorems=[]))


def imports(source):
    assert "sorry" not in source
    for line in source.splitlines():
        words = line.split()
        if words[:1] == ["import"]:
            for token in words[1:]:
                assert token not in {"ChemPaperLib", "Chemlib", "ChemlibAlpha"}, token
                module = extract_logical_module("import " + token)
                if module is not None:
                    assert module in NH3_ALLOWED_LOGICAL_MODULES, module


def certificates(directory):
    root = resolve_formalchem_root()
    library = root / ".lake/build/lib/lean"
    backend = detect_lean_library_backend(root)
    libraries = tuple(dict.fromkeys([
        library,
        *(p.parent for p in (backend.sentinel_path, backend.alpha_sentinel_path) if p is not None),
    ]))
    assert len(ALLOWED_MODULES) == 16
    assert {extract_logical_module("import " + m) for m in ALLOWED_MODULES} == NH3_ALLOWED_LOGICAL_MODULES
    for logical in NH3_ALLOWED_LOGICAL_MODULES:
        module = backend.qualify_module(logical, allowed=NH3_ALLOWED_LOGICAL_MODULES)
        assert any((lib / (module.replace(".", "/") + ".olean")).is_file() for lib in libraries), module
    graphs = (*th.generate_nh3_thermal_candidates(), *el.generate_nh3_electro_candidates(),
              *el.generate_nh3_electro_candidates(frozen_names=True), th.NH3_HAssisted(),
              th.NH3_MvK_PreReduced_Transient(branch="distal_m1", vacancy_order=2),
              th.compose_parallel_cleavage_by_addition(th.NH3_PureDissociative()))
    for g in graphs:
        assert screen_mechanism(g).status == STATUS_SCREEN_FEASIBLE, g.name
        assert simulate_mechanism(g).status == STATUS_SIM_PASSED, g.name
        counts, net, _, _ = ammonia_cycle(g)
        change = {s.name: n for s, n in zip(g.species, net) if n}
        if g.kinetic_spec.family == "nh3_thermal":
            assert change == dict(N2=-1, H2=-3, NH3=2)
            if g.kinetic_spec.vacancy_pinned:
                parent = th.build_nh3_thermal(th.parent_kind(g.kinetic_spec))
                assert g.all_reactions() == parent.all_reactions()
        else:
            assert change == dict(N2=-1, H_plus=-6, e_minus=-6, NH3=2)
            assert all(n == 0 for n, s in zip(counts, g.all_reactions()) if s.name in ("HER", "H1", "H2", "S1"))

    def check(graph):
        prefix = certificate_module_prefix(graph)
        dest = directory / prefix
        manifest = generate_certificate(graph, dest, prefix)
        statement = (dest / (prefix+".lean")).read_text()
        proof = (dest / (prefix+"_check.lean")).read_text()
        imports(statement)
        imports(proof)
        assert "IsTInvariant internalNet" in statement and "(incidence fullNet).mulVec flux" in statement
        if len(th.site_pools(graph)) == 2:
            assert "LinearIndependent" in statement
        result = audit_certificate(graph, dest, manifest, None)
        assert proof.count("#print axioms ") == 7
        assert all("#print axioms " + name in proof for name in result.verified_theorems)
        ref = export_mechanism_ref(graph, verification_result=result)
        assert ref["cert_status"] == "verified" and ref["sibling_repo_ref"] == "FormalChemGen@0.4.1"
        return graph.name, len(result.verified_theorems)

    # The screen uses the default Z3 context. Only the private Lean builds
    # and full-balance solves with local Z3 contexts run concurrently.
    with ThreadPoolExecutor(max_workers=4) as pool:
        for name, count in pool.map(check, graphs):
            print(f"  {name}: {count}/7", flush=True)


def cycle_faults():
    for graph, kept in ((th.NH3_PureDissociative(), {"R1", "R2"}),
                        (el.NH3_Aqueous_CHE_Associative(), {"H1", "H2"}),
                        (el.NH3_LiSEI_BulkMetal(), {"HER"})):
        ids = kept | {"conditions", "coverage"}
        broken = replace(graph, nodes=tuple(n for n in graph.nodes if n.node_id in ids),
                         wires=tuple(w for w in graph.wires if w.target_node in ids))
        try:
            render_statement_lean(broken, "Fault")
        except ValueError as exc:
            assert "ammonia main cycle" in str(exc)
        else:
            raise AssertionError("accepted a graph without a productive cycle")


def evidence(output, card):
    read = experiment.read
    assert len(card["observations"]) == len(list((output / "observations").glob("*.json"))) == 16
    groups, cert_ids = set(), set()
    for row in card["observations"]:
        ident = row["observation_id"]
        obs = read(output / "observations" / (ident + ".json"))
        src = read(experiment.HERE / obs["source"])
        groups.add(src["source_group"])
        validate_lab_contract(obs)
        assert len(obs) == 14 and obs["data_sha256"] == lab_canonical_sha256(src)
        assert obs["dataset_doi"] == src["doi"] and row["certificates_untouched"]
        if src["source_group"] == "andersen2019_choi2020":
            assert obs["uncertainty_type"] == "instrument_spec"
            assert (obs["bound_interpretation"], obs["coverage_factor"]) == ("hard_bound", None)
            assert row["verdict"] == "falsified_hard_bound"
        elif src["source_group"] in ("du2022", "fu2023", "li2024", "hodgetts2026"):
            assert (obs["bound_interpretation"], obs["coverage_factor"]) == ("expanded_uncertainty", "2")
            assert row["verdict"] == "inconsistent_at_coverage"
        else:
            assert obs["uncertainty_type"] == "assumed"
            assert (obs["bound_interpretation"], obs["coverage_factor"]) == ("standard_uncertainty", "1")
            assert row["verdict"] == ("consistent" if "gamma_nh3" in ident else "inconsistent_at_coverage")
        if "hunter" in ident:
            assert (obs["quantity"], obs["unit"]) == ("lattice_n15_fraction", "1")
        inputs = read(output / "results/inputs" / (ident + ".json"))
        validate_lab_contract(inputs["discrimination_result"])
        refs = {m["mechanism_ref_id"]: m for m in inputs["mechanism_refs"]}
        for comparison in row["comparisons"]:
            rid = comparison["mechanism_ref_id"]
            cid = comparison["cert_id"]
            assert cid not in cert_ids
            cert_ids.add(cid)
            cert = read(output / "results/discrepancy_certs" / (cid + ".json"))
            validate_lab_bundle(refs[rid], inputs["parameter_intervals_by_ref"][rid], [obs], cert)
            assert (cert["checker_backend"], cert["proof_status"]) == ("python_interval", "not_run")
            assert cert["empirical_verdict"] == comparison["verdict"]
            low, high = map(Q, comparison["model_interval"])
            delta = Q(src["model_delta"])
            assert (Q(cert["envelope_L"]), Q(cert["envelope_H"])) == (low-delta, high+delta)
            if comparison["hypothesis"].startswith("matched_"):
                assert cert["empirical_verdict"] == "consistent"
            if comparison["hypothesis"] == "bulk_loss_8_percent":
                assert 0 < low <= high < Q(25, 27) < Q(obs["value_lower"]) == Q(94, 100)
        assert any(m["verdict"] == "consistent" for m in row["comparisons"])
    assert len(groups) == 10 and len(cert_ids) == len(list((output / "results/discrepancy_certs").glob("*.json")))
    assert card["certificates_untouched"]
    assert sum(card["exclusion_scope_counts"].values()) == len(cert_ids)
    assert card["exclusion_scope_counts"]["mechanism_family_unconditional"] == 0
    assert card["counts"] == dict(falsified_hard_bound=2, inconsistent_at_coverage=12,
                                  consistent=2, inconclusive=0)
    print(f"  {len(cert_ids)} bundles, {card['counts']}")


def feedback(output, directory):
    # Replay archived Tier A evidence on the same graphs after Lean certification.
    read = experiment.read
    ident = experiment.DU
    src = read(experiment.HERE / "sources" / (ident + ".excerpt.json"))
    graphs = [g for _, g, _ in experiment.scenarios(ident, src)]
    report = run_discovery(graphs, objectives_fn=nh3_objectives, maximize_keys=("faradaic_efficiency",),
                           cert_dir=directory)
    assert report.cert_verified_count == report.sim_passed_count == len(graphs)
    before = report.to_canonical_json()
    artifacts = {p: p.read_bytes() for p in directory.rglob("*") if p.is_file()}
    inputs = read(output / "results/inputs" / (ident + ".json"))
    certs = [read(path) for path in (output / "results/discrepancy_certs").glob(ident + "__*.json")]
    overlay = apply_falsification_feedback(
        report, discrimination_result=inputs["discrimination_result"], discrepancy_certs=certs,
        mechanism_refs=inputs["mechanism_refs"], parameter_intervals_by_ref=inputs["parameter_intervals_by_ref"],
        observations=[read(output / "observations" / (ident + ".json"))])
    assert len(overlay.inconsistent_at_coverage_ids) == 2 and not overlay.falsified_hard_bound_ids
    assert all(c.cert_status == STATUS_CERT_VERIFIED for c in overlay.candidate_statuses)
    assert artifacts and all(p.read_bytes() == b for p, b in artifacts.items())
    assert before == report.to_canonical_json() and overlay.certificates_untouched


def domain_faults(output):
    graph = th.NH3_PureDissociative(weak_nitrogen=True)
    ref = export_mechanism_ref(graph)
    pred = predict_interval(graph, observable="beta_H2")
    obs = experiment.read(output / "observations/obs_kitano2015_ru_c12a7_beta_h2_assumed.json")
    for bad, domain in ((obs, obs["operating_conditions"]), (obs, {}), (dict(obs, unit="Pa"), {})):
        try:
            export_model_discrepancy_cert(ref, [], [bad], pred, cert_id="wrong_domain", operating_domain=domain)
        except ValueError:
            continue
        raise AssertionError("accepted incompatible conditions or unit")


def tier_b(output):
    record = experiment.read(output / "results/tier_b.json")
    assert record["tier"] == "B_rational_disjointness_witness" and record["status"] == "verified"
    assert record["external_premises"]["checker_backend"] == "python_interval"
    assert set(record["axioms"]) <= {"propext", "Classical.choice", "Quot.sound"}
    imports((output / "results" / record["source"]).read_text())
    try:
        verify_disjointness_lean_witness(RatInterval(0, 1), RatInterval(1, 2))
    except ValueError:
        return
    raise AssertionError("accepted touching intervals")


def oed(output, designs):
    assert {d["path"] for d in designs.values()} == {
        experiment.RU, experiment.MVK, experiment.MVK + "/beta_baseline", experiment.NIER}
    for name, design in designs.items():
        dest = output / "oed" / design["path"]
        task = experiment.read(dest / "discrimination_task.json")
        ensemble = experiment.read(dest / "competing_ensemble.json")
        validate_lab_contract(task)
        assert lab_canonical_sha256(task) == design["task_sha256"]
        assert lab_canonical_sha256(ensemble) == design["ensemble_sha256"]
        ids = task["candidate_ref_ids"]
        assert ids == ensemble["candidate_ref_ids"]
        for rid, member in zip(ids, ensemble["candidates"], strict=True):
            ref = member["mechanism_ref"]
            validate_lab_contract(ref)
            assert ref["mechanism_ref_id"] == rid and ref["sibling_repo_ref"] == "FormalChemGen@0.4.1"
            raw = experiment.read(dest / (ref["graph_sha256"] + ".graph.json"))
            assert lab_canonical_sha256(raw) == ref["graph_sha256"]
            assert lab_canonical_sha256(raw["kinetic_spec"]) == ref["spec_sha256"]
            for p in member["parameter_intervals"]:
                validate_lab_contract(p)
                assert (p["graph_sha256"], p["mechanism_ref_id"]) == (ref["graph_sha256"], rid)
        left, right = (c["predictions"] for c in ensemble["candidates"])
        gaps = []
        for a, b, sep in zip(left, right, ensemble["separations"], strict=True):
            gap = max(Q(0), Q(a["total_lower"])-Q(b["total_upper"]), Q(b["total_lower"])-Q(a["total_upper"]))
            assert sep["pairwise_separation"] == [["0", str(gap)], [str(gap), "0"]]
            gaps.append(gap)
        best = gaps.index(max(gaps))
        assert ensemble["recommended_grid_index"] == best and Q(design["separation"]) == gaps[best]
        assert ensemble["condition_grid"][best] == design["recommendation"]
        assert ensemble["degenerate_separation"] == (max(gaps) == 0) == (name == "beta_baseline")
        p = Q(design["recommendation"]["p_H2"]["lower"])
        if name == "ru":
            assert p == 10000 and design["limiting_candidate"]["p_H2"] == 5000
            assert Q(design["attractive_sensitivity"]["separation"]) < gaps[best]
            low, high = design["full_nitrogen_balance"]["pure_dissociation"]
            assert Q(low["beta_H2"][1]) < 0 < Q(high["beta_H2"][0])
        if name == "gamma_high_precision":
            assert best == design["matched_grid_index"] and design["matched_gamma_gap"] == "1/3"
            assert min(gaps) > 0 and gaps[best] <= Q(7, 30)
            matched = design["grid_orders"][best]
            assert matched["beta_H2"][0] == matched["beta_H2"][1]
            assert 2*Q("1.96")*Q(design["statistical_budget"]["sigma_gamma_strict_upper"]) == gaps[best]
        if name == "transient_nier":
            first, second = design["lattice_n15_fraction"][best]
            assert p == 0 and Q(first[0]) > Q(second[1]) > 0
            assert Q(design["recommendation"]["p_H2"]["upper"]) == design["residual_H2_Pa"][1]


def compare_outputs(output):
    for name in ("observations", "results", "oed"):
        def files(root):
            return {f.relative_to(root): f.read_bytes() for f in (root / name).rglob("*") if f.is_file()}
        expected = files(experiment.HERE)
        if name == "results":
            # Only the import in the archived v0.4 Tier B source follows the installed backend.
            witness = Path(name) / experiment.read(experiment.HERE / name / "tier_b.json")["source"]
            module = "SurfaceAndCatalysis.FowlerGuggenheim"
            backend = detect_lean_library_backend(resolve_formalchem_root())
            old = import_line(module, allowed=NH3_ALLOWED_LOGICAL_MODULES)
            new = import_line(module, backend=backend, allowed=NH3_ALLOWED_LOGICAL_MODULES)
            expected[witness] = expected[witness].replace((old + "\n").encode(), (new + "\n").encode(), 1)
        assert files(output) == expected, f"stale or missing {name} artifacts"


def main():
    if not __debug__:
        raise RuntimeError("benchmark assertions must be enabled")
    count = 0

    def check(name, fn, *args):
        nonlocal count
        fn(*args)
        print(name, "matched", flush=True)
        count += 1

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        output = root / "replay"
        check("legacy_refs_and_input_digests", legacy)
        check("zero_cycle_and_HER_only", cycle_faults)
        check("graph_certificates", certificates, root / "graphs")
        for case in (core.adsorption, core.gas, core.multiphase, core.budgets, core.surfaces):
            check(case.__name__, case)
        card, trend, designs = experiment.run(output)
        check("observations_and_discrepancies", evidence, output, card)
        check("domain_and_unit_rejections", domain_faults, output)
        check("verified_discovery_feedback", feedback, output, root / "feedback")
        check("rational_witness", tier_b, output)
        check("discrimination_tasks", oed, output, designs)
        assert trend["scope"] == "qualitative_only" and trend["rows"][-1]["pressure_atm"] == 300
        assert trend["pressure_reduces_Q"] and trend["product_raises_reverse_driving_term"]
        assert trend["nonideal_at_300atm"]
        print("PR_300atm_trend matched", flush=True)
        count += 1
        check("reproducible_exports", compare_outputs, output)
    print(f"{count}/15 groups matched")
    return int(count != 15)


if __name__ == "__main__":
    sys.exit(main())
