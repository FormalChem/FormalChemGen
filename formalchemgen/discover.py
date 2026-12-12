"""Screen, certify, simulate and rank a family of mechanism graphs."""

import math
import tempfile
from collections.abc import Callable, Mapping, Sequence
from contextlib import nullcontext
from dataclasses import replace
from fractions import Fraction
from numbers import Real
from pathlib import Path

from .certificate import certificate_modules, generate_certificate, verify_certificate
from .diagram import render_diagram
from .her_models import build_langmuir_tafel_parent, build_volmer_heyrovsky_parent
from .mutate import (
    compose_vht_by_addition, compose_vt_by_crossover, mutate_vh_asymmetric_by_substitution,
    substitution,
)
from .oer_models import build_oer_catalyst_variant, build_oer_parent
from .nh3_electro_models import generate_nh3_electro_candidates
from .nh3_thermal_models import generate_nh3_thermal_candidates
from .reactor_models import build_catalytic_reactor_parent, build_reactor_variant
from .schema import (
    STATUS_CERT_VERIFIED, STATUS_SCREEN_FEASIBLE, STATUS_SIM_PASSED,
    DiscoveryCandidate, DiscoveryReport, MechanismGraph, SimulationResult,
    candidate_artifact_dirname, certificate_module_prefix, spec_parameters,
)
from .screen import screen_mechanism
from .simulate import simulate_mechanism

__all__ = [
    "ObjectivesFn", "run_discovery", "her_objectives", "oer_objectives", "reactor_objectives",
    "generate_her_candidates", "generate_oer_candidates", "generate_reactor_candidates",
    "generate_nh3_thermal_candidates", "generate_nh3_electro_candidates", "nh3_objectives", "run_nh3_discovery",
]

ObjectivesFn = Callable[[MechanismGraph, SimulationResult], Mapping[str, float]]


def generate_her_candidates() -> tuple[MechanismGraph, ...]:
    vh = build_volmer_heyrovsky_parent()
    low_drive = substitution(vh, "bv_drive", vh.node_map()["bv_drive"],
                             param_updates={"eta": Fraction(-1, 20)}, name="VH_LowDrive")
    # A single H in the gas molecule breaks the Heyrovsky atom balance.
    invalid = replace(vh, name="VH_Unbalanced", species=tuple(
        replace(s, composition=(("H", 1),)) if s.name == "H2" else s for s in vh.species
    ))
    return (vh, compose_vht_by_addition(vh), mutate_vh_asymmetric_by_substitution(vh),
            compose_vt_by_crossover(vh, build_langmuir_tafel_parent()), low_drive, vh, invalid)


def generate_oer_candidates() -> tuple[MechanismGraph, ...]:
    parent = build_oer_parent()
    low = build_oer_catalyst_variant(parent, 2, delta_ea=Fraction(-1000),
                                     e_app=Fraction(5, 4), name="OER_LowDrive")
    high = build_oer_catalyst_variant(parent, 2, delta_ea=Fraction(-2000),
                                      alpha_i=Fraction(3, 5), e_app=Fraction(13, 10),
                                      name="OER_LowBarrier")
    invalid_spec = replace(parent.kinetic_spec, n_electrons=3)
    invalid = replace(parent, name="OER_ThreeElectrons", kinetic_spec=invalid_spec,
                      parameters=spec_parameters(invalid_spec))
    return parent, low, high, invalid


def generate_reactor_candidates() -> tuple[MechanismGraph, ...]:
    parent = build_catalytic_reactor_parent()
    cool = build_reactor_variant(parent, name="Reactor_Cool", param_updates={
        "T_temp": 430, "n_cstr_stages": 2, "semenov_psi": Fraction(1, 5),
    })
    hot = build_reactor_variant(parent, name="Reactor_Hot", param_updates={
        "T_temp": 470, "n_cstr_stages": 4, "semenov_psi": Fraction(7, 20),
    })
    invalid = replace(build_catalytic_reactor_parent(k_a=-1), name="Reactor_NegativeAdsorption")
    return parent, cool, hot, invalid


