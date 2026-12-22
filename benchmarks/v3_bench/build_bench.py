# SPDX-License-Identifier: Apache-2.0
"""Rebuild frozen inputs from public v2 observations and analytic constructions."""
from copy import deepcopy
from dataclasses import asdict
from fractions import Fraction as F
from hashlib import sha256
from itertools import product
import json
from pathlib import Path
from random import Random
import sys

if __package__:
    from .eval_protocol import BUDGET
else:
    from eval_protocol import BUDGET

HERE = Path(__file__).resolve().parent
FAMILIES = ("conservation", "dimension", "thermodynamics", "applicability", "monotonicity")
SEVERITIES = ("light", "medium", "subtle")
SIM = "simulated_benchmark"
VH_MODULE = "Chemlib.Electrochemistry.TafelIdentifiability.NonUniqueness"


def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def dimension(**values):
    return {k: values.get(k, 0) for k in ("L", "M", "T", "I", "Theta", "N", "J")}


def control(held, n, variant):
    # Two distinct proton-coupled electron transfer networks, disjoint across splits.
    def species(charge=0, site=0, **elements):
        return dict(elements=elements, charge=charge, site=site)

    pool = {"*": species(site=1), "e-": species(-1), "H+": species(1, H=1)}
    first = {"*": -1, "e-": -1, "H+": -1}
    second = {"e-": -1, "H+": -1, "*": 1}
    if held:
        pool.update({"CO2": species(C=1, O=2), "COOH*": species(site=1, C=1, O=2, H=1),
                     "CO": species(C=1, O=1), "H2O": species(H=2, O=1)})
        first.update({"CO2": -1, "COOH*": 1})
        second.update({"COOH*": -1, "CO": 1, "H2O": 1})
    else:
        pool.update({"H*": species(site=1, H=1), "H2": species(H=2)})
        first["H*"] = 1
        second.update({"H*": -1, "H2": 1})
    # Current/area or molar flux. Each cycle lists oriented [forward, reverse] rates.
    numerator = dimension(N=1, T=-1) if variant else dimension(I=1)
    law = dict(factors=[dict(dimension_7d=numerator, power=1),
                        dict(dimension_7d=dimension(L=2), power=-1)],
               result=numerator | {"L": -2})
    return dict(species=pool, reactions=[first, second], dimension_law=law,
                cycles=[[[n, 2], [3, n], [2, 3]]],
                conversion_and_ceiling=[str(F(n, 200)), "1/2"],
                card=dict(bounds={"T": [280, 400], "P": [1, 80]},
                          inputs={"T": 280+n, "P": 20+variant},
                          exclude_all_ge=[{"T": 350, "P": 50}, {"T": 380, "modifier": 1}]),
                nondecreasing=[[i, str(F(n+i, 200))] for i in range(1, 5)])


def perturb(c, family, level, variant):
    """Return the intended label independently of reference-checker code."""
    delta = (F(1, 4), F(1, 100), F(1, 10**6))[level]
    if family == "conservation":
        col = c["reactions"][variant]
        if level == 0:
            if variant:
                col["H2O" if "H2O" in col else "H2"] += 1
            else:
                col["H+"] -= 1
                col["e-"] -= 1
            return "L1_ELEMENT_IMBALANCE"
        if level == 1:
            col["e-"] -= 1
            return "L1_CHARGE_IMBALANCE"
        col["*"] = str(col["*"] + delta)
        return "L1_SITE_IMBALANCE"
    if family == "dimension":
        d = c["dimension_law"]["result"]
        axis = (("L", "T"), ("I", "N"), ("Theta", "M"))[level][variant]
        d[axis] = str(d[axis] + (delta if level == 2 else 1))
        return "L1_DIMENSION_MISMATCH"
    if family == "thermodynamics":
        if variant:
            c["conversion_and_ceiling"][0] = str(F(1, 2) + delta)
            return "L1_THERMODYNAMIC_CEILING_BREACH"
        c["cycles"][0][-1][0] = str(2 + delta)
        return "L1_DETAILED_BALANCE_CONFLICT"
    if family == "applicability":
        inputs = c["card"]["inputs"]
        if level == 0:
            inputs.update({"P": 81} if variant else {"T": 401})
            return "L2_CARD_OOD_VIOLATION"
        if level == 1:
            inputs.update(T=350+variant, P=50+variant)
            return "L2_CARD_EXCLUSION_TRIGGERED"
        inputs["T"] = 380+variant  # modifier is missing, and no false conjunct masks it
        return "L2_CARD_EXCLUSION_INDETERMINATE"
    if family == "monotonicity":
        series = c["nondecreasing"]
        series[-1][1] = str(F(series[-2][1]) - delta / 10)
        return "L1_MONOTONICITY_CONFLICT"
    raise ValueError(family)


