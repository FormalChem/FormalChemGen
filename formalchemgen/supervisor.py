"""Bounded model revision and discovery. Decisions never execute model-supplied actions."""
from __future__ import annotations

import json
import os
from pathlib import Path
import stat
import tempfile
from typing import Any

from . import discover, ir, lean_kernel, literature, registry, simulation


def _read(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, encoding="utf-8") as stream:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError(f"expected a regular file: {path}")
        return simulation._strict_json_loads(stream.read())


def _save(path, data):
    path.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        staged = Path(tmp) / path.name
        staged.write_text(json.dumps(data, indent=2, sort_keys=True, allow_nan=False) + "\n", encoding="utf-8")
        staged.replace(path)


def _subdir(root, name):
    directory = root / name
    if directory.is_symlink():
        raise ValueError(f"unexpected symlink: {directory}")
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def _prototype(system):
    """Illustrative design points for the three built-in solvers, with analytic targets."""
    nodes = {key: m.morphism_id for key, m in system.nodes}
    ids = set(nodes.values())
    if "series_uptake" in ids:
        model = "series_uptake"
        # Normalized conductances. A finite surface resistance adds in series
        # with the diffusion resistance only on the particle branch.
        finite = any(w.target_port == "particle" and nodes[w.target_node] == model
                     and nodes[w.source_node] == "collins_kimball" for w in system.wires)
        diffusion, surface = 4, 4
        particle = 1 / (1 / diffusion + 1 / surface) if finite else diffusion
        point = dict(feed=6, film=2, particle=particle)
        formulas = dict(interface="feed*film/(film+particle)", uptake="feed*film*particle/(film+particle)")
    elif "first_order_decay" in ids:
        model = "first_order_decay"
        point = dict(initial_activity=1, rate=0.5, time=2)
        formulas = dict(activity="initial_activity*exp(-rate*time)")
    elif {"nernst", "tafel_slope", "tafel_activation_barrier", "eyring"} <= ids:
        model = "nernst_tafel_eyring"
        point = dict(R=8.314, T=300, Q=2, n=1, F=96485, alpha=0.5, intrinsic=42000,
                     kB=1.380649e-23, planck=6.62607015e-34, trans=1, E0=0.1, applied=0.12)
        potential = "E0-R*T*log(Q)/(n*F)"
        barrier = f"intrinsic-alpha*F*(applied-({potential}))"
        formulas = dict(potential=potential, slope="log(10)*R*T/(alpha*F)", barrier=barrier,
                        rate=f"trans*kB*T/planck*exp(-({barrier})/(R*T))")
    else:
        raise ValueError("No built-in prototype for this system. Supply --plan and --expected "
                         "or use first_order_decay, series_uptake or the Nernst/Tafel/Eyring chain.")
    point.update({key: float(value) for key, value in system.parameter_values if key in point})
    sizes = (256, 512) if model == "nernst_tafel_eyring" else (24, 48)
    return dict(model=model, design_point=point, meshes=[dict(resolution=n) for n in sizes],
                readouts=[dict(name=name) for name in formulas]), formulas


def _simulate(system, plan, expected, output, *, expected_source="user_supplied", formulas=None,
              evidence_dir=None, **options):
    automatic = plan is None or callable(plan)
    if automatic:
        default, analytic = _prototype(system)
        plan = default if plan is None else plan(default)
        if expected is None and expected_source in ("user_supplied", "model_formula"):
            expected_source = "model_formula"
            if formulas is None:
                formulas = analytic
    if expected is None and expected_source != "model_formula":
        raise ValueError("provide --expected for this simulation plan")
    if expected_source == "reference_quote":
        if evidence_dir is None:
            raise ValueError("reference_quote requires reference.json and sources.json beside the system")
        options.update(quote_verifier=literature.LiteratureQuoteVerifier(),
                       reference=_read(evidence_dir / "reference.json"), sources=_read(evidence_dir / "sources.json"))
    report = simulation.run_simulation_test(system, plan, expected, output_dir=output,
                                            expected_source=expected_source, formulas=formulas, **options)
    if automatic:
        report["note"] = (f"Built-in {plan['model']} prototype at illustrative inputs. "
                          "See judge/plan.json for the design point and resolutions. "
                          "Supply --plan and --expected for your own conditions.")
    return report


