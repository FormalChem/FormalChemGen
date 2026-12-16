"""Immutable typed wiring and monotonicity under composition."""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import replace

from .canonical import frozen_items
from .ir import (BridgeLemma, ChemicalMorphism, ComposedSystem, CompositionOp, LeanApp, LeanBinOp,
                 LeanConst, LeanForall, LeanLam, LeanLet, LeanRat, LeanVar, LinearBound, TypedPort, Wire)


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
                interval_spec=None, literature_conditions=()) -> ComposedSystem:
    system = ComposedSystem(name, domain_tag, nodes, tuple(wires), species, parameter_values,
                            parameter_bounds, system_constraints, interval_spec=interval_spec,
                            literature_conditions=literature_conditions)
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

def _declarations(system):
    yield "system_constraint", {c.constraint_id: c for c in system.system_constraints}
    yield "parameter_bound", dict(system.parameter_bounds)
    yield "parameter_value", dict(system.parameter_values)
    yield "species", {s.name: s for s in system.species}
    yield "literature_condition", dict(system.literature_conditions)


def _record_losses(result, parent, reason, *, overridden=()):
    """Compare values as well as names so an overwritten assignment is visible."""
    current = dict(_declarations(result))
    drops = list(result.dropped_declarations)
    overridden_keys = set(overridden)
    for kind, rows in _declarations(parent):
        for key, value in rows.items():
            if kind == "parameter_value" and key in overridden_keys and key in current[kind]:
                continue
            if current[kind].get(key) != value:
                cut = kind == "system_constraint" and reason == "dropped_in_projection"
                drops.append((kind, key, "cut_across_subgraph" if cut else reason))
    return replace(result, dropped_declarations=drops)


def _sources(left, right):
    # Conditions have no node ownership in this IR. Keep both sets, rejecting
    # contradictory descriptions under the same condition ID.
    return dict(dropped_declarations=left.dropped_declarations + right.dropped_declarations,
                literature_conditions=_merge(left.literature_conditions, right.literature_conditions))


def _node_port_keys(node_id, morphism):
    keys = {f"{node_id}.{p.name}" for p in (*morphism.inputs, *morphism.outputs)}
    keys.update(f"{node_id}.{p.direction}.{p.name}" for p in (*morphism.inputs, *morphism.outputs))
    return keys


def _node_owned_keys(node_id, morphism):
    keys = _node_port_keys(node_id, morphism)
    keys.update(f"{node_id}.{spec.parameter}" for spec in morphism.parameters)
    return keys


def _orphaned_keys(base, key, original, replacement):
    orphaned = _node_owned_keys(key, original) - _node_owned_keys(key, replacement)
    still_declared = {p.parameter for k, m in base.nodes if k != key for p in m.parameters}
    still_declared.update(p.parameter for p in replacement.parameters)
    orphaned.update(p.parameter for p in original.parameters if p.parameter not in still_declared)
    return orphaned


def _rename(system, names):
    if not names:
        return system
    refs = {f"{key}.{part}": f"{new}.{part}" for key, node in system.nodes if key in names
            for new in (names[key],) for p in (*node.inputs, *node.outputs)
            for part in (p.name, f"{p.direction}.{p.name}")}
    refs.update({f"{key}.{spec.parameter}": f"{names[key]}.{spec.parameter}"
                 for key, node in system.nodes if key in names for spec in node.parameters})
    def constraints(rows):
        return tuple(replace(c, terms=[(refs.get(k, k), w) for k, w in c.terms]) for c in rows)
    return replace(system, nodes=[(names.get(k, k), replace(m, constraints=constraints(m.constraints)))
                                  for k, m in system.nodes],
                   wires=[replace(w, source_node=names.get(w.source_node, w.source_node),
                                  target_node=names.get(w.target_node, w.target_node)) for w in system.wires],
                   parameter_values=[(refs.get(k, k), v) for k, v in system.parameter_values],
                   parameter_bounds=[(refs.get(k, k), v) for k, v in system.parameter_bounds],
                   system_constraints=constraints(system.system_constraints))

def _collision_names(left, right):
    reserved = dict(left.nodes).keys() | dict(right.nodes).keys()
    names = {}
    for key in sorted(dict(left.nodes).keys() & dict(right.nodes).keys()):
        i = 2
        while f"{key}_{i}" in reserved:
            i += 1
        names[key] = f"{key}_{i}"
        reserved.add(names[key])
    return names