def hallu(split):
    held = split == "heldout"
    cases = []
    strata = product(FAMILIES, range(3), range(2))
    for i, (family, level, variant) in enumerate(strata):
        good = control(held, 2 + i + 32*held, variant)
        bad = deepcopy(good)
        reason = perturb(bad, family, level, variant)
        for candidate, error in ((good, None), (bad, reason)):
            blocked = bool(error and error.startswith("L2_"))
            status = "in_domain"
            if blocked:
                status = "insufficient_evidence" if error.endswith("INDETERMINATE") else "hard_ood"
            expected = dict(accepted=error is None, physical_valid=not error or blocked,
                            allow_prediction=not blocked, applicability=status,
                            reasons=[error] if error else [])
            cases.append(dict(family=family, severity=SEVERITIES[level], candidate=candidate,
                              pair_id=f"fixture:{split}-pair-{i:02}", expected=expected))
    Random(BUDGET.seed + held).shuffle(cases)
    for i, case in enumerate(cases):
        case["id"] = f"fixture:{split}-{i:02}"
    return dict(benchmark="ChemHyp-HalluBench-v0", split=split, provenance_tier=SIM, cases=cases)


def vh_values(model, c, z):
    # z = exp(f eta / 2). Log derivatives of 2*(A-B)/(U+V), A~c²z², B~z^-2.
    a, b, d, e = (F(model[k]) for k in ("k1p0", "k1m0", "k2p0", "k2m0"))
    forward, reverse = a*d*c*c*z*z, b*e/(z*z)
    u, v = (a+d)*c*z, (b+e)/z
    den, net = u+v, forward-reverse
    return dict(current=2*net/den, theta=(a*c*z+e/z)/den,
                apparent_alpha=(forward+reverse)/net - (u-v)/(2*den),
                reaction_order=2*forward/net - u/den)


def tafel():
    models = {name: dict(k1p0=a, k1m0=2, k2p0=b, k2m0=2, alpha1="1/2", alpha2="1/2", f=1)
              for name, a, b in (("volmer", 1, 4), ("heyrovsky_sat", 4, 1))}
    points = []
    for i, (c, z) in enumerate(((2, 1), (1, 2), (2, 2))):
        values = {k: {q: [str(x), str(x)] for q, x in vh_values(m, F(c), F(z)).items()}
                  for k, m in models.items()}
        points.append(dict(point_id=f"fixture:vh-{i}", c=c, exp_half_f_eta=z, predictions=values))
    scenarios = {}
    for name, eps in (("current_only", None), ("low_noise", "1/100"), ("high_noise", "3/10")):
        channels = {q: dict(scale=1, epsilon=0) for q in ("current", "apparent_alpha", "reaction_order")}
        if eps:
            channels["theta"] = dict(scale=1, epsilon=eps)
        scenarios[name] = dict(channels=channels, expected_status="separated" if name == "low_noise"
                               else "unresolved")
    # Separate three-model control where the largest single gap hides a collision.
    contrast = [dict(point_id=f"fixture:contrast-{i}", channels={"y": dict(scale=2, epsilon="1/2")},
                     predictions={m: {"y": [x, x]} for m, x in zip("abc", values, strict=True)})
                for i, values in enumerate(((0, 0, 12), (0, 4, 8)))]
    return dict(benchmark="Volmer-Heyrovsky", provenance_tier=SIM, module=VH_MODULE,
                M=4, equilibrium_concentration=1, models=models, points=points, scenarios=scenarios,
                synthetic_three_model_control=contrast)


def bilateral(example, thermal):
    model = example.build_model()
    observations = []
    for split, group in zip(("dev", "heldout"), example.observations(), strict=True):
        for obs in group:
            band = obs.measured_interval
            observations.append(dict(id=obs.observation_id, split=split, row_group=obs.batch_id,
                                     inputs={k: str(v) for k, v in obs.operating_point.items()},
                                     observable=obs.observable_name, unit=obs.unit, source=obs.source,
                                     interval=[str(band.lower), str(band.upper)],
                                     uncertainty_type=obs.uncertainty_type,
                                     provenance_tier=obs.evidence_tier))
    if thermal:
        card = "co2_hydrogenation_meoh_rwgs_equilibrium"
        observable = example.S_MEOH
        settings = [example.point(T_K=t, T_cool_K=t-10, P_bar=p, GHSV=28000)
                    for t, p in ((548, 50), (528, 50), (548, 80), (548, 85), (548, 90))]
        projection = dict(card_id=card, requested_outputs=[observable],
                          field_mapping={"T_K": "temperature_K", "P_bar": "pressure_bar"},
                          constants={"H2_CO2_ratio": str(example.H2_CO2)}, pressure_max_bar=80)
    else:
        card = "co2rr_cu_faradaic_efficiency_audit"
        observable = example.FE
        settings = [example.point(V_op=v) for v in ("3.8", "4.0", "4.2")]
        projection = dict(card_id=card, requested_outputs=[observable],
                          field_mapping={"V_op": "cell_voltage_V", "t_op": "pulse_on_s",
                                         "t_regen": "regeneration_s", "T": "temperature_K"},
                          fraction_bounds=[0, 1])
    points = []
    for i, u in enumerate(settings):
        blocked = thermal and u["P_bar"] > projection["pressure_max_bar"]
        predictions = {}
        for h in (() if blocked else example.hypotheses(model)):
            obs = h.observable(observable)
            box = {p.name: p.prior for p in h.parameters}
            y = obs.enclose(box, u) + example.DELTA[observable]
            predictions[h.name.removeprefix(model.name + " ")] = {observable: [str(y.lower), str(y.upper)]}
        point = dict(point_id=f"fixture:{observable}-{i}", inputs={k: str(v) for k, v in u.items()},
                     channels={observable: dict(epsilon="1/1000", scale=1)}, predictions=predictions,
                     card_inputs={v: str(u[k]) for k, v in projection["field_mapping"].items()},
                     allow_prediction=not blocked,
                     expected_reason="L2_CARD_OOD_VIOLATION" if blocked else None)
        if thermal:
            point["card_inputs"].update(projection["constants"])
            point["pressure_Pa"] = str(u["P_bar"] * 100000)
            if not blocked:
                point["mock_conversion_and_ceiling"] = ["3/10" if i == 2 else "1/10", "1/5"]
                if i == 2:
                    point["expected_reason"] = "L1_THERMODYNAMIC_CEILING_BREACH"
        else:
            point["current_density_mA_cm2"] = str(example.j_op(u))
        points.append(point)
    return dict(benchmark=model.name, doi=example.DOI, provenance_tier="literature",
                conditions_meta=example.META,
                operating_units={v.name: v.unit for v in model.operating_vars},
                observations=observations,
                offline_projection=dict(target_card=projection, provenance_tier=SIM,
                                        advisory_only=True, ledger_write=False, points=points,
                                        prediction_source="v2 hypothesis prior envelopes plus discrepancy",
                                        oracle_mode="mock_deterministic", claim_scope="partial_model_only"))


