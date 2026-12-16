"""Budgeted multi-generation exploration of typed chemical systems."""
from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from contextlib import contextmanager, nullcontext
from dataclasses import replace
from fractions import Fraction
import json
from pathlib import Path
import signal
import subprocess
import threading
import tempfile
from time import monotonic
from typing import Literal

from .backends import ProposerBackend, RuleBasedProposer, SimulationBackend
from .canonical import frozen_items
from .catalog import MorphismCatalog
from .diagram import render_diagram
from . import ir
from .ir import ComposedSystem, DiscoveryBudget, DiscoveryRun, ProofObligation
from .lean_kernel import _compile_admission, build_proof_bundle, generate_certificate, verify_certificate
from .repair import ProofStrategy, run_proof_repair_loop
from .screen import screen_system


class _Stop(Exception):
    pass


class _Limits:
    def __init__(self, budget):
        self.deadline = monotonic() + float(budget.max_wall_sec)
        self.remaining_compiles = budget.max_lean_compiles

    def time_left(self):
        remaining = self.deadline - monotonic()
        if remaining <= 0:
            raise _Stop("wall_clock")
        return remaining

    @contextmanager
    def deadline_timer(self):
        # Never take over a timer owned by the host application. Lean subprocesses
        # also receive the remaining time directly, including on worker threads.
        if (not hasattr(signal, "setitimer") or threading.current_thread() is not threading.main_thread()
                or signal.getitimer(signal.ITIMER_REAL)[0]):
            yield
            return
        def expired(signum, frame):
            raise _Stop("wall_clock")
        remaining = self.time_left()
        previous = signal.signal(signal.SIGALRM, expired)
        try:
            signal.setitimer(signal.ITIMER_REAL, remaining)
            yield
        finally:
            signal.setitimer(signal.ITIMER_REAL, 0)
            signal.signal(signal.SIGALRM, previous)

    def admit_compile(self):
        remaining = self.time_left()
        if not self.remaining_compiles:
            raise _Stop("max_lean_compiles")
        self.remaining_compiles -= 1
        return remaining


class StructuralEvaluator:
    def evaluate(self, system: ComposedSystem) -> ir.EvaluationResult:
        return ir.EvaluationResult(ir.STATUS_EVAL_PASSED, objectives={
            "complexity": len(system.nodes) + len(system.wires),
            "coverage": len({m.domain_tag for _, m in system.nodes})})


def _certify(system, digest, options, root, strategy, max_attempts, extra_obligations):
    try:
        bundle = build_proof_bundle(system, "M" + digest[:12], extra_obligations=extra_obligations)
        directory = root / digest
        manifest = generate_certificate(bundle, directory, system_sha256=digest, **options)
        result = verify_certificate(directory, manifest, bundle, **options)
        if result.status != ir.STATUS_CERT_VERIFIED and strategy is not None and max_attempts:
            source = (directory / (bundle.module_prefix + "Proof.lean")).read_text()
            result = run_proof_repair_loop(bundle, source, strategy, work_dir=directory,
                                           max_attempts=max_attempts, system_sha256=digest,
                                           **options).final_verification
        if result.status == ir.STATUS_CERT_VERIFIED and result.system_sha256 != digest:
            return ir.STATUS_CERT_HASH_LOCK
        if result.status == ir.STATUS_CERT_AXIOM_AUDIT and any("sorryAx" in c.message for c in result.checks):
            return ir.STATUS_CERT_NOT_PROVED
        return result.status
    except subprocess.TimeoutExpired:
        return ir.STATUS_CERT_NOT_RUN
    except (OSError, ValueError, subprocess.SubprocessError):
        return ir.STATUS_CERT_PREFLIGHT_FAILED


def _rank(records, directions):
    vectors = {}
    for record in records:
        if record.eval_status == ir.STATUS_EVAL_PASSED:
            values = dict(record.objectives)
            vectors[record.system_sha256] = tuple(-values[key] if direction == "maximize" else values[key]
                                                  for key, direction in directions)
    ordered = sorted(vectors, key=lambda key: (vectors[key], key))
    front = []
    for key in ordered:
        score = vectors[key]
        if not any(vectors[p] != score and all(a <= b for a, b in zip(vectors[p], score))
                   for p in front):
            front.append(key)
    return ordered, tuple(front)


