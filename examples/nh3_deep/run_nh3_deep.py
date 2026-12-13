"""Reproduce the isolated NH3 Phase 2 artifacts using bundled literature."""
from collections import Counter
import json
from pathlib import Path
import sys

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from examples.nh3_deep.evidence import load_observations, materialize
from formalchemgen.cert_nh3_kernel import export_certs
from formalchemgen.joint_falsification import scorecard
from formalchemgen.oed_v3 import build_protocols
from formalchemgen.sequential_oed import simulate_all

HERE = Path(__file__).resolve().parent
LEGACY = HERE.parent / "nh3_falsification"


def write(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    if not isinstance(payload, str):
        payload = json.dumps(payload, indent=2, ensure_ascii=False, allow_nan=False, sort_keys=True)+"\n"
    path.write_text(payload, encoding="utf-8")


def run(root=HERE):
    materialize(root)
    docs = load_observations(root)
    card = scorecard(docs, LEGACY)
    certs = export_certs(card, docs, LEGACY)
    results = root / "joint_results"
    write(results / "joint_falsification_scorecard.json", card)
    for name, proof in certs.items():
        write(results / "lean_kernel_certs" / name, proof)

    protocols = build_protocols()
    index = {name: name+".json" for name in protocols}
    for name, protocol in protocols.items():
        write(root / "oed_v3" / index[name], protocol)
    write(root / "oed_v3/index.json", dict(schema="oed_protocol_index@3", protocols=index))
    trajectories = simulate_all()
    for name, record in trajectories.items():
        if record["provenance"] != "in_silico_simulation":
            raise ValueError("untagged simulation")
        write(root / "in_silico_oed" / (name+".json"), record)
    return card, protocols, trajectories


if __name__ == "__main__":
    card, designs, trajectories = run()
    for name, group in card["groups"].items():
        print(name, dict(Counter(r["verdict"] for r in group["results"])))
    print("OED v3", list(designs))
    print("in_silico_simulation", {k: v["stop_reason"] for k, v in trajectories.items()})
