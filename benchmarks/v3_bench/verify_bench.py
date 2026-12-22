# SPDX-License-Identifier: Apache-2.0
"""Read-only offline benchmark verification. Run with python -B."""
from collections import Counter, defaultdict
from dataclasses import asdict, replace
from fractions import Fraction as F
from hashlib import sha256
from itertools import product
import json

if __package__:
    from . import eval_protocol as protocol
    from .build_bench import FAMILIES, HERE, SEVERITIES, canonical, vh_values
    from .independent_ref_checker import check, rational
else:
    import eval_protocol as protocol
    from build_bench import FAMILIES, HERE, SEVERITIES, canonical, vh_values
    from independent_ref_checker import check, rational

VH = "volmer_heyrovsky_tafel.json"
XU = "co2rr_pulsed_public_benchmark.json"
CMA = "thermal_meoh_public_benchmark.json"
HALLU = {s: f"chemhyp_hallubench_v0_{s}.json" for s in ("dev", "heldout")}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def load(name):
    def reject(token):
        raise ValueError(f"{name}: inexact or nonfinite token {token}")

    def unique(pairs):
        result = dict(pairs)
        require(len(pairs) == len(result), f"{name}: duplicate key")
        return result

    return json.loads((HERE / name).read_text(encoding="utf-8"), object_pairs_hook=unique,
                      parse_float=reject, parse_constant=reject)


def frozen():
    manifest = load("MANIFEST.json")
    files = manifest["files"]
    require(files.keys() == {VH, XU, CMA, *HALLU.values()}, "unexpected manifest file set")
    require(manifest["protocol"] == asdict(protocol.BUDGET), "trial budget changed")
    data = {}
    for name, meta in files.items():
        data[name] = load(name)
        digest = sha256(canonical(data[name])).hexdigest()
        require(digest == meta["sha256"], f"{name}: SHA-256 mismatch")
    print("PASS canonical SHA-256 (5/5), exact JSON and trial budget")
    return data, files


def check_hallu(data, files):
    seen_ids, seen_payloads, seen_pairs = set(), set(), set()
    for split, name in HALLU.items():
        cases = data[name]["cases"]
        require(data[name]["split"] == files[name]["split"] == split and
                data[name]["provenance_tier"] == "simulated_benchmark", name)
        require([c["id"] for c in cases] == files[name]["ids"], f"{split}: split list")
        strata, pairs, admitted = Counter(), defaultdict(list), {}
        for case in cases:
            key = case["id"]
            payload = canonical(case["candidate"])
            require(key not in seen_ids and payload not in seen_payloads, f"{key}: duplicate")
            seen_ids.add(key)
            seen_payloads.add(payload)
            result = check(case["candidate"])
            require(result == case["expected"], f"{key}: {result}")
            admitted[key] = result["accepted"]
            strata[case["family"], case["severity"], result["accepted"]] += 1
            pairs[case["pair_id"]].append(case)
        require(strata == Counter({k: 2 for k in product(FAMILIES, SEVERITIES, (True, False))}),
                f"{split}: unbalanced strata")
        require(seen_pairs.isdisjoint(pairs), "pair leakage")
        seen_pairs.update(pairs)
        for pair_id, pair in pairs.items():
            require(len(pair) == 2 and sum(admitted[x["id"]] for x in pair) == 1 and
                    len({(x["family"], x["severity"]) for x in pair}) == 1, pair_id)
        rates = protocol.classification(cases, admitted)
        require(rates == dict(FAR=0, FRR=0, recall=1), split)
        physical = sum(not c["expected"]["physical_valid"] for c in cases)
        print(f"PASS {split} {len(cases)}/60, accepted={sum(admitted.values())}, "
              f"physical failures={physical}, card blocks={len(cases)-sum(admitted.values())-physical}")
    print("PASS dev/heldout overlap: IDs=0, pairs=0, candidate payloads=0")


def check_tafel(data):
    require(data["provenance_tier"] == "simulated_benchmark", VH)
    for model in data["models"].values():
        a, b, d, e = (rational(model[k]) for k in ("k1p0", "k1m0", "k2p0", "k2m0"))
        require(min(a, b, d, e, model["f"]) > 0 and
                a*d*rational(data["equilibrium_concentration"])**2 == b*e and
                model["alpha1"] == model["alpha2"] == "1/2", "VH detailed balance")
    for pt in data["points"]:
        c, z = rational(pt["c"]), rational(pt["exp_half_f_eta"])
        require(min(c, z) > 0, pt["point_id"])
        results = {}
        for name, model in data["models"].items():
            values = vh_values(model, c, z)
            require(values["current"] > 0 and
                    pt["predictions"][name] == {k: [str(v)]*2 for k, v in values.items()},
                    pt["point_id"])
            results[name] = values
        v, h = results["volmer"], results["heyrovsky_sat"]
        left, right = v.pop("theta"), h.pop("theta")
        require(v == h and left < F(1, 2) < right and left+right == 1, "VH duality")
    for label, expected in (("current_only", 0), ("low_noise", F(289, 550)), ("high_noise", 0)):
        scenario = data["scenarios"][label]
        points = [p | {"channels": scenario["channels"]} for p in data["points"]]
        result = protocol.oed(points)
        require(result["status"] == scenario["expected_status"] and result["D"] == expected
                and bool(result["indistinguishable_groups"]) == (expected == 0), label)
        print(f"PASS VH {label}: D={result['D']} {result['status']}")
    control = data["synthetic_three_model_control"]
    greedy, robust = protocol.oed(control, greedy=True), protocol.oed(control)
    require(greedy["D"] == 0 and robust["D"] == F(3, 2) and
            not greedy["indistinguishable_groups"] and len(greedy["separable_pairs"]) == 3,
            "pairwise OED contrast")
    print(f"PASS three mechanisms: greedy D={greedy['D']}, maximin D={robust['D']}")
    return greedy, robust


