"""Deterministic mechanism diagrams using only the standard library and schema."""

from __future__ import annotations

import json
import re
from dataclasses import asdict, astuple
from pathlib import Path
from unicodedata import east_asian_width
from xml.sax.saxutils import escape

from formalchemgen.schema import (
    ELECTRIC_POTENTIAL, DiagramArtifacts, Dimension7D, MechanismGraph, MechanismNode,
    Port, ReactionStep, ScreenReport, VerificationResult,
)

__all__ = ["format_dimension", "to_json", "to_dot", "to_svg", "render_diagram"]

_COLORS = {"drive": "#dbeafe", "elementary_step": "#ccf3eb", "network": "#ffebcd"}
_SYMBOLS = {"vac": "*", "H_ads": "H*", "H_plus": "H⁺", "e_minus": "e⁻", "H2": "H₂"}


def format_dimension(dim: Dimension7D) -> str:
    """Format exact exponents in schema order, using V for electric potential."""
    if dim == ELECTRIC_POTENTIAL:
        return "V"
    terms = []
    for unit, exponent in zip(("m", "kg", "s", "A", "K", "mol", "cd"), astuple(dim)):
        if exponent:
            terms.append(unit if exponent == 1 else f"{unit}^{exponent}")
    return "·".join(terms) or "1"


def _equation(reaction: ReactionStep) -> str:
    def side(entries):
        terms = []
        for name, count in entries:
            symbol = _SYMBOLS.get(name, name)
            terms.append(symbol if count == 1 else f"{count} {symbol}")
        return " + ".join(terms) or "∅"

    arrow = " ⇌ " if reaction.reversible else " → "
    return side(reaction.reactants) + arrow + side(reaction.products)


def _dimensions(port: Port) -> dict:
    return {"dimension_text": format_dimension(port.dimension),
            "dimension_7d": [str(value) for value in astuple(port.dimension)]}


def _port_data(port: Port) -> dict:
    return {"name": port.name, "quantity_kind": port.quantity_kind,
            "carrier": port.carrier, **_dimensions(port)}


def _wire_ports(graph):
    outputs = {(n.node_id, p.name): p for n in graph.nodes for p in n.outputs}
    for wire in graph.wires:
        yield wire, outputs[wire.source_node, wire.source_port]


def to_json(graph: MechanismGraph, *, screen_report: ScreenReport | None = None,
            verification_result: VerificationResult | None = None) -> str:
    data = {
        "name": graph.name, "graph_sha256": graph.canonical_sha256(),
        "lineage": asdict(graph.lineage), "species": [asdict(s) for s in graph.species],
        "nodes": [{"node_id": n.node_id, "label": n.label, "kind": n.kind,
                   "metadata": dict(n.metadata), "inputs": [_port_data(p) for p in n.inputs],
                   "outputs": [_port_data(p) for p in n.outputs],
                   "reactions": [{"name": r.name, "equation": _equation(r)} for r in n.reactions]}
                  for n in graph.nodes],
        "wires": [{**asdict(w), "quantity_kind": p.quantity_kind, **_dimensions(p)}
                  for w, p in _wire_ports(graph)],
    }
    if screen_report is not None:
        data["screen_status"] = screen_report.status
    if verification_result is not None:
        data["verification_status"] = verification_result.status
    return json.dumps(data, ensure_ascii=False, sort_keys=True, indent=2) + "\n"


def _lineage(graph):
    lineage = graph.lineage
    label = f"Lineage: {lineage.operator}"
    if lineage.parents:
        label += "  ·  " + ", ".join(lineage.parents)
    return label


def _badges(screen_report, verification_result):
    labels = []
    if screen_report is not None:
        labels.append(f"Z3 Screen: {screen_report.status}")
    if verification_result is not None:
        labels.append(f"Lean v4.36.0 Certificate: {verification_result.status}")
    return labels


def _highlight(graph: MechanismGraph, node: MechanismNode) -> bool:
    # In the v0.1 operators the drive is substituted and the Tafel branch
    # is added or transplanted. Lineage does not carry a parent node snapshot.
    operator = graph.lineage.operator
    if operator == "substitution":
        return node.kind == "drive"
    return operator in ("addition", "crossover") and node.node_id == "tafel_recombination"


def _port_label(port):
    return f"{port.name} [{format_dimension(port.dimension)}]"


