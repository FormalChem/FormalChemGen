"""Pure structural edits of immutable mechanism graphs."""

from dataclasses import replace
from fractions import Fraction

from .her_models import build_asymmetric_bv_drive_node, build_tafel_branch_node
from .schema import Lineage, MechanismGraph, MechanismNode, Wire, frozen_items, spec_parameters, spec_with_updates
from .screen import _check_ports


def _merged_species(base, incoming):
    species = dict(base.species_map())
    for item in incoming:
        if item.name in species and species[item.name] != item:
            raise ValueError(f"Conflicting species definitions for {item.name!r}")
        species[item.name] = item
    return tuple(species.values())


def _sync_family_flags(spec, reactions):
    if spec.family != "her_surface":
        return {}
    names = {reaction.name for reaction in reactions}
    return {f"has_{name}": name in names for name in ("volmer", "heyrovsky", "tafel")}


def _child(base, nodes, wires, lineage, name, *, species, surface, params, bounds, kinetics):
    """Synchronize exact kinetic fields and graph parameters in either update direction."""
    parameters = dict(base.parameters)
    changes = dict(kinetics or {})
    params = dict(frozen_items(params))
    for key, _ in spec_parameters(base.kinetic_spec):
        if key in params:
            if key in changes and changes[key] != params[key]:
                raise ValueError(f"Conflicting kinetic and parameter updates for {key!r}")
            changes[key] = params[key]
        if key in changes:
            params[key] = changes[key]
    parameters.update(params)
    limits = dict(base.parameter_bounds)
    limits.update(frozen_items(bounds))
    if parameters.keys() != limits.keys():
        raise ValueError(f"Unpaired parameters and bounds: {sorted(parameters.keys() ^ limits.keys())}")

    reactions = (reaction for node in nodes for reaction in node.reactions)
    for flag, active in _sync_family_flags(base.kinetic_spec, reactions).items():
        if flag in changes and changes[flag] != active:
            raise ValueError(f"{flag} disagrees with the reaction nodes")
        changes[flag] = active

    spec = base.kinetic_spec
    nh3 = spec.family in ("nh3_thermal", "nh3_electro")
    if nh3:
        from .nh3_thermal_models import _constraints, site_pools
        structural = {key: changes.pop(key) for key in ("mechanism_kind", "site_pool_layout", "branch")
                      if key in changes}
        spec = replace(spec, **structural)
    spec = spec_with_updates(spec, changes)
    if nh3 and spec.family == "nh3_thermal":
        nodes = tuple(replace(n, derived_constraints=_constraints(spec)) if n.node_id == "conditions" else n
                      for n in nodes)
    graph = replace(base, name=name, nodes=nodes, wires=wires, species=species,
                    surface_species=surface, parameters=parameters, parameter_bounds=limits,
                    kinetic_spec=spec, lineage=lineage)
    if nh3:
        site_pools(graph)
    ports = _check_ports(graph)
    if not ports.passed:
        raise ValueError(ports.message)
    return graph


def addition(base: MechanismGraph, branch_node: MechanismNode, new_wires, *, new_species=(),
             new_params=(), new_bounds=(), kinetic_updates=None, name=None) -> MechanismGraph:
    """Attach a fresh branch, preserving the parent and its species order."""
    if branch_node.node_id in base.node_map():
        raise ValueError(f"Node ID already exists: {branch_node.node_id!r}")
    wires = tuple(new_wires)
    if not wires and not branch_node.reactions and not branch_node.inputs and not branch_node.outputs:
        raise ValueError("An added branch needs a port or reaction")
    incoming = tuple(new_species)
    species = _merged_species(base, incoming)
    surface = tuple(dict.fromkeys((*base.surface_species, *(s.name for s in incoming if s.phase == "surface"))))
    lineage = Lineage("addition", (base.name,), f"Added {branch_node.node_id}")
    return _child(base, (*base.nodes, branch_node), (*base.wires, *wires), lineage,
                  name or f"{base.name}+{branch_node.node_id}", species=species, surface=surface,
                  params=new_params, bounds=new_bounds, kinetics=kinetic_updates)


def _signature(ports):
    return frozen_items((p.name, (p.direction, p.quantity_kind, p.dimension, p.carrier, p.bounds, p.required))
                        for p in ports)


def _node_content(node):
    # Descriptive metadata and multiscale declarations alone do not constitute a mutation.
    return node.kind, _signature(node.inputs), _signature(node.outputs), node.reactions


def substitution(base: MechanismGraph, target_node_id: str, replacement_node: MechanismNode, *,
                 param_updates=None, kinetic_updates=None, name=None) -> MechanismGraph:
    """Replace a node while preserving its named input and output interfaces."""
    old = base.node_map().get(target_node_id)
    if old is None:
        raise ValueError(f"Unknown substitution target {target_node_id!r}")
    new_id = replacement_node.node_id
    if new_id != target_node_id and new_id in base.node_map():
        raise ValueError(f"Replacement ID already exists: {new_id!r}")
    if (_signature(old.inputs) != _signature(replacement_node.inputs)
            or _signature(old.outputs) != _signature(replacement_node.outputs)):
        raise ValueError(f"Replacement changes the port signature of {target_node_id}")
    nodes = tuple(replacement_node if n.node_id == target_node_id else n for n in base.nodes)
    wires = tuple(replace(w, source_node=new_id if w.source_node == target_node_id else w.source_node,
                          target_node=new_id if w.target_node == target_node_id else w.target_node)
                  for w in base.wires)
    lineage = Lineage("substitution", (base.name,), f"Replaced {target_node_id} with {replacement_node.label}")
    graph = _child(base, nodes, wires, lineage, name or f"{base.name}+{new_id}",
                   species=base.species, surface=base.surface_species, params=param_updates or (),
                   bounds=(), kinetics=kinetic_updates)
    if (_node_content(replacement_node) == _node_content(old)
            and graph.parameters == base.parameters and graph.kinetic_spec == base.kinetic_spec):
        raise ValueError("Substitution must change node content, parameters or kinetics")
    return graph