def _route(client, summary):
    if client is not None:
        prompt = 'Choose one stage for numerical mismatch. Return JSON {"target_stage":"reference|composition|stop"}.'
        try:
            raw = client.complete(prompt, summary).strip()
            stage = raw if raw in ("reference", "composition", "stop") else json.loads(raw)
            if isinstance(stage, dict):
                stage = stage.get("target_stage")
            if stage in ("reference", "composition", "stop"):
                return stage
        except (ValueError, TypeError, AttributeError, KeyError, OSError, RuntimeError):
            pass
    return "composition"


def simulation_loop(papers, goal, study_dir, *, client, catalog=None, formalchem_root=None,
                    registry_root=None, registry_name=None, rounds=3, verify_certificates=True,
                    proof_strategy=None, simulation_plan=None, simulation_expected=None,
                    simulation_design_point=None, simulation_expected_source="user_supplied",
                    simulation_formulas=None, simulation_extra_points=(), simulation_runner=None,
                    simulation_client=None, allow_untrusted_code=False, allow_process_only=False, max_rtol=0.05,
                    max_mesh_rtol=0.05, timeout_s=120, supervised=True, supervisor_client=None,
                    parent_systems=(), resume=True, overwrite_registry=False) -> dict[str, Any]:
    """Recompose on mismatch, stopping on repeated semantic feedback or an untrusted pass."""
    if type(rounds) is not int or not 1 <= rounds <= 10:
        raise ValueError("rounds must be an integer from 1 to 10")
    if registry_root is not None and not verify_certificates:
        raise ValueError("registry publication requires certificate verification")
    if registry_name is not None:
        registry.validate_registry_name(registry_name)
    root = Path(study_dir).expanduser().resolve()
    log = _subdir(root, "supervisor") / "actions.json"
    work = _subdir(root, "rounds")
    seen_states: set[tuple[str, str]] = set()
    actions = []
    current_feedback = None
    published = None

    def record(action, outcome, stage=None, reason=None):
        actions.append(dict(round_index=index, action=action, target_stage=stage,
                            prompt_sha256=comp["prompt_sha256"], reason=reason or outcome, outcome=outcome))
        _save(log, actions)

    def stop(reason):
        ok = reason in ("passed", "passed_and_published")
        record("publish" if published else "stop", reason)
        return dict(ok=ok, accepted=ok, stop_reason=reason, rounds_used=index, actions=actions,
                    composition=comp, simulation=sim, registry_path=published,
                    system_sha256=comp["system_sha256"], system_path=comp["system_path"])

    for index in range(1, rounds + 1):
        directory = _subdir(work, f"round_{index:02d}")
        sim = None
        comp = literature.compose_from_papers(
            client, papers, goal, directory, catalog=catalog, formalchem_root=formalchem_root,
            verify_certificates=verify_certificates, proof_strategy=proof_strategy,
            parent_systems=parent_systems, feedback=current_feedback, round_index=index, resume=resume)
        if not comp["accepted"]:
            return stop("composition_rejected")
        system = ir.system_from_dict(_read(comp["system_path"]))
        bundle = ir.bundle_from_dict(_read(comp["bundle_path"])) if comp["bundle_path"] else None
        out = _subdir(directory, "simulation")
        sim = _simulate(system, simulation_plan, simulation_expected, out,
                        design_point=simulation_design_point, expected_source=simulation_expected_source,
                        formulas=simulation_formulas, extra_points=simulation_extra_points,
                        evidence_dir=directory, built_in_runner=simulation_runner, client=simulation_client,
                        allow_untrusted_code=allow_untrusted_code, allow_process_only=allow_process_only,
                        max_rtol=max_rtol, max_mesh_rtol=max_mesh_rtol, timeout_s=timeout_s,
                        resume=resume if registry_root is None else False)
        status = sim["status"]
        if status == "verifier_tamper":
            return stop(status)
        if status == "passed":
            if sim.get("trust_level") != "verified":
                return stop("untrusted_simulation")
            if registry_root is None:
                return stop("passed")
            if comp["cert_status"] != ir.STATUS_CERT_VERIFIED or bundle is None:
                return stop("certificate_required")
            name = registry_name if registry_name is not None else "model-" + comp["system_sha256"][:12]
            published = str(registry.publish_system(
                registry_root, name, system, cert_dir=comp["cert_dir"], bundle=bundle,
                simulation_report=sim, expected_provenance=_read(out / "judge/expected_provenance.json"),
                formalchem_root=formalchem_root, overwrite=overwrite_registry))
            return stop("passed_and_published")
        if status != "numerical_mismatch" or not supervised:
            return stop(status)
        # Exclude counters, attempt metadata, paths and resume flags from progress.
        summary = json.dumps({k: sim[k] for k in ("status", "point_results", "max_relative_error",
                                                  "max_mesh_change") if k in sim}, sort_keys=True, allow_nan=False)
        stage = _route(supervisor_client, summary)
        if stage == "stop":
            return stop("supervisor_stop")
        current_feedback = ir.WorkflowFeedback(index, stage, status, summary, comp["system_sha256"])
        state = (comp["system_sha256"], current_feedback.progress_sha256())
        if state in seen_states:
            return stop("no_progress")
        seen_states.add(state)
        if index == rounds:
            return stop("max_rounds")
        record("retry", status, stage, current_feedback.reason)


