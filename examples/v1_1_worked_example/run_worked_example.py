"""Replay a verified transport study offline or use --llm for online extraction."""
import argparse
import json
from pathlib import Path

import formalchemgen as fcg

PAPER = Path(__file__).with_name("sample_transport_paper.txt")
GOAL = (
    "Model membrane and sphere uptake. Quote the finite-rate benchmark and its normalized inputs. "
    "Use nodes fluid=stokes_einstein, film=membrane_conductance, sink and junction=series_uptake. "
    "Connect fluid diffusivity to both branches and their conductances to junction film and particle. "
    "Try sink=smoluchowski first. If the numerical feedback rejects perfect capture, "
    "replace sink with collins_kimball for finite reactivity. Leave parameter_values empty."
)
EXPECTED = dict(interface=3, uptake=6)


class TransportReplay:
    """Deterministic extraction fixture. Change the sink only in response to a mismatch."""
    def complete(self, system_prompt, user_prompt):
        request = json.loads(user_prompt)
        if request["stage"] == "reference":
            source_id, excerpt = next(iter(request["sources"].items()))
            lines = [line for line in excerpt.splitlines() if line.endswith(".")]
            evidence = {f"e{i}": dict(basis="printed", source_id=source_id, page=1, quote=line)
                        for i, line in enumerate(lines)}
            rows = [dict(id=f"r{i}", content=line, evidence=[f"e{i}"]) for i, line in enumerate(lines)]
            return json.dumps(dict(evidence=evidence, relations=rows[:-2], conditions=rows[-2:-1], scales=rows[-1:]))
        feedback = request.get("feedback", {})
        finite = feedback.get("reason") == "numerical_mismatch" and feedback.get("target_stage") == "composition"
        nodes = dict(fluid="stokes_einstein", film="membrane_conductance", junction="series_uptake",
                     sink="collins_kimball" if finite else "smoluchowski")
        wires = [["fluid", "diffusivity", "film", "diffusivity"],
                 ["fluid", "diffusivity", "sink", "diffusivity"],
                 ["film", "conductance", "junction", "film"],
                 ["sink", "conductance", "junction", "particle"]]
        return json.dumps(dict(name="transport", domain_tag="cross_domain", nodes=nodes, wires=wires))


def run(output_dir, formalchem_root=None, llm=False):
    root = Path(output_dir)
    registry = root / "registry"
    options = dict(formalchem_root=formalchem_root, registry_root=registry)
    result = fcg.run_compose_workflow(
        [PAPER], GOAL, root / "study", client=None if llm else TransportReplay(),
        simulate=True, expected=EXPECTED, expected_source="reference_quote",
        rounds=3, registry_name="finite", **options)
    if not result["ok"]:
        raise ValueError(f"{result['stop_reason']} {result['composition']['diagnostics']}")
    parent, _ = fcg.load_registry_entry(registry, "finite")
    if dict(parent.nodes)["sink"].morphism_id != "collins_kimball":
        raise ValueError("expected a finite-rate particle before substitution")
    mutation = fcg.run_mutate_workflow(
        parents=["finite"], op="substitution", node="sink", morphism="smoluchowski",
        output_dir=root / "mutation", publish_name="perfect", **options)
    if not mutation["ok"]:
        raise ValueError(mutation)
    audit = fcg.run_registry_workflow("replay", name="perfect", **options)
    if not audit["ok"]:
        raise ValueError(audit)
    sidecar = root / "system_ref.json"
    fcg.run_registry_workflow("export-lab", registry, name="perfect", output_path=sidecar)
    fcg.validate_lab_contract(json.loads(sidecar.read_text(encoding="utf-8")))
    svg = fcg.run_draw_workflow(mutation["system_path"], root)["diagrams"]["svg"]
    return dict(ok=True, mode="online" if llm else "offline", rounds=result["rounds_used"],
                outcomes=[a["outcome"] for a in result["actions"]], evidence=result["composition"]["audit_passed"],
                certificate=result["composition"]["cert_status"], simulation=result["simulation"]["status"],
                registry=str(registry), mutation=mutation["cert_status"], replay=audit["status"],
                verified_theorems=audit["verified_theorems"], sidecar=str(sidecar), svg=svg)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True, help="use a fresh directory for each run")
    parser.add_argument("--formalchem-root", type=Path)
    parser.add_argument("--llm", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    try:
        result = run(args.output_dir, args.formalchem_root, args.llm)
    except Exception as exc:
        result = dict(ok=False, error=str(exc))
    print(json.dumps(result, indent=None if args.json else 2))
    return int(not result["ok"])


if __name__ == "__main__":
    raise SystemExit(main())