def her_objectives(graph: MechanismGraph, sim: SimulationResult) -> Mapping[str, float]:
    return {"abs_current": abs(sim.predicted_current), "abs_eta": abs(float(graph.kinetic_spec.eta))}


def oer_objectives(graph: MechanismGraph, sim: SimulationResult) -> Mapping[str, float]:
    metrics = dict(sim.extra_metrics)
    return {"oer_current": metrics["current_num"], "overpotential": metrics["overpotential_V"]}


def reactor_objectives(graph: MechanismGraph, sim: SimulationResult) -> Mapping[str, float]:
    metrics = dict(sim.extra_metrics)
    return {"effective_rate": metrics["k_eff"], "thermal_safety_margin": metrics["thermal_margin"]}


def _nh3_metrics(graph):
    spec = graph.kinetic_spec
    if spec.family == "nh3_electro":
        return ("faradaic_efficiency", "nh3_yield_rate")
    if spec.family != "nh3_thermal":
        raise ValueError("expected an NH3 graph")
    if spec.vacancy_pinned or (spec.weak_nitrogen and spec.p_H2 == 0):
        return ("nier_zero_h2_rate",)
    return ("tof_nh3",)


def nh3_objectives(graph: MechanismGraph, sim: SimulationResult) -> Mapping[str, float]:
    metrics = dict(sim.extra_metrics)
    return {k: metrics[k] for k in _nh3_metrics(graph)}


def run_nh3_discovery(candidates: Sequence[MechanismGraph], **options) -> dict[str, DiscoveryReport]:
    """Keep steady synthesis, transient exchange and electrolysis rankings separate."""
    if not candidates:
        raise ValueError("Expected at least one candidate")
    groups = {}
    for graph in candidates:
        groups.setdefault(_nh3_metrics(graph), []).append(graph)
    return {keys[0]: run_discovery(group, objectives_fn=nh3_objectives, maximize_keys=keys, **options)
            for keys, group in groups.items()}


def _objective_items(values):
    if not isinstance(values, Mapping) or not values:
        raise ValueError("Expected a nonempty objective mapping")
    items = []
    for key, value in values.items():
        if not isinstance(key, str) or isinstance(value, bool) or not isinstance(value, Real):
            raise ValueError("Expected objective names and finite real values")
        try:
            number = float(value)
        except OverflowError as exc:
            raise ValueError(f"Objective {key!r} exceeds the finite float range") from exc
        if not math.isfinite(number):
            raise ValueError(f"Objective {key!r} must be finite")
        items.append((key, number))
    return tuple(sorted(items))


def _failed_stage(candidate):
    if candidate.screen_status != STATUS_SCREEN_FEASIBLE:
        return 0
    return 1 if candidate.sim_status is None else 2