def crossover(parent_a: MechanismGraph, parent_b: MechanismGraph, replace_node_id_in_a: str,
              donor_node_id_in_b: str, wire_rewrites, *, drop_wires=(), kinetic_updates=None,
              name=None) -> MechanismGraph:
    """Transplant a donor step, inheriting its private reaction parameters and bounds."""
    if parent_a.name == parent_b.name:
        raise ValueError("Crossover requires distinct parent names")
    if replace_node_id_in_a not in parent_a.node_map():
        raise ValueError(f"Unknown recipient node {replace_node_id_in_a!r}")
    donor = parent_b.node_map().get(donor_node_id_in_b)
    if donor is None:
        raise ValueError(f"Unknown donor node {donor_node_id_in_b!r}")
    if donor.node_id != replace_node_id_in_a and donor.node_id in parent_a.node_map():
        raise ValueError(f"Donor ID already exists: {donor.node_id!r}")
    dropped = set(drop_wires)
    if dropped.difference(parent_a.wires):
        raise ValueError("Cannot drop a wire absent from the recipient")
    kept = tuple(n for n in parent_a.nodes if n.node_id != replace_node_id_in_a)
    wires = tuple(w for w in parent_a.wires if w not in dropped
                  and replace_node_id_in_a not in (w.source_node, w.target_node))

    # Shared active parameters retain the recipient's environment. For example,
    # a donor carrying a dormant BV parameter must not change retained Volmer kinetics.
    retained_params = {p for n in kept for r in n.reactions for p in r.param_names}
    donor_params = {p for r in donor.reactions for p in r.param_names}
    donor_values, donor_bounds = parent_b.param_map(), parent_b.bound_map()
    inherit = (donor_values.keys() - parent_a.param_map().keys()) | (donor_params - retained_params)
    if not inherit.issubset(donor_values) or not inherit.issubset(donor_bounds):
        raise ValueError("Missing donor reaction parameter or bound")
    params = {p: donor_values[p] for p in inherit}
    bounds = {p: donor_bounds[p] for p in inherit}
    # Explicit kinetic updates override the inherited defaults.
    params.update((k, v) for k, v in (kinetic_updates or {}).items() if k in params)
    lineage = Lineage("crossover", (parent_a.name, parent_b.name),
                      f"Replaced {replace_node_id_in_a} with {donor.node_id} from {parent_b.name}")
    graph = _child(parent_a, (*kept, donor), (*wires, *wire_rewrites), lineage,
                  name or f"{parent_a.name}+{parent_b.name}", species=_merged_species(parent_a, parent_b.species),
                  surface=tuple(dict.fromkeys((*parent_a.surface_species, *parent_b.surface_species))),
                  params=params, bounds=bounds, kinetics=kinetic_updates)
    # Normalize the recipient ID before comparing wiring to the transplanted node.
    old_wires = {replace(w, source_node=donor.node_id if w.source_node == replace_node_id_in_a else w.source_node,
                         target_node=donor.node_id if w.target_node == replace_node_id_in_a else w.target_node)
                 for w in parent_a.wires}
    if (_node_content(donor) == _node_content(parent_a.node_map()[replace_node_id_in_a])
            and set(graph.wires) == old_wires and graph.species == parent_a.species
            and graph.surface_species == parent_a.surface_species
            and graph.parameters == parent_a.parameters and graph.parameter_bounds == parent_a.parameter_bounds
            and graph.kinetic_spec == parent_a.kinetic_spec):
        raise ValueError("Crossover must change the mechanism")
    return graph


def _tafel_wires(branch):
    return tuple(Wire("volmer_step", p.name, branch.node_id, p.name, p.carrier) for p in branch.inputs)


def compose_vht_by_addition(vh_parent: MechanismGraph) -> MechanismGraph:
    branch = build_tafel_branch_node()
    return addition(vh_parent, branch, _tafel_wires(branch), name="VHT")


def mutate_vh_asymmetric_by_substitution(
    vh_parent: MechanismGraph, alpha_v: Fraction = Fraction(7, 20),
) -> MechanismGraph:
    old = vh_parent.node_map()["bv_drive"]
    drive = build_asymmetric_bv_drive_node(alpha_v)
    metadata = dict(old.metadata)
    metadata.update(alpha_V=str(Fraction(alpha_v)), alpha_H=str(vh_parent.kinetic_spec.alpha_H))
    # Changing a transfer coefficient retains the parent's topology and declarations.
    drive = replace(drive, label=old.label, metadata=metadata, scale_layer=old.scale_layer,
                    derived_constraints=old.derived_constraints, calibrated_params=old.calibrated_params)
    return substitution(vh_parent, "bv_drive", drive, param_updates={"alpha_V": alpha_v},
                        name="VH_Asymmetric")


def compose_vt_by_crossover(vh_parent: MechanismGraph, lt_parent: MechanismGraph) -> MechanismGraph:
    donor = lt_parent.node_map()["tafel_recombination"]
    return crossover(vh_parent, lt_parent, "heyrovsky_step", donor.node_id, _tafel_wires(donor),
                     kinetic_updates={"has_heyrovsky": False, "has_tafel": True}, name="VT")