def run_discovery(seeds: Sequence[ComposedSystem], catalog: MorphismCatalog, *,
                  proposer: ProposerBackend | None = None, evaluator: SimulationBackend | None = None,
                  objective_directions: Mapping[str, Literal["maximize", "minimize"]] |
                  Sequence[tuple[str, Literal["maximize", "minimize"]]] = (),
                  budget: DiscoveryBudget = DiscoveryBudget(), formalchem_root: Path | str | None = None,
                  verify_certificates: bool = True, proof_strategy: ProofStrategy | None = None,
                  extra_obligations_fn: Callable[[ComposedSystem], Sequence[ProofObligation]] | None = None,
                  cert_dir: Path | str | None = None, run_id: str = "discovery") -> DiscoveryRun:
    """Count seed and proposal slots before deduplication, including round zero."""
    run, _ = run_discovery_with_systems(
        seeds, catalog, proposer=proposer, evaluator=evaluator, objective_directions=objective_directions,
        budget=budget, formalchem_root=formalchem_root, verify_certificates=verify_certificates,
        proof_strategy=proof_strategy, extra_obligations_fn=extra_obligations_fn, cert_dir=cert_dir, run_id=run_id)
    return run


def run_discovery_with_systems(
    seeds: Sequence[ComposedSystem], catalog: MorphismCatalog, *,
    proposer: ProposerBackend | None = None, evaluator: SimulationBackend | None = None,
    objective_directions: Mapping[str, Literal["maximize", "minimize"]] |
    Sequence[tuple[str, Literal["maximize", "minimize"]]] = (),
    budget: DiscoveryBudget = DiscoveryBudget(), formalchem_root: Path | str | None = None,
    verify_certificates: bool = True, proof_strategy: ProofStrategy | None = None,
    extra_obligations_fn: Callable[[ComposedSystem], Sequence[ProofObligation]] | None = None,
    cert_dir: Path | str | None = None, run_id: str = "discovery",
) -> tuple[DiscoveryRun, dict[str, ComposedSystem]]:
    """Also return all unique proposed systems, including screened-out candidates."""
    limits = _Limits(budget)
    proposer = RuleBasedProposer() if proposer is None else proposer
    set_context = getattr(proposer, "set_context", None)
    items = tuple(objective_directions.items() if isinstance(objective_directions, Mapping) else objective_directions)
    if evaluator is None:
        evaluator = StructuralEvaluator()
        items = items or (("coverage", "maximize"), ("complexity", "minimize"))
    frozen_items(items)
    if any(d not in ("maximize", "minimize") for _, d in items):
        raise ValueError("invalid objective direction")
    systems, records, topologies = {}, {}, set()
    eligible_topologies, frontier = set(), ()
    total = 0
    reason = "completed"
    token = _compile_admission.set(limits.admit_compile)
    try:
        workspace = tempfile.TemporaryDirectory() if cert_dir is None else nullcontext(cert_dir)
        with workspace as directory, limits.deadline_timer():
            for generation in range(budget.max_rounds + 1):
                limits.time_left()
                remaining = budget.max_candidates - total
                if not remaining:
                    raise _Stop("max_candidates")
                if verify_certificates and not limits.remaining_compiles:
                    raise _Stop("max_lean_compiles")
                batch = seeds if generation == 0 else proposer.propose(
                    frontier, catalog, frozenset(systems), replace(budget, max_candidates=remaining))
                fresh = []
                new_passed = set()
                feedback = []
                for system in batch:
                    limits.time_left()
                    if total >= budget.max_candidates:
                        raise _Stop("max_candidates")
                    if verify_certificates and not limits.remaining_compiles:
                        raise _Stop("max_lean_compiles")
                    total += 1
                    key = system.canonical_sha256()
                    if key in systems:
                        continue
                    systems[key] = system
                    topology = system.structural_sha256()
                    topologies.add(topology)
                    screen = screen_system(system)
                    record = ir.DiscoveryCandidateRecord(key, topology, system.lineage, screen.status)
                    records[key] = record
                    if screen.status != ir.STATUS_SCREEN_FEASIBLE:
                        if len(feedback) < 8:
                            feedback.append(dict(system_sha256=key, screen_status=screen.status,
                                                 failed_check_id=screen.failed_check_id))
                        continue
                    if verify_certificates:
                        limits.time_left()
                        extra = extra_obligations_fn(system) if extra_obligations_fn else ()
                        status = _certify(system, key, dict(formalchem_root=formalchem_root), Path(directory),
                                          proof_strategy, budget.max_repair_attempts, extra)
                        records[key] = record = replace(record, cert_status=status)
                        if status != ir.STATUS_CERT_VERIFIED:
                            if len(feedback) < 8:
                                feedback.append(dict(system_sha256=key, cert_status=status))
                            continue
                    limits.time_left()
                    try:
                        result = evaluator.evaluate(system)
                        if not isinstance(result, ir.EvaluationResult):
                            raise TypeError("expected EvaluationResult")
                        if result.status == ir.STATUS_EVAL_PASSED:
                            values = dict(result.objectives)
                            if not values or any(type(v) is not Fraction for v in values.values()):
                                raise ValueError("expected finite rational objectives")
                            if items and any(k not in values for k, _ in items):
                                raise ValueError("missing objective")
                            items = items or tuple((k, "maximize") for k in values)
                    except (ArithmeticError, TypeError, ValueError, KeyError):
                        result = ir.EvaluationResult(ir.STATUS_EVAL_FAILED)
                    limits.time_left()
                    records[key] = replace(record, eval_status=result.status, objectives=result.objectives,
                                           missing_inputs=result.missing_inputs,
                                           default_fallbacks_used=result.default_fallbacks_used)
                    if result.status == ir.STATUS_EVAL_PASSED:
                        new_passed.add(key)
                    if key in new_passed and topology not in eligible_topologies:
                        eligible_topologies.add(topology)
                        fresh.append(key)
                limits.time_left()
                _, front = _rank(records.values(), items)
                fresh.sort(key=lambda h: len(systems[h].nodes))
                keys = tuple(dict.fromkeys((*fresh, *front)))
                if callable(set_context):
                    # Only fixed status codes and check IDs are safe to send to an external proposer.
                    metrics = {h: {k: str(v) for k, v in records[h].objectives} for h in keys}
                    set_context(objective_directions=items, frontier_metrics=metrics, feedback=feedback)
                if total == budget.max_candidates:
                    raise _Stop("max_candidates")
                if verify_certificates and not limits.remaining_compiles:
                    raise _Stop("max_lean_compiles")
                if not fresh and new_passed.isdisjoint(front):
                    break
                frontier = tuple(systems[k] for k in keys)
                if not frontier:
                    break
                if generation == budget.max_rounds:
                    reason = "max_rounds"
    except _Stop as stop:
        reason = str(stop)
    finally:
        _compile_admission.reset(token)
    ordered, front = _rank(records.values(), items)
    candidates = tuple(records[k] for k in (*ordered, *sorted(records.keys() - set(ordered))))
    return DiscoveryRun(run_id, budget, total, len(topologies),
                        sum(r.screen_status == ir.STATUS_SCREEN_REJECTED for r in candidates),
                        sum(r.cert_status == ir.STATUS_CERT_VERIFIED for r in candidates),
                        len(ordered), reason, items, candidates, front), systems


def export_discovery_artifacts(run: DiscoveryRun, systems_by_sha: Mapping[str, ComposedSystem],
                               output_dir: Path | str):
    root = Path(output_dir)
    systems = [systems_by_sha[key] for key in run.pareto_front]
    if any(s.canonical_sha256() != key for s, key in zip(systems, run.pareto_front)):
        raise ValueError("frontier system digest mismatch")
    root.mkdir(parents=True, exist_ok=True)
    for system in systems:
        diagram = render_diagram(system)
        directory = root / diagram.system_sha256
        directory.mkdir(exist_ok=True)
        for ext in ("svg", "dot", "json"):
            (directory / ("diagram." + ext)).write_text(getattr(diagram, ext + "_text"), encoding="utf-8")
    path = root / "summary.json"
    path.write_text(json.dumps(run.to_canonical_dict(), indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path