def supervise_discovery(seeds, catalog, output_dir, *, proposer=None, evaluator=None,
                        objective_directions=(), budget=ir.DiscoveryBudget(), formalchem_root=None,
                        verify_certificates=True, proof_strategy=None, registry_root=None,
                        publish_prefix="discovered", overwrite_registry=False) -> dict[str, Any]:
    """Keep every candidate and export per-system diagrams for the Pareto front."""
    if registry_root is not None and not verify_certificates:
        raise ValueError("registry publication requires certificate verification")
    if not objective_directions and callable(directions := getattr(evaluator, "objective_directions", None)):
        objective_directions = directions()
    root = Path(output_dir)
    certs = root / "certificates"
    run, systems = discover.run_discovery_with_systems(
        seeds, catalog, proposer=proposer, evaluator=evaluator, objective_directions=objective_directions,
        budget=budget, formalchem_root=formalchem_root, verify_certificates=verify_certificates,
        proof_strategy=proof_strategy, cert_dir=certs)
    summary = discover.export_discovery_artifacts(run, systems, root)
    for key, system in systems.items():
        _save(root / "systems" / f"{key}.json", ir.system_to_dict(system))
    published = []
    fallbacks = {r.system_sha256: r.default_fallbacks_used for r in run.candidates}
    for key in run.pareto_front:
        if not verify_certificates:
            continue
        # Discovery has already certified this exact bundle under the compile budget.
        bundle = lean_kernel.build_proof_bundle(systems[key], "M" + key[:12])
        _save(certs / key / "proof_bundle.json", ir.bundle_to_dict(bundle))
        if registry_root is not None:
            published.append(str(registry.publish_system(
                registry_root, f"{publish_prefix}-{key[:12]}", systems[key], cert_dir=certs / key,
                bundle=bundle, formalchem_root=formalchem_root, overwrite=overwrite_registry,
                default_fallbacks=fallbacks[key])))
    return dict(run.to_canonical_dict(), ok=bool(run.pareto_front), summary_path=str(summary), published=published)
