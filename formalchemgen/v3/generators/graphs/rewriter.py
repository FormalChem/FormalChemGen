"""Disjoint union, typed gluing and replacement at an explicit graph interface."""

from .components import COMPONENTS, Edge, Graph


def _freshen(graph, reserved):
    used = set(reserved)
    names = {}
    for node, _ in graph.nodes:
        key = node
        i = 1
        while key in used:
            key = f"{node}_{i}"
            i += 1
        names[node] = key
        used.add(key)
    return graph.renamed(names), names


def parallel(left: Graph, right: Graph) -> Graph:
    right, _ = _freshen(right, dict(left.nodes))
    return Graph(left.nodes + right.nodes, left.edges + right.edges)


def sequential(left: Graph, right: Graph, pairs=None) -> Graph:
    """Glue free outputs to free inputs. Ambiguity requires explicit endpoint pairs."""
    outputs = {k: p for k, p in left.boundary().items() if p.direction == "out"}
    inputs = {k: p for k, p in right.boundary().items() if p.direction == "in"}
    if pairs is None:
        pairs = [(s, t) for s, a in outputs.items() for t, b in inputs.items()
                 if a.quantity == b.quantity]
    right, names = _freshen(right, dict(left.nodes))
    edges = []
    for src, dst in pairs:
        if src not in outputs or dst not in inputs:
            raise ValueError("expected free left output and right input")
        edges.append(Edge(*src, names[dst[0]], dst[1]))
    if not edges:
        raise ValueError("no compatible interface")
    return Graph(left.nodes + right.nodes, left.edges + right.edges + tuple(edges))


def replace_component(graph: Graph, node: str, kind: str) -> Graph:
    old = dict(graph.nodes).get(node)
    if old is None or kind not in COMPONENTS or COMPONENTS[old].ports != COMPONENTS[kind].ports:
        raise ValueError("replacement must preserve the named interface")
    return Graph(tuple((n, kind if n == node else k) for n, k in graph.nodes), graph.edges)


def crossover(host: Graph, cut, donor: Graph) -> Graph:
    """Substitute an open subgraph for an induced region, preserving its entire boundary.

    A cut includes any exposed ports of the host in that region. Reject ambiguous
    interfaces instead of pairing identical carriers by incidental node names.
    """
    cut = set(cut)
    if not cut or not cut <= dict(host.nodes).keys():
        raise ValueError("unknown or empty cut")
    outside = tuple((n, k) for n, k in host.nodes if n not in cut)
    inside = tuple((n, k) for n, k in host.nodes if n in cut)
    internal = tuple(e for e in host.edges if e.source_node in cut and e.target_node in cut)
    fragment = Graph(inside, internal)
    donor, _ = _freshen(donor, dict(outside))
    available = donor.boundary()
    redirects = {}
    for key, port in fragment.boundary().items():
        matches = [k for k, p in available.items()
                   if (p.direction, p.quantity) == (port.direction, port.quantity)]
        if len(matches) != 1:
            raise ValueError("missing or ambiguous replacement port")
        redirects[key] = matches[0]
        del available[matches[0]]
    if available:
        raise ValueError("extra replacement port")
    edges = tuple(Edge(*redirects.get(e.source, e.source), *redirects.get(e.target, e.target))
                  for e in host.edges if e not in internal)
    return Graph(outside + donor.nodes, edges + donor.edges)
