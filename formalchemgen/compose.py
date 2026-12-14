"""Immutable typed wiring and monotonicity under composition."""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import replace

from .canonical import frozen_items
from .ir import (BridgeLemma, ChemicalMorphism, ComposedSystem, CompositionOp, LeanApp, LeanBinOp,
                 LeanConst, LeanForall, LeanLam, LeanLet, LeanRat, LeanVar, TypedPort, Wire)


def ports_compatible(src: TypedPort, dst: TypedPort) -> bool:
    if (src.direction, dst.direction) != ("out", "in") or (
            src.dimension, src.quantity_kind, src.carrier) != (dst.dimension, dst.quantity_kind, dst.carrier):
        return False
    limits = (src.bounds, dst.bounds)
    lo = max((b.lower for b in limits if b.lower is not None), default=None)
    hi = min((b.upper for b in limits if b.upper is not None), default=None)
    return lo is None or hi is None or lo < hi or lo == hi and all(b.contains(lo) for b in limits)

def _ports(nodes, side):
    result = {}
    for key, node in nodes:
        for p in node.inputs if side == "in" else node.outputs:
            if (key, p.name) in result or p.direction != side:
                raise ValueError(f"Ambiguous or misdirected port {(key, side, p.name)}")
            result[key, p.name] = p
    return result

def _validate_wires(system):
    src, dst = _ports(system.nodes, "out"), _ports(system.nodes, "in")
    driven = set()
    for w in system.wires:
        a, b = (w.source_node, w.source_port), (w.target_node, w.target_port)
        if a not in src or b not in dst or not ports_compatible(src[a], dst[b]) or w.carrier != src[a].carrier:
            raise ValueError(f"Incompatible wire {a} -> {b}")
        if b in driven:
            raise ValueError(f"Multiple drivers for {b}")
        driven.add(b)
    return src, dst

def _finish(system, kind, parents, changed):
    lineage = CompositionOp(kind, tuple(p.canonical_sha256() for p in parents), sorted(set(changed)), kind)
    return replace(system, lineage=lineage, wires=sorted(system.wires, key=Wire.canonical_json),
                   bridges=derive_monotone_bridges(system))


def seed_system(name: str, domain_tag: str, nodes: Mapping[str, ChemicalMorphism], wires: Sequence[Wire] = (),
                *, species=(), parameter_values=(), parameter_bounds=(), system_constraints=(),
                interval_spec=None) -> ComposedSystem:
    system = ComposedSystem(name, domain_tag, nodes, tuple(wires), species, parameter_values,
                            parameter_bounds, system_constraints, interval_spec=interval_spec)
    return _finish(system, "seed", (), ())

def _merge(left, right):
    values = dict(frozen_items(left))
    for key, value in frozen_items(right):
        if key in values and values[key] != value:
            raise ValueError(f"Conflicting declarations of {key!r}")
        values[key] = value
    return values

def _records(left, right, attr):
    left, right = tuple(left), tuple(right)
    rows = _merge(((getattr(r, attr), r) for r in left), ((getattr(r, attr), r) for r in right))
    return tuple(rows[k] for k in dict.fromkeys(getattr(r, attr) for r in (*left, *right)))

def _rename(system, names):
    if not names:
        return system
    refs = {f"{key}.{part}": f"{new}.{part}" for key, node in system.nodes if key in names
            for new in (names[key],) for p in (*node.inputs, *node.outputs)
            for part in (p.name, f"{p.direction}.{p.name}")}
    def constraints(rows):
        return tuple(replace(c, terms=[(refs.get(k, k), w) for k, w in c.terms]) for c in rows)
    return replace(system, nodes=[(names.get(k, k), replace(m, constraints=constraints(m.constraints)))
                                  for k, m in system.nodes],
                   wires=[replace(w, source_node=names.get(w.source_node, w.source_node),
                                  target_node=names.get(w.target_node, w.target_node)) for w in system.wires],
                   system_constraints=constraints(system.system_constraints))