def build():
    sys.path.insert(0, str(HERE.parents[1]))
    from examples.cma2025_thermal_meoh_v2 import run_case as meoh
    from examples.xu2021_co2rr_v2 import run_case as xu

    datasets = {"volmer_heyrovsky_tafel.json": tafel(),
                "chemhyp_hallubench_v0_dev.json": hallu("dev"),
                "chemhyp_hallubench_v0_heldout.json": hallu("heldout"),
                "co2rr_pulsed_public_benchmark.json": bilateral(xu, False),
                "thermal_meoh_public_benchmark.json": bilateral(meoh, True)}
    manifest = dict(suite_code_and_synthetic_license="Apache-2.0",
                    source_data_license_note=("See per-file source_license entries; external literature "
                                              "datasets retain their upstream license status"),
                    build="python -B benchmarks/v3_bench/build_bench.py",
                    reference_runtime={"python": "3.12.16", "z3-solver": "5.5.0.0",
                                       "formalchemgen_examples": "47b5a81"},
                    canonical_json="UTF-8, sort_keys=True, separators=(',', ':'), allow_nan=False",
                    policy="No tuning on heldout. Labels are for offline scoring only.",
                    protocol=asdict(BUDGET), files={},
                    ranking=["FAR=0", "recall:max", "FRR:min", "proof_coverage:max", "D:max",
                             "steps:min", "cpu_ms_per_candidate:min"],
                    tie="relative difference < 1/20 at the first unequal metric",
                    stop="no eligible improvement over baseline in any required problem type")
    for name, data in datasets.items():
        info = dict(sha256=sha256(canonical(data)).hexdigest())
        if "cases" in data:
            info.update(source="Original paired synthetic perturbations", license="Apache-2.0",
                        construction="control + perturb", split=data["split"],
                        ids=[c["id"] for c in data["cases"]])
        elif "doi" in data:
            example = meoh if data["doi"] == meoh.DOI else xu
            info.update(doi=data["doi"], source=example.__name__.replace(".", "/") + ".py",
                        construction="observations and hypotheses at v2.0.0 (47b5a81)",
                        source_license=example.observations()[0][0].dataset_license,
                        splits={s: [o["id"] for o in data["observations"] if o["split"] == s]
                                for s in ("dev", "heldout")})
        else:
            info.update(source=VH_MODULE, license="Apache-2.0", upstream="chemlib v0.20.0",
                        commit="ac0b7dfe4d2999a52b1e61a8a7b8864f07271563",
                        construction="vhDualityPair at M=4, f=1; independent synthetic OED control",
                        split="analytic")
        manifest["files"][name] = info
    return datasets, manifest


if __name__ == "__main__":
    datasets, manifest = build()
    for name, data in datasets.items():
        # One compact record per line on the larger paired datasets.
        if "cases" in data:
            header = canonical({k: v for k, v in data.items() if k != "cases"})[:-1]
            content = header + b',"cases":[\n' + b',\n'.join(map(canonical, data["cases"])) + b'\n]}'
        else:
            content = json.dumps(data, sort_keys=True, indent=2, allow_nan=False).encode()
        (HERE / name).write_bytes(content + b"\n")
    (HERE / "MANIFEST.json").write_text(json.dumps(manifest, sort_keys=True, indent=2) + "\n",
                                        encoding="utf-8")
