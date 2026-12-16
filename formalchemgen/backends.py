"""Structural proposal, replay and registered numerical semantics."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from functools import partial
from itertools import permutations
import json
from typing import Any, Protocol

from .catalog import MorphismCatalog
from .compose import addition, crossover, seed_system, seq, subgraph_crossover, substitution
from .intervals import Budget, RatInterval
from .ir import (ComposedSystem, DiscoveryBudget, EvaluationResult, IntervalPrediction,
                 Wire, STATUS_EVAL_NOT_RUN)
from .krawczyk import solve_krawczyk
from .repair import LLMClient


class ProposerBackend(Protocol):
    def propose(self, frontier: Sequence[ComposedSystem], catalog: MorphismCatalog,
                seen_hashes: frozenset[str], budget: DiscoveryBudget) -> tuple[ComposedSystem, ...]: ...


class SimulationBackend(Protocol):
    def evaluate(self, system: ComposedSystem) -> EvaluationResult: ...


class IntervalEvaluatorBackend(Protocol):
    def residual_and_jacobian(self, state_box: tuple[RatInterval, ...], param_box: Mapping[str, RatInterval]
                              ) -> tuple[tuple[RatInterval, ...], tuple[tuple[RatInterval, ...], ...]]: ...

    def predict_observables(self, system: ComposedSystem, param_box: Mapping[str, RatInterval],
                            conditions: Mapping[str, RatInterval]) -> tuple[IntervalPrediction, ...]: ...


class ReplayLLMClient:
    """Replay by exact user prompt or consume responses in call order."""
    def __init__(self, responses: Mapping[str, str] | Sequence[str]):
        self.mapping = dict(responses) if isinstance(responses, Mapping) else None
        if isinstance(responses, str):
            raise TypeError("expected a sequence of complete responses")
        self.responses = iter(tuple(responses)) if self.mapping is None else None

    def complete(self, system_prompt: str, user_prompt: str) -> str:
        if self.mapping is not None:
            return self.mapping[user_prompt]
        try:
            return next(self.responses)
        except StopIteration as exc:
            raise ValueError("replay exhausted") from exc


def _node_id(system, morphism_id):
    occupied = dict(system.nodes)
    key = morphism_id
    suffix = 1
    while key in occupied:
        suffix += 1
        key = f"{morphism_id}_{suffix}"
    return key


def _extensions(frontier, catalog):
    for system in frontier:
        used_inputs = {(w.target_node, w.target_port) for w in system.wires}
        used_outputs = {(w.source_node, w.source_port) for w in system.wires}
        for key, node in system.nodes:
            for port in (*node.inputs, *node.outputs):
                incoming = port.direction == "in"
                if (key, port.name) in (used_inputs if incoming else used_outputs):
                    continue
                lookup = catalog.find_producers if incoming else catalog.find_consumers
                for mid, pname in lookup(port.dimension, port.quantity_kind, carrier=port.carrier):
                    other = catalog.get(mid)
                    new_id = _node_id(system, mid)
                    if incoming:
                        wire = Wire(new_id, pname, key, port.name, port.carrier)
                        yield addition, (system, new_id, other, (wire,))
                    else:
                        single = seed_system(mid, system.domain_tag, {new_id: other})
                        yield seq, (system, single, (((key, port.name), (new_id, pname)),))


def _compatible(left, right):
    return all({p.name: p for p in a} == {p.name: p for p in b}
               for a, b in ((left.inputs, right.inputs), (left.outputs, right.outputs)))


def _connected_pairs(system):
    # An edge is the smallest connected multi-node cut. Ignore parallel edges and loops.
    return tuple(dict.fromkeys(tuple(sorted((w.source_node, w.target_node))) for w in system.wires
                               if w.source_node != w.target_node))


def _operations(frontier, catalog):
    yield from _extensions(frontier, catalog)
    # Exact matches also cover isolated nodes with no output to match on.
    for system in frontier:
        for key, node in system.nodes:
            for other in catalog.compatible_substitutions(node):
                yield substitution, (system, key, other)
    for system in frontier:
        for key, node in system.nodes:
            exact = {m.morphism_id for m in catalog.compatible_substitutions(node)}
            for other in catalog.compatible_substitutions_for_system(system, key):
                if other.morphism_id not in exact:
                    yield substitution, (system, key, other)
    for left, right in permutations(frontier, 2):
        for key, node in left.nodes:
            for source, donor in right.nodes:
                if _compatible(node, donor):
                    yield crossover, (left, right, key, source)
    if len(frontier) >= 2:
        pairs = [_connected_pairs(system) for system in frontier]
        for i, j in permutations(range(len(frontier)), 2):
            left, right = frontier[i], frontier[j]
            for donor in pairs[j]:
                for key, _ in left.nodes:
                    yield subgraph_crossover, (left, right, (key,), donor)
                for cut in pairs[i]:
                    yield subgraph_crossover, (left, right, cut, donor)


def _collect(operations, seen_hashes, limit):
    result = {}
    if limit:
        for operation, args in operations:
            try:
                candidate = operation(*args)
            except (KeyError, ValueError, TypeError):
                continue
            digest = candidate.canonical_sha256()
            if digest not in seen_hashes:
                result.setdefault(digest, candidate)
            if len(result) >= limit:
                break
    return tuple(result.values())


class RuleBasedProposer:
    def propose(self, frontier, catalog, seen_hashes, budget):
        return _collect(_operations(frontier, catalog), seen_hashes, budget.max_candidates)


def _plan_nodes(value):
    if not isinstance(value, list) or not value or not all(isinstance(k, str) and k for k in value):
        raise ValueError("expected a nonempty list of node IDs")
    return tuple(value)


def _plan_wires(value):
    if not isinstance(value, list):
        raise ValueError("expected a list of wires")
    pairs = []
    for wire in value:
        if not isinstance(wire, list):
            raise ValueError("invalid wire")
        if len(wire) == 2 and all(isinstance(end, list) and len(end) == 2 for end in wire):
            wire = wire[0] + wire[1]
        if len(wire) != 4 or not all(isinstance(k, str) and k for k in wire):
            raise ValueError("invalid endpoints")
        pairs.append(((wire[0], wire[1]), (wire[2], wire[3])))
    return pairs


class LLMProposer:
    """Accept a JSON list of single mutations relative to named frontier hashes."""
    def __init__(self, client: LLMClient, catalog: MorphismCatalog, *, goal: str = "",
                 objective_directions: Sequence[tuple[str, str]] = (),
                 feedback_history: Sequence[Mapping[str, Any]] = ()):
        self.client = client
        self.catalog = catalog
        self.goal = goal
        self.objective_directions = tuple(objective_directions)
        self.frontier_metrics = {}
        self.feedback_history = [dict(row) for row in feedback_history[-12:]]

    def set_context(self, *, goal=None, objective_directions=None, frontier_metrics=None, feedback=None):
        if goal is not None:
            self.goal = goal
        if objective_directions is not None:
            self.objective_directions = tuple(objective_directions)
        if frontier_metrics is not None:
            self.frontier_metrics = {key: dict(values) for key, values in frontier_metrics.items()}
        if feedback:
            rows = (feedback,) if isinstance(feedback, Mapping) else feedback
            self.feedback_history = [*self.feedback_history, *(dict(row) for row in rows)][-12:]

    def propose(self, frontier, catalog, seen_hashes, budget):
        by_hash = {s.canonical_sha256(): s for s in frontier}
        def ports(node):
            return {p.direction + "." + p.name: [p.quantity_kind, p.carrier, p.dimension.to_canonical_dict()]
                    for p in (*node.inputs, *node.outputs)}
        registered = {m.morphism_id: m for m in self.catalog.all_morphisms()}
        available = {m.morphism_id: ports(m) for m in catalog.all_morphisms()
                     if registered.get(m.morphism_id) == m}
        payload = dict(catalog=available, frontier={k: v.to_canonical_dict() for k, v in by_hash.items()})
        context = dict(goal=self.goal, objective_directions=self.objective_directions,
                       frontier_metrics=self.frontier_metrics, feedback_history=self.feedback_history)
        payload.update((key, value) for key, value in context.items() if value)
        prompt = json.dumps(payload, sort_keys=True)
        instruction = ("Return a JSON array. Each object has op and parent (a frontier hash). "
                       "For addition or seq include morphism and wire [sourceNode,sourcePort,targetNode,targetPort]; "
                       "use $new for the new node. For substitution include node and morphism. "
                       "For crossover include node, donor (frontier hash) and donor_node.")
        if any(context.values()):
            instruction += (" Use the objectives and feedback to improve the frontier. For subgraph_crossover "
                            "include donor (frontier hash), nodes and donor_nodes (connected node ID lists). "
                            "Optional entry_wires and exit_wires are arrays of [sourceNode,sourcePort,"
                            "targetNode,targetPort] using original parent IDs.")
        try:
            plans = json.loads(self.client.complete(instruction, prompt))
        except (ValueError, RecursionError, TypeError):
            return ()
        def operations():
            for plan in plans if isinstance(plans, list) else ():
                try:
                    op = plan["op"]
                    base = by_hash[plan["parent"]]
                    if op == "subgraph_crossover":
                        right = by_hash[plan["donor"]]
                        wires = {k: _plan_wires(plan[k]) for k in ("entry_wires", "exit_wires") if k in plan}
                        yield partial(subgraph_crossover, **wires), (
                            base, right, _plan_nodes(plan["nodes"]), _plan_nodes(plan["donor_nodes"]))
                        continue
                    if op == "crossover":
                        right = by_hash[plan["donor"]]
                        node = dict(base.nodes)[plan["node"]]
                        donor = dict(right.nodes)[plan["donor_node"]]
                        if _compatible(node, donor):
                            yield crossover, (base, right, plan["node"], plan["donor_node"])
                        continue
                    mid = plan["morphism"]
                    if mid not in available:
                        continue
                    other = catalog.get(mid)
                    if op == "substitution":
                        if (other in catalog.compatible_substitutions_for_system(base, plan["node"])
                                or other in catalog.compatible_substitutions(dict(base.nodes)[plan["node"]])):
                            yield substitution, (base, plan["node"], other)
                    elif op in ("addition", "seq"):
                        new = _node_id(base, mid)
                        src, out, dst, inp = plan["wire"]
                        if (src == "$new") == (dst == "$new"):
                            continue
                        a, b = new if src == "$new" else src, new if dst == "$new" else dst
                        if op == "seq":
                            single = seed_system(mid, base.domain_tag, {new: other})
                            pair = (single, base) if src == "$new" else (base, single)
                            yield seq, (*pair, (((a, out), (b, inp)),))
                        else:
                            source = other if src == "$new" else dict(base.nodes)[src]
                            port = next(p for p in source.outputs if p.name == out)
                            yield addition, (base, new, other, (Wire(a, out, b, inp, port.carrier),))
                except (KeyError, IndexError, TypeError, ValueError, StopIteration):
                    continue
        return _collect(operations(), seen_hashes, budget.max_candidates)


class RegistryEvaluatorBackend:
    """Dispatch whole-system evaluations using the registered semantics of their nodes."""
    def __init__(self):
        self._numeric = {}
        self._interval = {}

    def register_simulation(self, semantics_ref: str, evaluator: SimulationBackend):
        self._numeric[semantics_ref] = evaluator

    def register_interval(self, evaluator_ref: str, evaluator: IntervalEvaluatorBackend):
        self._interval[evaluator_ref] = evaluator

    def evaluate(self, system: ComposedSystem) -> EvaluationResult:
        refs = {m.semantics_ref for _, m in system.nodes if m.semantics_ref in self._numeric}
        if not refs:
            return EvaluationResult(STATUS_EVAL_NOT_RUN)
        evaluators = [self._numeric[key] for key in sorted(refs)]
        if any(e is not evaluators[0] for e in evaluators):
            raise ValueError("ambiguous whole-system evaluator")
        return evaluators[0].evaluate(system)

    def _interval_backend(self, system, param_box):
        spec = system.interval_spec
        if spec is None or set(spec.param_layout) != set(param_box):
            raise ValueError("parameter box differs from the interval specification")
        return self._interval[spec.evaluator_ref]

    def solve(self, system, state_box, param_box, *, budget=Budget(), param_jacobian=None):
        backend = self._interval_backend(system, param_box)
        if len(state_box) != len(system.interval_spec.state_layout):
            raise ValueError("incorrect state dimension")
        return solve_krawczyk(lambda box: backend.residual_and_jacobian(box, param_box),
                              state_box, budget=budget, param_jacobian=param_jacobian)

    def predict_observables(self, system, param_box, conditions):
        backend = self._interval_backend(system, param_box)
        predictions = backend.predict_observables(system, param_box, conditions)
        if tuple(p.observable_quantity for p in predictions) != system.interval_spec.observable_names:
            raise ValueError("observable layout mismatch")
        return predictions