def _combine(left, right, kind, name, pairs=()):
    names = _collision_names(left, right)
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
                            interval_spec=left.interval_spec or right.interval_spec, **_sources(left, other))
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
    original = dict(base.nodes)[key]
    orphaned = _orphaned_keys(base, key, original, replacement)
    updates_map = dict(frozen_items(updates))
    dropped_orphans = orphaned - updates_map.keys()
    system = replace(base, nodes=dict(base.nodes) | {key: replacement})
    params = {k: v for k, v in base.parameter_values if k not in dropped_orphans} | updates_map
    raw_bounds = fields.pop("parameter_bounds", base.parameter_bounds)
    bounds = {k: v for k, v in dict(raw_bounds).items() if k not in dropped_orphans}
    raw_constraints = fields.pop("system_constraints", base.system_constraints)
    kept_constraints = [c for c in raw_constraints if not any(t in dropped_orphans for t, _ in c.terms)]
    system = replace(system, name=name or base.name, parameter_values=params,
                     parameter_bounds=bounds, system_constraints=kept_constraints, **fields)
    system = _record_losses(system, base, f"removed_in_{kind}", overridden=updates_map.keys())
    system = _rename(system, {key: new_key} if key != new_key else {})
    result = _finish(system, kind, parents, (new_key,))
    if (base.parameter_values == result.parameter_values and
            replace(base, bridges=result.bridges).structural_sha256() == result.structural_sha256()):
        raise ValueError(f"Empty {kind}")
    return result


def _interface(node, inputs, outputs):
    return {(p.direction, p.name, p.dimension, p.quantity_kind, p.carrier)
            for ports, names in ((node.inputs, inputs), (node.outputs, outputs))
            for p in ports if names is None or p.name in names}

def _wired_ports(system, node_id):
    return ({w.target_port for w in system.wires if w.target_node == node_id},
            {w.source_port for w in system.wires if w.source_node == node_id})

def substitution(base: ComposedSystem, target_node_id: str, replacement: ChemicalMorphism, *,
                 new_node_id: str | None = None, param_updates=(), name: str | None = None) -> ComposedSystem:
    """Preserve wired types even on self-loops. _finish validates bounds against the resulting peers."""
    original = dict(base.nodes).get(target_node_id)
    used = _wired_ports(base, target_node_id)
    if original is None or not _interface(original, *used) <= _interface(replacement, *used):
        raise ValueError(f"Invalid replacement interface for {target_node_id!r}")
    # Preserve calibration bounds only for explicitly re-supplied param_updates whose old owner disappeared.
    bounds = dict(base.parameter_bounds)
    explicit_updates = dict(frozen_items(param_updates)).keys()
    declared = {p.parameter for k, m in base.nodes if k != target_node_id for p in m.parameters}
    declared.update(p.parameter for p in replacement.parameters)
    for p in original.parameters:
        if p.parameter in explicit_updates and p.parameter not in declared:
            bounds.setdefault(p.parameter, LinearBound(p.lower, p.upper))
    return _mutate(base, target_node_id, replacement, new_node_id or target_node_id, param_updates,
                   name, "substitution", (base,), parameter_bounds=bounds)


def crossover(left: ComposedSystem, right: ComposedSystem, left_node_id: str, right_node_id: str, *,
              name: str | None = None) -> ComposedSystem:
    if right_node_id not in dict(right.nodes):
        raise ValueError(f"Unknown donor {right_node_id!r}")
    inner = _subsystem(right, {right_node_id}, keep_globals=False)
    graft = _rename(inner, {right_node_id: left_node_id})
    return _mutate(left, left_node_id, dict(graft.nodes)[left_node_id], left_node_id,
                   graft.parameter_values, name, "crossover", (left, right),
                   parameter_bounds=dict(left.parameter_bounds) | dict(graft.parameter_bounds),
                   system_constraints=_records(left.system_constraints, graft.system_constraints, "constraint_id"),
                   species=_records(left.species, graft.species, "name"), **_sources(left, graft))


# Public spelling used by callers that name the operation after its target.
substitute_node = substitution


def _connected_ids(system, ids, role):
    selected = set(ids)
    if not selected or len(selected) != len(ids) or not selected <= dict(system.nodes).keys():
        raise ValueError(f"Invalid {role} node selection")
    neighbors = defaultdict(set)
    for w in system.wires:
        if w.source_node in selected and w.target_node in selected:
            neighbors[w.source_node].add(w.target_node)
            neighbors[w.target_node].add(w.source_node)
    pending, seen = [ids[0]], set()
    while pending:
        key = pending.pop()
        if key not in seen:
            seen.add(key)
            pending.extend(neighbors[key] - seen)
    if seen != selected:
        raise ValueError(f"Disconnected {role} subgraph")
    return selected


def _subsystem(system, keep, *, keep_globals):
    """Project declarations onto the retained nodes, excluding constraints across the cut."""
    nodes = [(k, m) for k, m in system.nodes if k in keep]
    wires = [w for w in system.wires if w.source_node in keep and w.target_node in keep]
    scalars = (dict(system.parameter_values).keys() | dict(system.parameter_bounds).keys()
               | {s.name for s in system.species} | {p.parameter for _, m in system.nodes for p in m.parameters})
    retained, removed = set(), set()
    for key, node in system.nodes:
        refs = retained if key in keep else removed
        refs.update(p.parameter for p in node.parameters)
        for r in node.reactions:
            refs.update(r.param_names)
            refs.update(n for n, _ in (*r.reactants, *r.products))
        ports = (*node.inputs, *node.outputs)
        local = {p.name for p in ports}
        refs.update(local - scalars)
        for p in ports:
            refs.update((f"{key}.{p.name}", f"{key}.{p.direction}.{p.name}"))
        refs.update(n for c in node.constraints for n, _ in c.terms if n not in local)

    excluded = removed - retained
    constraints = []
    for c in system.system_constraints:
        terms = {n for n, _ in c.terms}
        if not terms & excluded and (keep_globals or terms & retained or len(nodes) == len(system.nodes)):
            constraints.append(c)
    retained.update(n for c in constraints for n, _ in c.terms)

    def belongs(n):
        return n not in excluded if keep_globals else n in retained

    result = replace(system, nodes=nodes, wires=wires, bridges=(), system_constraints=constraints,
                     parameter_values=[(k, v) for k, v in system.parameter_values if belongs(k)],
                     parameter_bounds=[(k, v) for k, v in system.parameter_bounds if belongs(k)],
                     species=[s for s in system.species if belongs(s.name)])
    return _record_losses(result, system, "dropped_in_projection")