def run_discovery(
    candidates: Sequence[MechanismGraph],
    *,
    objectives_fn: ObjectivesFn,
    maximize_keys: Sequence[str],
    primary_key: str | None = None,
    verify_certificates: bool = True,
    formalchem_root: Path | str | None = None,
    diagram_dir: Path | str | None = None,
    cert_dir: Path | str | None = None,
) -> DiscoveryReport:
    """Rank passing graphs lexicographically and mark all nondominated objective vectors."""
    if not candidates:
        raise ValueError("Expected at least one candidate")
    family = candidates[0].kinetic_spec.family
    unique = {}
    for graph in candidates:
        if graph.kinetic_spec.family != family:
            raise ValueError("Discovery candidates must share one kinetic family")
        unique.setdefault(graph.canonical_sha256(), graph)

    pruned = verified = 0
    eligible, rejected = [], []
    diagram_evidence = {}
    all_keys = None
    with (tempfile.TemporaryDirectory() if cert_dir is None else nullcontext(cert_dir)) as tmp:
        for digest, graph in unique.items():
            screen = screen_mechanism(graph)
            verification = simulation = None
            objectives = ()
            if screen.status != STATUS_SCREEN_FEASIBLE:
                pruned += 1
            else:
                if verify_certificates:
                    directory = Path(tmp) / candidate_artifact_dirname(graph)
                    prefix = certificate_module_prefix(graph)
                    manifest = generate_certificate(graph, directory, prefix,
                                                    formalchem_root=formalchem_root)
                    verification = verify_certificate(directory, manifest, graph, formalchem_root=formalchem_root,
                                                      verify_canonical_regeneration=True)
                    verified += verification.status == STATUS_CERT_VERIFIED
                    if cert_dir is not None and verification.status == STATUS_CERT_VERIFIED:
                        # Lean imports require the prefixed filenames. Publish portable
                        # relative aliases only after kernel verification succeeds.
                        with tempfile.TemporaryDirectory(dir=directory) as staging:
                            statement, proof = certificate_modules(graph, prefix)
                            for alias, target in (("Statement.lean", statement + ".lean"),
                                                  ("Proof.lean", proof + ".lean"),
                                                  ("manifest.json", manifest.name)):
                                link = Path(staging) / alias
                                link.symlink_to(target)
                                link.replace(directory / alias)
                if verification is None or verification.status == STATUS_CERT_VERIFIED:
                    simulation = simulate_mechanism(graph)
                    if simulation.status == STATUS_SIM_PASSED:
                        objectives = _objective_items(objectives_fn(graph, simulation))
                        keys = tuple(k for k, _ in objectives)
                        if all_keys is not None and keys != all_keys:
                            raise ValueError("Passing candidates must share the same objective keys")
                        all_keys = keys
                        if diagram_dir is not None:
                            diagram_evidence[digest] = (screen, verification)

            candidate = DiscoveryCandidate(
                graph.name, family, graph.lineage.operator, graph.lineage.parents, digest, screen.status,
                verification.status if verification else None, simulation.status if simulation else None,
                objectives, False,
            )
            (eligible if objectives else rejected).append(candidate)

    maximize = set(maximize_keys)
    if all_keys is None:
        all_keys = tuple(sorted(maximize))
        primary_key = primary_key or (maximize_keys[0] if maximize_keys else "")
    else:
        if not maximize.issubset(all_keys):
            raise ValueError("Unknown objective in maximize_keys")
        if primary_key is None:
            primary_key = maximize_keys[0] if maximize_keys else all_keys[0]
        if primary_key not in all_keys:
            raise ValueError("Unknown primary objective")

    # Orient every coordinate toward minimization. The same vectors serve both
    # lexicographic ordering and exact componentwise dominance comparisons.
    order = (primary_key, *(k for k in all_keys if k != primary_key))
    scores = {}
    for candidate in eligible:
        values = dict(candidate.objectives)
        scores[candidate.graph_sha256] = tuple(-values[k] if k in maximize else values[k] for k in order)
    eligible.sort(key=lambda c: (scores[c.graph_sha256], c.graph_sha256))
    frontier = []
    front_names = []
    for index, candidate in enumerate(eligible):
        vector = scores[candidate.graph_sha256]
        # Any strict dominator sorts earlier and is itself dominated by or on the frontier.
        if any(p != vector and all(a <= b for a, b in zip(p, vector)) for p in frontier):
            continue
        frontier.append(vector)
        front_names.append(candidate.name)
        eligible[index] = replace(candidate, pareto_optimal=True)
        if diagram_dir is not None:
            graph = unique[candidate.graph_sha256]
            screen, verification = diagram_evidence[candidate.graph_sha256]
            render_diagram(graph, screen_report=screen, verification_result=verification,
                           output_dir=Path(diagram_dir) / candidate_artifact_dirname(graph), stem="diagram")

    rejected.sort(key=lambda c: (_failed_stage(c), c.name, c.graph_sha256))
    directions = tuple((k, "maximize" if k in maximize else "minimize") for k in all_keys)
    return DiscoveryReport(family, len(unique), pruned, verified, len(eligible), primary_key,
                           directions, tuple(eligible + rejected), tuple(front_names))