def _combine(left, right, kind, name, pairs=()):
    reserved = dict(left.nodes).keys() | dict(right.nodes).keys()
    names = {}
    for key in sorted(dict(left.nodes).keys() & dict(right.nodes).keys()):
        i = 2
        while f"{key}_{i}" in reserved:
            i += 1
        names[key] = f"{key}_{i}"
        reserved.add(names[key])
    other = _rename(right, names)
    outputs, inputs = _ports(left.nodes, "out"), _ports(other.nodes, "in")
    if pairs is None:
        used = {(w.source_node, w.source_port) for w in left.wires}
        driven = {(w.target_node, w.target_port) for w in other.wires}
        matches = [(a, b) for a in sorted(outputs.keys() - used) for b in sorted(inputs.keys() - driven)
                   if ports_compatible(outputs[a], inputs[b])]
        if any(n > 1 for side in zip(*matches) for n in Counter(side).values()):
            raise ValueError("Ambiguous serial interface; specify wire_pairs")
    else:
        matches = [(a, (names.get(node, node), p)) for a, (node, p) in pairs]
    if kind == "seq" and not matches:
        raise ValueError("No serial connection")
    wires = [*left.wires, *other.wires]
    for a, b in matches:
        if a not in outputs or b not in inputs:
            raise ValueError(f"Missing serial endpoint {a} -> {b}")
        wires.append(Wire(*a, *b, outputs[a].carrier))
    if left.interval_spec and right.interval_spec and left.interval_spec != right.interval_spec:
        raise ValueError("Incompatible interval evaluator specifications")
    system = ComposedSystem(name or f"{left.name}_{kind}_{right.name}", left.domain_tag, (*left.nodes, *other.nodes), wires,
                            _records(left.species, other.species, "name"),
                            _merge(left.parameter_values, other.parameter_values),
                            _merge(left.parameter_bounds, other.parameter_bounds),
                            _records(left.system_constraints, other.system_constraints, "constraint_id"),
                            interval_spec=left.interval_spec or right.interval_spec)
    return _finish(system, kind, (left, right), dict(other.nodes))

def seq(left: ComposedSystem, right: ComposedSystem, wire_pairs: Sequence[
        tuple[tuple[str, str], tuple[str, str]]] | None = None, *, name: str | None = None) -> ComposedSystem:
    return _combine(left, right, "seq", name, wire_pairs)


def par(left: ComposedSystem, right: ComposedSystem, *, name: str | None = None) -> ComposedSystem:
    return _combine(left, right, "par", name)


def addition(base: ComposedSystem, node_id: str, morphism: ChemicalMorphism, new_wires: Sequence[Wire], *,
             new_species=(), new_params=(), new_bounds=(), new_constraints=(), name: str | None = None) -> ComposedSystem:
    system = replace(base, name=name or base.name, nodes=(*base.nodes, (node_id, morphism)),
                     wires=(*base.wires, *new_wires), species=_records(base.species, new_species, "name"),
                     parameter_values=_merge(base.parameter_values, new_params),
                     parameter_bounds=_merge(base.parameter_bounds, new_bounds),
                     system_constraints=_records(base.system_constraints, new_constraints, "constraint_id"))
    return _finish(system, "addition", (base,), (node_id,))

def _mutate(base, key, replacement, new_key, updates, name, kind, parents, **fields):
    if key not in dict(base.nodes) or new_key != key and new_key in dict(base.nodes):
        raise ValueError(f"Invalid replacement {key!r} -> {new_key!r}")
    system = replace(base, nodes=dict(base.nodes) | {key: replacement})
    system = _rename(system, {key: new_key} if key != new_key else {})
    system = replace(system, name=name or base.name,
                     parameter_values=dict(base.parameter_values) | dict(frozen_items(updates)), **fields)
    result = _finish(system, kind, parents, (new_key,))
    if (base.parameter_values == result.parameter_values and
            replace(base, bridges=result.bridges).structural_sha256() == result.structural_sha256()):
        raise ValueError(f"Empty {kind}")
    return result


def substitution(base: ComposedSystem, target_node_id: str, replacement: ChemicalMorphism, *,
                 new_node_id: str | None = None, param_updates=(), name: str | None = None) -> ComposedSystem:
    return _mutate(base, target_node_id, replacement, new_node_id or target_node_id, param_updates,
                   name, "substitution", (base,))


def crossover(left: ComposedSystem, right: ComposedSystem, left_node_id: str, right_node_id: str, *,
              name: str | None = None) -> ComposedSystem:
    donor = dict(right.nodes).get(right_node_id)
    if donor is None:
        raise ValueError(f"Unknown donor {right_node_id!r}")
    params = {s.parameter for s in donor.parameters} | {k for r in donor.reactions for k in r.param_names}
    species = {k for r in donor.reactions for k, _ in (*r.reactants, *r.products)}
    params.update(k for c in donor.constraints for k, _ in c.terms)
    if right_node_id != left_node_id:
        donor = dict(_rename(replace(right, nodes={right_node_id: donor}), {right_node_id: left_node_id}).nodes)[left_node_id]
    values = [(k, v) for k, v in right.parameter_values if k in params]
    return _mutate(left, left_node_id, donor, left_node_id, values, name, "crossover", (left, right),
                   parameter_bounds=dict(left.parameter_bounds) | {k: v for k, v in right.parameter_bounds if k in params},
                   species=_records(left.species, [s for s in right.species if s.name in species], "name"))