def _match_boundary(port_name, candidates):
    matches = list(candidates)
    preferred = [endpoint for endpoint in matches if endpoint[1] == port_name]
    choices = preferred or matches
    if len(choices) != 1:
        raise ValueError(f"Expected one compatible boundary port for {port_name!r}, got {choices}")
    return choices[0]


def subgraph_crossover(recipient: ComposedSystem, donor: ComposedSystem,
                       recipient_node_ids: Sequence[str], donor_node_ids: Sequence[str], *,
                       entry_wires: Sequence[tuple[tuple[str, str], tuple[str, str]]] | None = None,
                       exit_wires: Sequence[tuple[tuple[str, str], tuple[str, str]]] | None = None,
                       name: str | None = None) -> ComposedSystem:
    """Replace a connected induced subgraph. Explicit pairs use each parent's original node IDs."""
    cut = _connected_ids(recipient, recipient_node_ids, "recipient")
    selected = _connected_ids(donor, donor_node_ids, "donor")
    outer = _subsystem(recipient, dict(recipient.nodes).keys() - cut, keep_globals=True)
    inner = _subsystem(donor, selected, keep_globals=False)
    names = _collision_names(outer, inner)
    outer_out, outer_in = _validate_wires(outer)
    inner_out, inner_in = _validate_wires(inner)
    driven = {(w.target_node, w.target_port) for w in inner.wires}
    graft = _rename(inner, names)
    wires = [*outer.wires, *graft.wires]

    if entry_wires is None:
        entry_wires = []
        for w in recipient.wires:
            if w.source_node not in cut and w.target_node in cut:
                src = (w.source_node, w.source_port)
                dst = _match_boundary(w.target_port, (b for b, p in inner_in.items()
                                      if b not in driven and ports_compatible(outer_out[src], p)))
                entry_wires.append((src, dst))
    if exit_wires is None:
        exit_wires = []
        for w in recipient.wires:
            if w.source_node in cut and w.target_node not in cut:
                dst = (w.target_node, w.target_port)
                src = _match_boundary(w.source_port, (a for a, p in inner_out.items()
                                      if ports_compatible(p, outer_in[dst])))
                exit_wires.append((src, dst))

    for src, dst in entry_wires:
        if src not in outer_out or dst not in inner_in:
            raise ValueError(f"Invalid entry {src} -> {dst}")
        wires.append(Wire(*src, names.get(dst[0], dst[0]), dst[1], outer_out[src].carrier))
    for src, dst in exit_wires:
        if src not in inner_out or dst not in outer_in:
            raise ValueError(f"Invalid exit {src} -> {dst}")
        wires.append(Wire(names.get(src[0], src[0]), src[1], *dst, inner_out[src].carrier))

    system = replace(outer, name=name or recipient.name, nodes=(*outer.nodes, *graft.nodes), wires=wires,
                     species=_records(outer.species, graft.species, "name"),
                     parameter_values=_merge(outer.parameter_values, graft.parameter_values),
                     parameter_bounds=_merge(outer.parameter_bounds, graft.parameter_bounds),
                     system_constraints=_records(outer.system_constraints, graft.system_constraints, "constraint_id"),
                     **_sources(outer, graft))
    result = _finish(system, "crossover", (recipient, donor), dict(graft.nodes))
    if (result.parameter_values == recipient.parameter_values and
            result.structural_sha256() == recipient.structural_sha256()):
        raise ValueError("Empty subgraph_crossover")
    return result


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
            return instantiate(term.args[0]), o
        raise ValueError(f"Expected a monotonicity obligation for {edge.edge_id}")
    return None, None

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
        start = len(binders)
        concrete, obligation = _binding(morphism, edge, i, binders)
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
            if obligation.kind == "derived_monotonicity":
                # A transformed output (e.g. log10 of a ratio) needs the full structural proof.
                proof = "; ".join(obligation.hint_tactics)
                steps.append(f"have derived{i} : {obligation.lean_statement.render()} := by {proof}")
                tactic = f"exact derived{i} " + " ".join(k for k, _ in binders[start:])
            elif edge.comparison == "pointwise_lt" or restricted and not edge.comparison.endswith("On"):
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