def check_projection(name, data, info):
    rows, mock = data["observations"], data["offline_projection"]
    thermal = name == CMA
    card = mock["target_card"]
    target = ("co2_hydrogenation_meoh_rwgs_equilibrium" if thermal
              else "co2rr_cu_faradaic_efficiency_audit")
    require(data["doi"] == info["doi"] and card["card_id"] == target and
            data["provenance_tier"] == "literature" and mock["provenance_tier"] == "simulated_benchmark"
            and mock["advisory_only"] is True and mock["ledger_write"] is False, name)
    groups = {}
    for row in rows:
        lo, hi = map(rational, row["interval"])
        require(lo <= hi and row["provenance_tier"] == "literature" and
                groups.setdefault(row["row_group"], row["split"]) == row["split"], row["id"])
    splits = {s: [r["id"] for r in rows if r["split"] == s] for s in HALLU}
    require(splits == info["splits"] and len({r["id"] for r in rows}) == len(rows) and
            [len(s) for s in splits.values()] == [4, 2 if thermal else 3], name)
    requested = set(card["requested_outputs"])
    require(requested, f"{target}: no requested outputs")
    valid = []
    for p in mock["points"]:
        reason = None
        inputs = p["inputs"]
        require(all(p["card_inputs"][v] == inputs[k] for k, v in card["field_mapping"].items()), name)
        if p["allow_prediction"]:
            require(p["predictions"] and requested <= p["channels"].keys(),
                    f"{p['point_id']}: missing predictions or requested channels")
            for mechanism, outputs in p["predictions"].items():
                require(requested <= outputs.keys(),
                        f"{p['point_id']} {mechanism}: missing requested outputs")
        if thermal:
            bar = rational(inputs["P_bar"])
            require(rational(p["pressure_Pa"]) == 100000*bar, "bar conversion")
            if bar > card["pressure_max_bar"]:
                reason = "L2_CARD_OOD_VIOLATION"
                require(not p["predictions"] and not p["allow_prediction"], "blocked projection")
            else:
                x, ceiling = map(rational, p["mock_conversion_and_ceiling"])
                if x > ceiling:
                    reason = "L1_THERMODYNAMIC_CEILING_BREACH"
        else:
            for y in p["predictions"].values():
                lo, hi = map(rational, y["FE_C2H4"])
                require(0 <= lo <= hi <= 1, "FE bounds")
        require(p["expected_reason"] == reason, p["point_id"])
        require(p["allow_prediction"] is (reason != "L2_CARD_OOD_VIOLATION"), p["point_id"])
        if not reason:
            valid.append(p)
    result = protocol.oed(valid)
    require(result["D"] > 0 and protocol.oed(valid[:1])["D"] == 0, target)
    print(f"PASS {target}: literature={len(rows)}, simulated={len(mock['points'])}, "
          f"OED eligible={len(valid)}")


def check_protocol(cases, greedy, robust):
    def score(admitted, design, cpu_ms):
        return protocol.metrics(cases, admitted, required=(), proved=(), D=design["D"],
                                steps=1, cpu_ms=cpu_ms)

    admitted, cpu_ms = protocol.unfiltered(cases)
    base = score(admitted, greedy, cpu_ms)
    require((base.FAR, base.FRR, base.recall, base.proof_coverage) == (1, 0, 1, 0), "unfiltered")
    print(f"PASS unfiltered: FAR={base.FAR}, FRR={base.FRR}, recall={base.recall}, "
          f"cpu_ms/candidate={cpu_ms}")
    # Identical callbacks are protocol probes only. Never count them as route evaluations.
    def propose(rng, remaining, feedback):
        return [dict(draw=rng.randrange(remaining), received=feedback)]

    def validate(batch):
        return [("L1_DIMENSION_MISMATCH",)] * len(batch)

    for enabled in (True, False):
        trials = protocol.run_abc(dict.fromkeys("ABC", propose), validate, reason_feedback=enabled)
        a, b, c = (trial["history"] for trial in trials.values())
        require(a == b == c and len(a) == 3 and not a[0][0][0]["received"] and
                a[1][0][0]["received"] == (a[0][1] if enabled else ()), "feedback parity")

    reference = score({c["id"]: check(c["candidate"])["accepted"] for c in cases}, robust, cpu_ms)

    def decision(*scores):
        return protocol.decide({"control": base},
                               {r: {"control": m} for r, m in zip("ABC", scores, strict=True)})

    near = replace(reference, D=reference.D * F(99, 100))
    require(decision(base, base, base)["action"] == "stop" and
            decision(reference, base, base) == dict(action="select", route="A") and
            decision(reference, near, base)["by_task"] == {"control": ["A", "B"]},
            "pre-registered decision policy")
    print("PASS seed, feedback on/off, stop/select/tie (synthetic protocol probes only)")


def main():
    data, files = frozen()
    check_hallu(data, files)
    greedy, robust = check_tafel(data[VH])
    for name in (XU, CMA):
        check_projection(name, data[name], files[name])
    check_protocol(data[HALLU["dev"]]["cases"], greedy, robust)
    print("v3 benchmark verification passed")


if __name__ == "__main__":
    main()