def _accepts(output, edge):
    if edge.domain_kind == "rat_interval":
        return output == "Ioo_zero_one" and edge.domain_bounds.lower <= 0 and edge.domain_bounds.upper >= 1
    domains = {"univ": {"univ"}, "Ioi_zero": {"univ", "Ioi_zero"},
               "Ioo_zero_one": {"univ", "Ioi_zero", "Ioc_zero_one", "Ioo_zero_one"}}
    return edge.domain_kind in domains[output]

def _app(name, *terms):
    return LeanApp(LeanConst(name), terms)

def _domain(kind, bounds):
    zero, one = LeanRat(0), LeanRat(1)
    if kind == "rat_interval":
        return _app("Set.Icc", *(_app("Rat.castHom", LeanConst("Real"), LeanRat(x.numerator, x.denominator))
                                 for x in (bounds.lower, bounds.upper)))
    return {"Ioi_zero": _app("Set.Ioi", zero), "Ioo_zero_one": _app("Set.Ioo", zero, one),
            "Ioc_zero_one": _app("Set.Ioc", zero, one), "univ": LeanConst("Set.univ")}[kind]

def _binding(node, edge, i, binders):
    """Instantiate a normalized edge obligation with fresh, scoped parameters."""
    for o in node.obligations:
        if (o.obligation_id, o.tier) != (edge.edge_id, "structural"):
            continue
        term, context = o.lean_statement, {}
        prefix = f"p{i}_"
        while prefix in term.render():
            prefix += "v"
        def instantiate(body):
            used = set(re.findall(r"\w+", body.render()))
            for key in sorted(used & context.keys()):
                body = LeanLet(key, context[key], body)
            return body
        while isinstance(term, LeanForall):
            for key, typ in term.binders:
                fresh = prefix + str(len(binders))
                binders.append((fresh, instantiate(typ)))
                context[key] = LeanVar(fresh)
            term = term.body
        if isinstance(term, LeanApp) and isinstance(term.fn, LeanConst) and term.fn.fqn in (
                "StrictMono", "StrictAnti", "StrictMonoOn", "StrictAntiOn"):
            return instantiate(term.args[0])
        raise ValueError(f"Expected a monotonicity obligation for {edge.edge_id}")
    return None

def _qualified(symbol, modules):
    return "Chemlib." + symbol if any(symbol.startswith(m + ".") for m in modules) else symbol

