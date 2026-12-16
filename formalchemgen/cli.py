"""Command line for FormalChemGen workflows."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

from . import catalog, workflow


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError(f"{self.prog}: {message}")


def _command(commands, name, help_text, handler=None):
    parser = commands.add_parser(name, help=help_text, description=help_text, allow_abbrev=False)
    if handler is not None:
        parser.set_defaults(handler=handler)
        parser.add_argument("--json", action="store_true", help="print machine-readable JSON")
    return parser


def _output(parser):
    parser.add_argument("--out", dest="output_dir", required=True, type=Path)


def _lean(parser):
    parser.add_argument("--formalchem-root", type=Path)


def _model(parser, *, opt_in=True):
    if opt_in:
        parser.add_argument("--llm", action="store_true")
    parser.add_argument("--provider", choices=("openai", "anthropic"))
    parser.add_argument("--model")
    parser.add_argument("--base-url")
    parser.add_argument("--calls-dir", type=Path)


def _simulation(parser):
    parser.add_argument("--plan", type=Path, help="JSON plan including meshes, readouts and design_point")
    parser.add_argument("--expected", type=Path, help="JSON mapping of readout names to targets")
    parser.add_argument("--expected-source", choices=("user_supplied", "model_formula", "reference_quote"),
                        default="user_supplied")
    parser.add_argument("--allow-untrusted-code", action="store_true", help="permit generated Python execution")
    parser.add_argument("--rtol", type=float)
    parser.add_argument("--mesh-rtol", type=float)
    parser.add_argument("--timeout", dest="timeout_s", type=float, default=120)


def _catalog(catalog_path=None, domain=None, morphism_id=None):
    items = catalog.load_yaml(catalog_path) if catalog_path else catalog.load_default_catalog()
    if morphism_id is not None:
        return dict(ok=True, morphism=items.get(morphism_id).to_canonical_dict())
    rows = items.by_domain(domain) if domain is not None else items.all_morphisms()
    return dict(ok=True, morphisms=[dict(morphism_id=m.morphism_id, domain_tag=m.domain_tag, label=m.label)
                                    for m in rows])


def _node_ids(text):
    names = [name.strip() for name in text.split(",")]
    if not all(names):
        raise argparse.ArgumentTypeError("expected comma-separated node IDs")
    return names


def _parser():
    parser = _Parser(prog="formalchemgen", description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(required=True)
    _lean(_command(commands, "doctor", "Check Lean, Chemlib and numerical dependencies", workflow.doctor))
    sub = _command(commands, "catalog", "Inspect catalog morphisms").add_subparsers(required=True)
    for name in ("list", "show"):
        p = _command(sub, name, "List morphisms" if name == "list" else "Inspect one morphism", _catalog)
        p.add_argument("--catalog", dest="catalog_path", type=Path)
        if name == "show":
            p.add_argument("morphism_id")
        else:
            p.add_argument("--domain")

    p = _command(commands, "discover", "Explore a frontier of seed morphisms", workflow.run_discovery_workflow)
    p.add_argument("--seed", dest="seed_morphisms", required=True, action="append")
    p.add_argument("--domain")
    p.add_argument("--goal", metavar="TEXT", help="discovery goal for the LLM proposer")
    p.add_argument("--objective", dest="objectives", action="append", default=[], metavar="SPEC",
                   help="repeat for multiple objectives, e.g. uptake:maximize or complexity:minimize")
    p.add_argument("--point", dest="operating_point", metavar="JSON_OR_FILE", help="operating point in SI units")
    p.add_argument("--rounds", type=int, default=4)
    p.add_argument("--max-candidates", type=int, default=64)
    p.add_argument("--max-lean-compiles", type=int, default=32)
    p.add_argument("--publish-prefix", default="discovered")
    _model(p)

    c = _command(commands, "compose", "Compose and verify a system from papers", workflow.run_compose_workflow)
    c.add_argument("--papers", nargs="+", required=True, type=Path)
    c.add_argument("--goal", required=True)
    c.add_argument("--rounds", type=int, default=3)
    c.add_argument("--name", "--publish-name", dest="registry_name")
    c.add_argument("--simulate", action="store_true")
    _model(c, opt_in=False)
    _simulation(c)

    m = _command(commands, "mutate", "Mutate verified registry entries", workflow.run_mutate_workflow)
    m.add_argument("--parents", nargs="+", required=True)
    m.add_argument("--op", required=True, choices=("addition", "substitution", "crossover", "subgraph_crossover"))
    m.add_argument("--morphism")
    m.add_argument("--node")
    m.add_argument("--donor-node")
    for flag in ("--nodes", "--donor-nodes"):
        m.add_argument(flag, action="extend", type=_node_ids, default=[], metavar="ID[,ID...]",
                       help="connected node IDs, comma-separated or repeated")
    for side in ("entry", "exit"):
        m.add_argument(f"--{side}-wire", dest=f"{side}_wires", action="append", default=[],
                       help="explicit boundary wire 'SRC:OUT->DST:IN' using original node IDs")
    m.add_argument("--wire", dest="wires", action="append", default=[], help="quote 'SRC:OUT->DST:IN', e.g. '$new:x->b:y'")
    m.add_argument("--simulate", action="store_true")
    m.add_argument("--allow-untrusted-code", action="store_true", help="request generated Python for simulation")
    m.add_argument("--publish-name")
    for cmd in (p, c, m):
        _output(cmd)
        _lean(cmd)
        cmd.add_argument("--catalog", type=Path)
        cmd.add_argument("--registry", dest="registry_root", type=Path, required=cmd is m)
        cmd.add_argument("--overwrite-registry", action="store_true", help="replace existing registry entries")
        cmd.add_argument("--skip-certificates", action="store_true")

    sim = _command(commands, "simulate", "Compare simulation and reference values", workflow.run_simulate_workflow)
    _simulation(sim)
    _model(sim)
    for cmd in (c, m, sim):
        cmd.add_argument("--allow-process-only", action="store_true",
                         help="allow generated Python without an OS sandbox (untrusted, cannot publish)")
    draw = _command(commands, "draw", "Render SVG, DOT and JSON diagrams", workflow.run_draw_workflow)
    for cmd in (sim, draw):
        _output(cmd)
        cmd.add_argument("--system", dest="system_path", type=Path, required=True)

    sub = _command(commands, "registry", "Manage stored compositions").add_subparsers(required=True)
    for name, help_text in (("list", "List entries"), ("publish", "Publish a system and certificate"),
                            ("replay", "Recompile a certificate"), ("export-lab", "Export a Lab sidecar")):
        cmd = _command(sub, name, help_text, workflow.run_registry_workflow)
        cmd.set_defaults(action=name)
        cmd.add_argument("--registry", dest="registry_root", type=Path, required=True)
        if name != "list":
            cmd.add_argument("--name", required=True)
        if name in ("publish", "replay"):
            _lean(cmd)
        if name == "publish":
            cmd.add_argument("--system", dest="system_path", required=True, type=Path)
            cmd.add_argument("--cert-dir", type=Path)
            cmd.add_argument("--bundle", type=Path)
            cmd.add_argument("--allow-unverified", action="store_true")
            cmd.add_argument("--overwrite", action="store_true")
        if name == "export-lab":
            cmd.add_argument("--out", dest="output_path", type=Path, required=True)
    return parser


def _display(result):
    if "checks" in result and "simulators" in result:
        for check in result["checks"]:
            status = "ok" if check["ok"] else "missing" if check["required"] else "optional"
            print(f"{check['name']:14} {status:9} {check['detail']}")
    elif "morphisms" in result:
        for row in result["morphisms"]:
            print(f"{row['morphism_id']:34} {row['domain_tag']:32} {row['label']}")
    elif "pareto_front" in result:
        print(f"{result['total_proposed']} proposed, {result['evaluated_count']} evaluated, "
              f"{len(result['pareto_front'])} on the Pareto front ({result['stop_reason']})")
        print(result["summary_path"])
        for path in result["published"]:
            print(path)
    else:
        print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    machine = "--json" in args
    try:
        options = vars(_parser().parse_args(args))
        options.pop("json")
        handler = options.pop("handler")
        result = handler(**options)
        ok = result["ok"]
        if not ok and not result.get("error"):
            result["error"] = (result.get("stop_reason") or result.get("status")
                               or "; ".join(result.get("diagnostics", [])) or "required checks failed")
        if machine:
            print(json.dumps(result, ensure_ascii=False, allow_nan=False))
        else:
            _display(result)
        return 0 if ok else 1
    except Exception as exc:
        if machine:
            print(json.dumps(dict(ok=False, error=str(exc))))
        else:
            print(f"formalchemgen: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