def _quoted(value):
    return json.dumps(value, ensure_ascii=False)


def _record_text(value):
    # Record labels have a second grammar inside DOT's quoted strings.
    return re.sub(r'([{}|<>])', r'\\\1', _quoted(value)[1:-1])


def to_dot(graph: MechanismGraph, *, screen_report: ScreenReport | None = None,
           verification_result: VerificationResult | None = None) -> str:
    caption = "  ·  ".join([graph.name, _lineage(graph), *_badges(screen_report, verification_result)])
    lines = ["digraph mechanism {", "  rankdir=LR;",
             f"  graph [labelloc=b, label={_quoted(caption)}];",
             '  node [shape=record, style="rounded,filled"];']
    endpoints = {}
    for node in graph.nodes:
        rows = []
        for side, ports in (("in", node.inputs), ("out", node.outputs)):
            fields = []
            for i, port in enumerate(ports):
                anchor = f"{side}{i}"
                endpoints[node.node_id, side, port.name] = f"{_quoted(node.node_id)}:{anchor}"
                fields.append(f"<{anchor}> {_record_text(_port_label(port))}")
            rows.append("{" + "|".join(fields) + "}" if fields else "")
        center = r"\n".join(map(_record_text, [node.label, *map(_equation, node.reactions)]))
        record = "|".join(field for field in (rows[0], center, rows[1]) if field)
        border = ', color="#aa5616", penwidth=3' if _highlight(graph, node) else ""
        lines.append(f'  {_quoted(node.node_id)} [label="{{{record}}}", '
                     f'fillcolor="{_COLORS[node.kind]}"{border}];')
    for wire, port in _wire_ports(graph):
        source = endpoints[wire.source_node, "out", wire.source_port]
        target = endpoints[wire.target_node, "in", wire.target_port]
        label = f"{port.quantity_kind} · {wire.carrier} [{format_dimension(port.dimension)}]"
        lines.append(f"  {source}:e -> {target}:w [label={_quoted(label)}];")
    return "\n".join([*lines, "}", ""])


def _layers(graph):
    """Peel dependency layers; break feedback cycles in stable node order."""
    remaining = {n.node_id: set() for n in graph.nodes}
    for wire in graph.wires:
        remaining[wire.target_node].add(wire.source_node)
    while remaining:
        ready = [key for key, deps in remaining.items() if not deps]
        if not ready:
            ready = [min(remaining, key=lambda key: len(remaining[key]))]
        yield ready
        for key in ready:
            del remaining[key]
        for deps in remaining.values():
            deps.difference_update(ready)


def _width(value, size):
    # Conservative monospace bounds, including double-width CJK glyphs.
    return int(sum(2 if east_asian_width(c) in ("W", "F") else 1 for c in value) * size * .68) + 2


def _text(x, y, value, size=13, anchor="start"):
    # XML 1.0 excludes some code points even inside escaped character data.
    value = re.sub(r"[^\x09\x0a\x0d\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]", "�", value)
    return f'<text x="{x}" y="{y}" font-size="{size}" text-anchor="{anchor}">{escape(value)}</text>'


def _card_size(node):
    port_width = sum(max((_width(_port_label(p), 13) for p in ports), default=0)
                     for ports in (node.inputs, node.outputs))
    width = max([180, port_width + 56, _width(node.label, 16) + 32,
                 *(_width(_equation(r), 13) + 32 for r in node.reactions)])
    header = 48 + 22 * len(node.reactions)
    height = header + 30 * max(len(node.inputs), len(node.outputs)) + 12
    return width, height, header