def _bridge(path, nodes, index):
    ids, edges = zip(*path)
    real = LeanConst("Real")
    binders, steps = [], []
    x, y = LeanVar("x"), LeanVar("y")
    first = edges[0]
    # The frozen BridgeLemma domain enum can represent only the open interior of Ioc.
    effective = "Ioo_zero_one" if first.domain_kind == "Ioc_zero_one" else first.domain_kind
    incoming = _domain(effective, first.domain_bounds)
    order, decreasing = "hxy", False
    for i, (node, edge) in enumerate(path):
        scope = _domain(edge.domain_kind, edge.domain_bounds)
        morphism = nodes[node]
        concrete = _binding(morphism, edge, i, binders)
        fn = concrete or LeanVar(f"f{i}")
        if not concrete:
            binders.append((fn.name, LeanBinOp("→", real, real)))
        mono = "StrictMono" if edge.direction == "increasing" else "StrictAnti"
        restricted = edge.domain_kind != "univ"
        on = restricted or edge.comparison.endswith("On")
        law = _app(mono + "On", fn, scope) if on else _app(mono, fn)
        if concrete:
            theorem = _qualified(edge.theorem_fqn, morphism.chemlib_modules)
            comparison = "intro a ha b hb hab" if on else "intro a b hab"
            tactic = f"solve_by_elim [{theorem}]"
            if edge.comparison == "pointwise_lt" or restricted and not edge.comparison.endswith("On"):
                tactic = f"{comparison}; apply {theorem} <;> assumption"
            steps.append(f"have law{i} : {law.render()} := by {tactic}")
        else:
            binders.append((f"law{i}", law))
        if i and restricted:
            prev = edges[i-1]
            maps = _app("Set.MapsTo", previous_fn, _domain(prev.domain_kind, prev.domain_bounds),
                        _domain(prev.codomain_kind, None))
            if previous_concrete:
                producer = nodes[ids[i-1]]
                symbols = (prev.codomain_lemma_fqn,) if prev.codomain_lemma_fqn else producer.chemlib_symbols
                lemmas = ", ".join(_qualified(s, producer.chemlib_modules) for s in symbols)
                intro = "constructor <;> " if not prev.codomain_lemma_fqn and prev.codomain_kind == "Ioo_zero_one" else ""
                steps.append(f"have range{i} : {maps.render()} := by intro z hz; {intro}solve_by_elim [{lemmas}]")
            else:
                binders.append((f"range{i}", maps))
        previous_fn, previous_concrete = fn, concrete
        if on:
            for v, term in (("x", x), ("y", y)):
                member = f"hm{i}{v}"
                if not restricted:
                    reason = "Set.mem_univ _"
                elif not i:
                    reason = f"h{v}" if effective == first.domain_kind else f"⟨h{v}.1, h{v}.2.le⟩"
                else:
                    prior = f"hm{i-1}{v}" if edges[i-1].domain_kind != "univ" else "(Set.mem_univ _)"
                    reason = f"range{i} {prior}"
                    if prev.codomain_kind != edge.domain_kind:
                        promote = {"Ioi_zero": "exact h.1", "Ioc_zero_one": "exact ⟨h.1, h.2.le⟩",
                                   "rat_interval": "exact ⟨le_trans (by norm_num [Rat.castHom]) h.1.le, le_trans h.2.le (by norm_num [Rat.castHom])⟩"}
                        reason = f"by have h := {reason}; {promote[edge.domain_kind]}"
                steps.append(f"have {member} : {term.render()} ∈ {scope.render()} := {reason}")
        a, b = ("y", "x") if decreasing else ("x", "y")
        args = f"hm{i}{a} hm{i}{b} " if on else ""
        x, y = LeanApp(fn, (x,)), LeanApp(fn, (y,))
        decreasing ^= edge.direction == "decreasing"
        result = LeanBinOp("<", y, x) if decreasing else LeanBinOp("<", x, y)
        steps.append(f"have h{i} : {result.render()} := law{i} {args}{order}")
        order = f"h{i}"
    body = LeanLam((("x", real),), x)
    name = "StrictAnti" if decreasing else "StrictMono"
    goal = _app(name, body) if effective == "univ" else _app(name + "On", body, incoming)
    intro = "x y hxy" if effective == "univ" else "x hx y hy hxy"
    proof = ("intro " + " ".join(k for k, _ in binders) + " " + intro, *steps, f"exact {order}")
    modules = {m for k in ids for m in nodes[k].chemlib_modules}
    modules.update(m for k, e in path for o in nodes[k].obligations if o.obligation_id == e.edge_id for m in o.required_modules)
    for key, typ in reversed(binders):
        used = key in re.findall(r"\w+", goal.render())
        goal = LeanForall(((key, typ),), goal) if used else LeanBinOp("→", typ, goal)
    return BridgeLemma(f"bridge_{index}", f"bridge_{index}", ids, edges, "decreasing" if decreasing else "increasing",
                       effective, sorted(modules), goal, proof)

def derive_monotone_bridges(system: ComposedSystem) -> tuple[BridgeLemma, ...]:
    """Use concrete normalized edge obligations where available, otherwise quantify the edge law."""
    outputs, inputs = _validate_wires(system)
    nodes = dict(system.nodes)
    starts, wires = defaultdict(list), defaultdict(list)
    for key, node in system.nodes:
        for edge in sorted(node.monotone_edges, key=lambda e: e.canonical_json()):
            if edge.chainable and (key, edge.source_port) in inputs and (key, edge.target_port) in outputs:
                starts[key, edge.source_port].append((key, edge))
    for w in sorted(system.wires, key=Wire.canonical_json):
        wires[w.source_node, w.source_port].append((w.target_node, w.target_port))
    found = []
    stack = [(item,) for group in starts.values() for item in group][::-1]
    while stack:
        path = stack.pop()
        key, edge = path[-1]
        if len(path) >= 2:
            found.append(_bridge(path, nodes, len(found)))
        visited = {k for k, _ in path}
        stack.extend(path + (item,) for dest in reversed(wires[key, edge.target_port])
                     for item in reversed(starts[dest]) if item[0] not in visited and _accepts(edge.codomain_kind, item[1]))
    return tuple(found)
