"""Exact interval roots, legacy sidecars, discrimination and empirical overlays."""
from fractions import Fraction as F
from dataclasses import replace
from decimal import Decimal, localcontext

import formalchemgen as f
from benchmarks.v1_kernel_security_benchmark import benchmark_cli, check
from benchmarks.v1_catalog_compose_screen_benchmark import rejects

I = f.RatInterval


def lab_suite(root):
    with localcontext() as ctx:
        ctx.prec = 120
        for name, result, oracle in (
                ("sqrt", f.sqrt_interval(I(2, 2)), Decimal(2).sqrt()),
                ("exp", f.exp_interval(I(-100, -100)), Decimal(-100).exp()),
                ("log", f.log_interval(I(2, 2)), Decimal(2).ln())):
            check(result.contains(F(oracle)) and result.width < F(1, 10**8), (name, result))
            yield name + " rational enclosure"
    try:
        f.bounded(lambda: f.exp_interval(I(-100, -100)), f.Budget(max_bits=4))
    except f.BudgetExceeded:
        yield "interval work budget"
    else:
        raise AssertionError("budget exceeded silently")

    catalog = f.load_default_catalog()
    for n in (1, 2, 3):
        # Coupled nonsingular system; exact solution has every coordinate equal to p.
        matrix = tuple(tuple(2 if i == j else 1 for j in range(n)) for i in range(n))
        class Linear:
            def residual_and_jacobian(self, box, params):
                return tuple(sum(a * x for a, x in zip(row, box)) - sum(row) * params["p"]
                             for row in matrix), matrix
        registry = f.RegistryEvaluatorBackend()
        registry.register_interval("linear", Linear())
        spec = f.IntervalResidualSpec(tuple("xyz"[:n]), ("p",), (), "linear")
        system = f.seed_system("linear", "open", {}, interval_spec=spec)
        solution = registry.solve(system, (I(0, 2),) * n, {"p": I(1, 1)},
                                  param_jacobian=lambda box: tuple((-sum(row),) for row in matrix))
        check(solution.status == "certified_unique" and all(x.contains(1) for x in solution.leaves[0].enclosure)
              and all(row[0].contains(1) for row in solution.sensitivities), solution)
        yield f"{n}D Krawczyk and Neumann sensitivities"

    nonlinear = f.solve_krawczyk(lambda x: ((x[0]**2-4,), ((2*x[0],),)),
                                 (I(F(3, 2), F(5, 2)),), param_jacobian=lambda box: ((-1,),))
    sensitivity = nonlinear.sensitivities[0][0]
    check(nonlinear.status == "certified_unique" and nonlinear.leaves[0].rho > 0
          and sensitivity.width > 0 and sensitivity.contains(F(1, 4)), nonlinear)
    yield "nonzero Neumann remainder encloses the implicit derivative"

    seeds = [f.seed_system(mid, "open.laboratory", {"law": catalog.get(mid)})
             for mid in ("stokes_einstein", "first_order_decay", "nernst")]
    run = f.run_discovery(seeds, catalog, verify_certificates=False, budget=f.DiscoveryBudget(max_rounds=0))
    refs = [f.SystemRef(s.canonical_sha256(), s.structural_sha256(), s.domain_tag, s.name,
                        "M" + s.canonical_sha256()[:12], (), f.STATUS_SCREEN_FEASIBLE, "not_run", "") for s in seeds]
    sidecars = [f.export_system_ref(r) for r in refs]
    ids = [r["system_ref_id"] for r in sidecars]
    historical = dict(schema="mechanism_ref@1", source_type="formalchemgen", mechanism_ref_id=ids[0],
                      graph_sha256=refs[0].system_sha256, spec_sha256=refs[0].spec_sha256, equation_sha256=None,
                      family="her", name="archived", module_prefix=refs[0].module_prefix, required_theorems=[],
                      sibling_repo_ref="archived", screen_status="pass", cert_status="not_run")
    f.validate_lab_contract(historical)
    parameter = dict(schema="parameter_interval@1", mechanism_ref_id=ids[0], graph_sha256=refs[0].system_sha256,
                     parameter="scale", lower="2/4", upper="1", unit="1", basis="assumed", provenance="fixture")
    digest = f.lab_canonical_sha256([parameter])
    f.validate_lab_contract(parameter)
    check(parameter["lower"] == "2/4" and digest != f.lab_canonical_sha256([dict(parameter, lower="1/2")]), digest)
    yield "open system_ref@2 and historical @1 references, original rational bytes"

    def prediction(x, y):
        return f.IntervalPrediction("signal", "1", {"x": I(x, x)}, y, y+1, y, y+1, 0, "observable_residual",
                                    "linear", 0, 0)
    class Signal:
        def evaluate(self, system):
            return f.EvaluationResult(f.STATUS_EVAL_PASSED, objectives={"response": F(2, 3)})

        def predict_observables(self, system, param_box, conditions):
            return (prediction(conditions["x"].lower, param_box["scale"].lower),)

    registered = f.RegistryEvaluatorBackend()
    signal = Signal()
    registered.register_simulation("signal", signal)
    registered.register_interval("range", signal)
    model = f.seed_system("signal", "open", {"m": replace(catalog.get("nernst"), semantics_ref="signal")},
                          interval_spec=f.IntervalResidualSpec(("signal",), ("scale",), ("signal",), "range"))
    scored = f.run_discovery((model,), catalog, verify_certificates=False, evaluator=registered,
                             budget=f.DiscoveryBudget(max_rounds=0))
    pred, = registered.predict_observables(model, {"scale": I(2, 2)}, {"x": I(1, 1)})
    check(scored.candidates[0].objectives == (("response", F(2, 3)),) and pred == prediction(1, 2), "registry")
    yield "registered simulation and named interval observable"
    grid = [{"x": 0}, {"x": 1}]
    domain = {"x": (0, 1, "1")}
    ensemble = f.export_competing_ensemble(refs, condition_domain=domain, condition_grid=grid,
                predictions_by_system={r.system_sha256: [prediction(0, 0), prediction(1, i*3)]
                                       for i, r in enumerate(refs)})
    oed = ensemble["ensemble"]
    check(oed["recommended_grid_index"] == 1 and oed["separations"][1]["pairwise_separation"] ==
          [["0", "2", "5"], ["2", "0", "2"], ["5", "2", "0"]], oed["separations"])
    yield "OED separation matrix and recommended witness"
    witness = oed["recommended_witness_condition"]
    obs, certs = [], []
    for i, kind in enumerate(("hard_bound", "expanded_uncertainty")):
        o = dict(schema="observable_observation@1", observation_id=f"obs{i}", operating_conditions=witness,
                 quantity="signal", value_lower="9", value_upper="10", unit="1", uncertainty_type="simulated_benchmark",
                 bound_interpretation=kind, coverage_factor=None if i == 0 else "2", dataset_doi="fixture",
                 dataset_license="CC0", data_sha256="1"*64, source="synthetic")
        obs.append(o)
        certs.append(f.export_model_discrepancy_cert(sidecars[i], [parameter] if not i else [], [o],
                    prediction(1, i*3), cert_id=f"cert{i}", operating_domain=witness))
    check(certs[0]["input_digests"]["parameter_intervals_sha256"] == digest, "original rational digest")
    rejects(f.validate_lab_contract, dict(certs[0], proof_status="verified", lean_certificate_path="Example.lean"))
    yield "Python interval evidence cannot claim verified Lean proof"
    result = dict(ensemble["discrimination_task"], schema="discrimination_result@1", witness_conditions=witness,
                  falsified_ref_ids=ids)
    raw = run.canonical_json()
    overlay = f.apply_falsification_feedback(run, discrimination_result=result, discrepancy_certs=certs,
              observations=obs, system_refs=refs, parameter_intervals_by_ref={ids[0]: [parameter]})
    check(overlay.certificates_untouched and raw == run.canonical_json() and
          {s.system_ref_id: s.status for s in overlay.candidate_statuses} == dict(zip(ids, (
              "falsified_hard_bound", "inconsistent_at_coverage", "claimed_falsified_unverified"))), overlay)
    yield "three empirical verdicts preserve certificates"


if __name__ == "__main__":
    benchmark_cli(lab_suite)