def to_svg(graph: MechanismGraph, *, screen_report: ScreenReport | None = None,
           verification_result: VerificationResult | None = None) -> str:
    nodes = graph.node_map()
    badges = _badges(screen_report, verification_result)
    wires = [(w, f"{w.carrier} [{format_dimension(p.dimension)}]") for w, p in _wire_ports(graph)]
    gap = max([110, *(_width(label, 12) + 48 for _, label in wires)])
    x = 32
    top = 124 if badges else 90
    bottom = top
    columns = {}
    anchors = {}
    cards = []
    for column, layer in enumerate(_layers(graph)):
        y = top
        widest = 0
        for key in layer:
            node = nodes[key]
            width, height, header = _card_size(node)
            columns[key] = column
            widest = max(widest, width)
            border = "#ad5316" if _highlight(graph, node) else "#597484"
            weight = 3 if _highlight(graph, node) else 1
            cards.append(f'<rect x="{x}" y="{y}" width="{width}" height="{height}" rx="12" '
                         f'fill="{_COLORS[node.kind]}" stroke="{border}" stroke-width="{weight}"/>')
            cards.append(_text(x + 14, y + 27, node.label, 16))
            for i, reaction in enumerate(node.reactions):
                cards.append(_text(x + 14, y + 50 + i * 22, _equation(reaction)))
            for side, ports in (("in", node.inputs), ("out", node.outputs)):
                px = x if side == "in" else x + width
                for i, port in enumerate(ports):
                    py = y + header + 30 * i + 12
                    anchors[key, side, port.name] = px, py
                    cards.append(f'<circle cx="{px}" cy="{py}" r="3.5" fill="#32576a"/>')
                    tx, align = (px + 11, "start") if side == "in" else (px - 11, "end")
                    cards.append(_text(tx, py + 4, _port_label(port), anchor=align))
            bottom = max(bottom, y + height)
            y += height + 42
        x += widest + gap

    edges, labels = [], []
    lane = bottom
    for wire, label in wires:
        sx, sy = anchors[wire.source_node, "out", wire.source_port]
        tx, ty = anchors[wire.target_node, "in", wire.target_port]
        mx = (sx + tx) / 2
        if columns[wire.target_node] == columns[wire.source_node] + 1:
            path = f"M {sx} {sy} C {mx} {sy}, {mx} {ty}, {tx} {ty}"
            my = (sy + ty) / 2
        else:
            # Skip-layer and feedback edges travel below the intervening cards.
            lane += 32
            right, left = sx + 22, tx - 22
            path = (f"M {sx} {sy} C {right} {sy}, {sx} {lane}, {right} {lane} "
                    f"L {left} {lane} C {tx} {lane}, {left} {ty}, {tx} {ty}")
            my = lane
        edges.append(f'<path d="{path}" fill="none" stroke="#527384" marker-end="url(#arrow)"/>')
        width = _width(label, 12) + 10
        labels.append(f'<rect x="{mx-width/2}" y="{my-9}" width="{width}" height="18" fill="white"/>')
        labels.append(_text(mx, my + 4, label, 12, "middle"))

    lineage = _lineage(graph)
    title = [_text(28, 32, graph.name, 22), _text(28, 58, lineage, 14)]
    badge_x = 28
    for label in badges:
        width = _width(label, 13) + 20
        title.append(f'<rect x="{badge_x}" y="70" width="{width}" height="25" rx="8" fill="#e8edf1"/>')
        title.append(_text(badge_x + 10, 87, label))
        badge_x += width + 12
    width = max(x - gap + 32, _width(graph.name, 22) + 56, _width(lineage, 14) + 56, badge_x + 16)
    height = lane + 32
    return "\n".join([
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" font-family="monospace" fill="#19394a">',
        '<defs><marker id="arrow" viewBox="0 0 8 8" refX="8" refY="4" markerWidth="8" '
        'markerHeight="8" orient="auto"><path d="M0 0 L8 4 L0 8 Z" fill="#527384"/></marker></defs>',
        '<rect width="100%" height="100%" fill="white"/>', *title, *edges, *cards, *labels, "</svg>", "",
    ])


def render_diagram(graph: MechanismGraph, *, screen_report: ScreenReport | None = None,
                   verification_result: VerificationResult | None = None,
                   output_dir: Path | str | None = None, stem: str | None = None) -> DiagramArtifacts:
    options = {"screen_report": screen_report, "verification_result": verification_result}
    artifacts = DiagramArtifacts(to_json(graph, **options), to_dot(graph, **options),
                                 to_svg(graph, **options))
    if output_dir is not None:
        name = graph.name if stem is None else stem
        if not name or name in (".", "..") or Path(name).name != name:
            raise ValueError("diagram stem must be a single filename component")
        directory = Path(output_dir)
        directory.mkdir(parents=True, exist_ok=True)
        for suffix, content in (("json", artifacts.json_text), ("dot", artifacts.dot_text),
                                ("svg", artifacts.svg_text)):
            (directory / f"{name}.{suffix}").write_text(content, encoding="utf-8")
    return artifacts
