# SPDX-License-Identifier: Apache-2.0
"""Offline Gen/Lab exchange on two public projections. No instrument or custody claims."""

import argparse
import ast
from dataclasses import dataclass, replace
from fractions import Fraction
from hashlib import sha256
from itertools import product
import json
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory

from examples.cma2025_thermal_meoh_v2 import run_case as thermal
from examples.xu2021_co2rr_v2 import run_case as pulse
from formalchemgen.intervals import RatInterval
from formalchemgen.lab_bridge import export_system_ref_v2, lab_canonical_sha256 as anchor
from formalchemgen.model import MechanisticModel
from formalchemgen.v3 import lab_sync
from formalchemgen.v3.contracts import (
    MechanismCandidate, canonical_json, canonical_sha256, decode_rat, encode_rat, seal, strict_loads,
)
from formalchemgen.v3.contracts.verdict import L1, L2, L3, L4
from formalchemgen.v3.design import recommend_oed
from formalchemgen.v3.lean.catalog import ELEMENT_BALANCED
from formalchemgen.v3.lean.obligations import verify_obligations
from formalchemgen.v3.validators import MockDeterministicOracle, verify_candidate

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
NOW = "2026-12-22T00:00:00Z"
SIM = "simulated_benchmark"
CELL = "electrochem_cell"
BED = "reactor_thermal"
KINDS = ("standard_uncertainty", "hard_bound")
CASES = {CELL: ("co2rr_pulsed", pulse), BED: ("thermal_meoh", thermal)}


def rat(value):
    return encode_rat(Fraction(value))


def bounds(lo, hi):
    return dict(lower=rat(lo), upper=rat(hi))


@dataclass
class Lab:
    root: Path
    work: Path

    def save(self, name, data):
        path = self.work / (name + ".json")
        path.write_text(json.dumps(data, sort_keys=True, allow_nan=False), encoding="utf-8")
        return path

    def call(self, command, *args, reject=False):
        proc = subprocess.run(
            [self.root / ".venv/bin/python", "-B", "-m", "formalchemlab", command, *args, "--json"],
            cwd=self.work, env=dict(os.environ, PYTHONPATH=str(self.root / "src")),
            text=True, capture_output=True)
        if reject:
            assert proc.returncode == 1 and not proc.stdout, (command, proc.returncode)
            assert strict_loads(proc.stderr)["error"] == "test fixture rejected", proc.stderr
            return
        assert proc.returncode == 0, (command, proc.stderr)
        return strict_loads(proc.stdout)

    def fixture(self, command, *args, clock=False):
        # Test the production path without any clock override that could mask fixture rejection.
        self.call(command, *args, reject=True)
        timed = ("--verified-at", NOW) if clock else ()
        return self.call(command, *args, "--allow-test-fixtures", *timed)

    def validate(self, name, record):
        result = self.call("validate", self.save(name, record))
        assert result["status"] == "valid" and result["schema"] == record["schema"]
        assert result["sha256"] == anchor(record)
        return result["sha256"]


# Public files contain compact card projections. Expand only the selected grid point.
def binding(unit):
    quantity, scale, dims = {
        "K": ("temperature", 1, dict(Theta=1)),
        "V": ("voltage", 1, dict(M=1, L=2, T=-3, I=-1)),
        "s": ("time", 1, dict(T=1)),
        "bar": ("pressure", 100000, dict(M=1, L=-1, T=-2)),
        "cm3/g_cat/h": ("specific_volume_flow", "1/3600000", dict(L=3, M=-1, T=-1)),
        "1": ("fraction", 1, {}),
    }[unit]
    return dict(physical_quantity=quantity, unit=unit, to_si_scale=rat(scale), to_si_offset=rat(0),
                dimension_7d={k: rat(dims.get(k, 0)) for k in ("M", "L", "T", "I", "Theta", "N", "J")})


def card_for(target, point, units, commit, domain):
    def port(name, unit, **extra):
        return dict(name=name, canonical_role=name, unit_binding=binding(unit), value_type="number",
                    required=True, sign_convention="positive", reference_baseline=None, default_value=None,
                    **extra)

    inputs = [port(name, units[name]) for name in point["card_inputs"]]
    q, = target["requested_outputs"]
    outputs = [port(q, "1", observable_scale=rat(point["channels"][q]["scale"]))]
    values = {k: rat(v) for k, v in point["card_inputs"].items()}
    continuous = {name: dict(unit_binding=binding(units[name]), required=True, strictly_positive=True,
                             boundary_margin_rel=rat(0), point_rtol=rat(0), zero_atol=rat(0), segments=[],
                             discrete_points=[dict(value=value, note=point["point_id"])])
                  for name, value in values.items()}
    return seal(dict(
        schema="domain_model_card@1", producer_commit_sha=commit, card_id=target["card_id"],
        version="1.0.0", card_ref=target["card_id"] + "@1.0.0",
        system_type=dict(domain=domain, subdomain="public_projection", scale="system",
                         card_kind="surrogate_model", execution_paradigm="static_map", cost_tier="instant_cpu"),
        ports=dict(inputs=inputs, outputs=outputs), parameter_states={"nominal": "given"},
        validity_domain=dict(out_of_domain_policy="insufficient_evidence", coverage_mode="discrete_grid",
                             continuous_bounds=continuous, categorical_domains={}, set_domains={},
                             baseline_anchor=values, linear_constraints=[], exclusion_rules=[]),
        calibration_and_uncertainty=dict(discrepancy_delta={}, uq_method="rounding_only",
            assertions_summary=dict(passed=0, failed=0, partial=0, exempt=0, not_run=1,
                                    physics_status="not_run", hypothesis_dependent=True)),
        known_failure_domains=[], source_provenance=dict(
            producer_commit_sha=commit, producer_system="public_projection", upstream_schema_version="1",
            source_commit_or_digest=canonical_sha256([target, point]), exported_at_utc=NOW)))


def network(model):
    return dict(species=[dict(name=s.name, composition=dict(s.composition), charge=s.charge,
                              sites=s.sites, phase="unspecified") for s in model.species],
                reactions=[dict(name=r.name, reactants=dict(r.reactants), products=dict(r.products),
                                reversible=False) for r in model.reactions])


@dataclass(frozen=True)
class BalanceProof:
    """The subset of an audited v3 manifest consumed by the @2 system exporter."""
    system_sha256: str
    module_prefix: str
    required_theorems: tuple
    cert_status: str


def verify_point(lab, args, case, model, nominal):
    point, target, q = case.point, case.target, case.quantity
    names = target["field_mapping"]
    inputs = {names.get(k, k): v for k, v in point["inputs"].items()} | target.get("constants", {})
    assert all(inputs[k] == v for k, v in point["card_inputs"].items())
    units = {names.get(v.name, v.name): v.unit for v in model.operating_vars}
    units.update({k: "1" for k in target.get("constants", {})})
    card = card_for(target, point, units, case.commit, case.domain)
    delta = case.delta
    envelope = nominal + delta
    candidate = MechanismCandidate.build(
        producer_commit_sha=case.commit, domain_tag=model.domain_tag, hypothesis_id=point["point_id"],
        parent_system_ref_id="fcg:" + model.canonical_sha256(), proposer="human_authored",
        target_model_cards=[dict(card_ref=card["card_ref"], card_sha256=card["card_sha256"],
                                 role="forward_oracle")], stoichiometry=network(model),
        operating_vars=[dict(name=k, bounds=bounds(x, x), unit_binding=binding(units[k]))
                        for k, x in inputs.items()],
        linear_constraints=[dict(constraint_id=c.constraint_id, is_barrier=c.is_barrier,
                                 terms=[[names.get(k, k), rat(w)] for k, w in c.terms],
                                 rhs=rat(c.rhs), description=c.constraint_id) for c in model.linear_constraints],
        parameters=[dict(name="nominal", unit_binding=binding("1"), basis="assumed",
                         prior=bounds(nominal.lower, nominal.upper), provenance=point["point_id"])],
        observables=[dict(name=q, equation="nominal", unit_binding=binding("1"), monotonic_signs={"nominal": 1},
                          discrepancy_delta=bounds(delta.lower, delta.upper))],
        formal_envelopes={q: bounds(envelope.lower, envelope.upper)}, safety_specs=[],
        proof_obligations=[dict(obligation_id="balance", module_path=ELEMENT_BALANCED.module_path,
                                declaration=ELEMENT_BALANCED.declaration, premise_bindings={})],
        unresolved_assumptions=dict(default_fallbacks=[], dropped_declarations=[],
                                    literature_conditions=[], unmodeled_gaps=[]))
    oracle = MockDeterministicOracle(card, {q: (nominal.lower + nominal.upper) / 2})
    verdict, _ = verify_candidate(candidate, oracle=oracle, oed_ref=case.oed.oed_ref,
                                  skip_lean=not args.with_lean, formalchem_root=args.formalchem_root)
    layers = verdict["layers"]
    assert layers[L1]["status"] == layers[L2]["status"] == "pass", layers
    assert layers[L3]["reason_codes"] == ["L3_SIM_OR_LIT_ONLY_BLOCK"], layers
    assert not layers[L3]["has_lab_measured_evidence"] and verdict["input_digests"]["oracle_response_sha256s"]
    proof = None
    if args.with_lean:
        assert verdict["formal_status"] == "certified_formal", layers
        assert verdict["claim_scope"]["scope_level"] == "candidate_for_lab_protocol_review"
        assert verdict["recommendation_status"] == "blocked_pending_local_validation"
        assert layers[L4]["proved_obligations"] == ["balance"]
        # The pipeline returns no manifest. Replay the same single-thread proof to obtain
        # the actual module and declarations for the bridge, without certifying the priors.
        directory = lab.work / "lean"
        replay = verify_obligations(candidate, formalchem_root=args.formalchem_root, out_dir=directory)
        assert replay[L4] == layers[L4] and replay[L4]["status"] == "verified", replay
        manifest = strict_loads((directory / "certificate_manifest.json").read_bytes())
        assert manifest["candidate_sha256"] == candidate.candidate_sha256
        assert candidate.to_dict()["stoichiometry"] == strict_loads(canonical_json(network(model)))
        declarations = tuple(name for name, _ in manifest["required_theorems"])
        assert declarations and set(declarations) == replay["axioms_by_theorem"].keys()
        proof = BalanceProof(model.canonical_sha256(), manifest["module_prefix"], declarations,
                             "certificate_verified")
    else:
        assert verdict["formal_status"] == "provisional_pending_lean"
        assert layers[L4]["status"] == "not_run"
        assert verdict["recommendation_status"] == "blocked_pending_lean_certification"
    ref = export_system_ref_v2(model, cert_result=proof)
    assert ref["system_ref_id"] == verdict["system_ref_id"]
    assert ref["claim_scope"] == verdict["claim_scope"]["scope_level"]
    return ref, dict(formal_status=verdict["formal_status"], claim_scope=verdict["claim_scope"],
                     recommendation_status=verdict["recommendation_status"], evidence_level=verdict["evidence_level"],
                     layers={k: layer["status"] for k, layer in layers.items()},
                     proof_scope="selected_point_stoichiometry_only", source_scope=case.projection["claim_scope"],
                     card_id=card["card_id"], candidate_sha256=candidate.candidate_sha256,
                     point_id=case.oed.point_id, D=str(case.oed.D), mechanism_count=len(case.models))


class Case:
    def __init__(self, domain):
        stem, example = CASES[domain]
        path = HERE / (stem + "_public_benchmark.json")
        data = strict_loads(path.read_bytes())
        self.domain, self.meta = domain, data["conditions_meta"]
        # Tie synthetic inputs to the frozen data revision, independent of report commits.
        self.commit = subprocess.run(["git", "log", "-1", "--format=%H", "--", path],
                                     cwd=ROOT, check=True, text=True, capture_output=True).stdout.strip()
        self.projection = data["offline_projection"]
        assert self.projection["provenance_tier"] == SIM and not self.projection["ledger_write"]
        assert all(row["provenance_tier"] == "literature" for row in data["observations"])
        self.target = self.projection["target_card"]
        self.quantity, = self.target["requested_outputs"]
        self.delta = example.DELTA[self.quantity]
        points = []
        for point in self.projection["points"]:
            if not point["allow_prediction"]:
                continue
            if domain == BED:
                conversion, ceiling = map(Fraction, point["mock_conversion_and_ceiling"])
                if conversion > ceiling or Fraction(point["inputs"]["P_bar"]) > self.target["pressure_max_bar"]:
                    continue
            assert not point["expected_reason"]
            points.append(point)
        self.oed = recommend_oed(points)
        assert self.oed.D > 0
        self.point = next(p for p in points if p["point_id"] == self.oed.point_id)
        self.u = {k: Fraction(v) for k, v in self.point["inputs"].items()}
        source = example.build_model()
        self.models = {h.name.removeprefix(source.name + " "): h for h in example.hypotheses(source)}
        self.nominals = self.predict(self.u)
        assert self.envelopes(self.nominals) == self.point["predictions"]
        self.primary, self.other = sorted(self.models)
        # New, deliberately narrow system identity. Keep the full literature model partial.
        self.model = MechanisticModel(
            self.models[self.primary].name + " / point stoichiometry", source.domain_tag,
            source.material_ids, source.compartments, source.species, source.reactions,
            operating_vars=tuple(replace(v, bounds=RatInterval.from_point(self.u[v.name]))
                                 for v in source.operating_vars), linear_constraints=source.linear_constraints,
            literature_conditions=("Stoichiometry only at " + self.oed.point_id,
                                   "Source model " + self.models[self.primary].canonical_sha256()))

    def predict(self, u):
        return {name: h.observable(self.quantity).enclose({p.name: p.prior for p in h.parameters}, u)
                for name, h in self.models.items()}

    def envelopes(self, predictions):
        result = {}
        for name, nominal in predictions.items():
            iv = nominal + self.delta
            result[name] = {self.quantity: [str(iv.lower), str(iv.upper)]}
        return result


def export(lab, args, case):
    nominal = case.nominals[case.primary]
    ref, report = verify_point(lab, args, case, case.model, nominal)
    domain = {v.name: (case.u[v.name], case.u[v.name], v.unit) for v in case.model.operating_vars}
    cert = lab_sync.export_discrepancy_cert_v2(
        ref, [], [], cert_id="fixture:discrepancy-" + case.domain, operating_domain=domain,
        prediction=nominal, discrepancy_delta=case.delta, provenance_tier=SIM)
    assert cert["lean_status"] == "not_run" and cert["system_id"] == ref["system_ref_id"]
    ref_digest = lab.validate("system_ref", ref)
    assert cert["input_digests"]["mechanism_ref_sha256"] == ref_digest
    cert_digest = lab.validate("discrepancy_cert_v2", cert)
    assert cert_digest == lab_sync.cert_sha256(cert)
    return ref, cert, report, dict(system_ref_sha256=ref_digest, discrepancy_cert_sha256=cert_digest)


def step(operation, **params):
    return dict(operation=operation, parameters=[
        dict(name=k, lo=rat(x), hi=rat(x), unit=unit) for k, (x, unit) in params.items()])


def protocol(case, ref, cert):
    u = case.u
    if case.domain == CELL:
        regen = case.meta["V_regen_V"]
        steps = [
            step("electrolyte_dosing", volume_mL=(5, "mL")),
            step("electrode_conditioning", duration_s=(10, "s")),
            step("pulsed_chronoamperometry", operating_voltage_V=(u["V_op"], "V"),
                 operating_duration_s=(u["t_op"], "s"), regeneration_voltage_V=(regen, "V"),
                 regeneration_duration_s=(u["t_regen"], "s"), cycles=(2, "1")),
            step("safe_cell_shutdown")]
        options = dict(domain_profile="electrochem_mea", feed_material_ids=["CO2", "KHCO3"],
                       electrode_material_ids=sorted([case.meta["cathode_material"], case.meta["anode_material"]]),
                       operating_setpoints=dict(temperature_K=rat(u["T"]), feed_electrolyte=case.meta["anolyte"]))
        safety = dict(cell_voltage_V=[rat(regen), rat(u["V_op"])], voltage_ceiling_V="9/2",
                      max_transmembrane_dp_bar="1/20")
    else:
        # The benchmark reports volume per catalyst mass per hour. Explicit fixture
        # assumption of 1 g_cat/cm3 for the compiler's volume-based space velocity.
        fixed = dict(temperature_K=rat(u["T_K"]), pressure_bar=rat(u["P_bar"]), space_velocity_per_h=rat(u["GHSV"]))
        steps = [
            step("catalyst_reduction", temperature_K=(600, "K"), duration_s=(30, "s"), pressure_bar=(1, "bar")),
            step("pressurize_reactor", pressure_bar=(u["P_bar"], "bar")),
            step("fixed_bed_catalysis", temperature_K=(u["T_K"], "K"), pressure_bar=(u["P_bar"], "bar"),
                 space_velocity_per_h=(u["GHSV"], "1/h"), duration_s=(60, "s")),
            step("depressurize_and_cool")]
        options = dict(feed_material_ids=["CO2", "H2"], catalyst_material_ids=[case.meta["catalyst_material"]],
                       operating_setpoints=dict(fixed, jacket_setpoint_K=rat(u["T_cool_K"])))
        safety = dict(bed_temp_K=[523, 550], temp_ceiling_K=573, reduction_temp_ceiling_K=600,
                      reactor_pressure_bar=[45, 55], pressure_ceiling_bar=60, max_thermal_drive_K=20)
    safety.update(horizon_s=180, dwell_s=5)
    prefix = "fixture:" + case.domain
    inputs = dict(system_id=ref["system_ref_id"], spec_id=prefix + "-spec", cert_id=prefix + "-cert",
                  contract_id=prefix + "-ag", provenance_tier=SIM, steps=steps, **options, **safety,
                  discrepancy_cert_id=cert["cert_id"], discrepancy_cert_sha256=lab_sync.cert_sha256(cert))
    return inputs, safety


# A reversible unit change forces projection and recompile at the same physical point.
CONVERSIONS = {"V": ("mV", 1000), "bar": ("Pa", 100000)}


def bench(case, inputs, manual):
    if case.domain == CELL:
        profile = dict(electrode_area_cm2=rat(5), voltage_basis="cell_voltage")
        barrier, unit = "max_transmembrane_dp_bar", "bar"
    else:
        profile = dict(bed_type="fixed_bed", pressure_basis="absolute")
        barrier, unit = "max_thermal_drive_K", "K"
    limits = {}
    for row in inputs["steps"]:
        params = limits[row["operation"]] = []
        for p in row["parameters"]:
            dest, factor = CONVERSIONS.get(p["unit"], (p["unit"], 1))
            params.append(dict(parameter=p["name"], unit=dest, min=rat(0), max=rat(decode_rat(p["hi"]) * factor)))
    channels = [dict(channel_id=k, quantity=case.quantity, unit="1", range=bounds(0, 1), sampling_hz=None,
                     uncertainty=dict(kind=k, value=rat(case.point["channels"][case.quantity]["epsilon"]), unit="1"))
                for k in KINDS]
    card = dict(schema="bench_capability@1", producer_commit_sha=case.commit,
                bench_id="fixture:" + case.domain, bench_class="generic", protocol_version="bench-capability/1.0",
                transport_class="simulated_sdk", dispatchable=True, local_interlock_owner="hardware_or_terminal",
                control_granularity=["L2_step"], supported_step_types=list(limits),
                manual_only_steps=[inputs["steps"][2]["operation"]] if manual else [],
                step_parameter_limits=limits, measurement_channels=channels, domain_profile=profile,
                global_safety_limits=[dict(quantity=barrier, unit=unit, min=rat(0), max=rat(inputs[barrier]))],
                allowed_material_ids=sorted(case.model.material_ids), max_steps=8, required_preconditions=[],
                required_postconditions=[dict(operation=inputs["steps"][-1]["operation"], params={})],
                approval_policy=dict(human_approval_required=True, allow_auto_dispatch_without_manual_steps=False),
                valid_until=None, source_digest=canonical_sha256(case.point))
    return dict(card, capability_id="fixture:" + canonical_sha256(card))


def attestations(fixed):
    units = dict(temperature_K="K", pressure_bar="bar", space_velocity_per_h="1/h", jacket_setpoint_K="K")
    window = {k: dict(lower=v, upper=v, unit=units[k]) for k, v in fixed.items() if k in units}
    if "feed_electrolyte" in fixed:
        window["feed_electrolyte"] = fixed["feed_electrolyte"]
    solids = fixed.get("electrode_material_ids", []) + fixed.get("catalyst_material_ids", [])
    for pair in product(fixed["feed_material_ids"], solids):
        yield dict(pair_id="::".join(sorted(pair)), materials=sorted(pair), conditions_window=window,
                   status="compatible_under_conditions", evidence_sha256=canonical_sha256([sorted(pair), window]),
                   source_ref="fixture:compatibility")


def check_projection(package, inputs, compiled, capability, score):
    assert package["schema"] == "protocol_dispatch_package@1" and package["system_id"] == inputs["system_id"]
    assert package["package_id"] == canonical_sha256(package, exclude="package_id")
    assert package["can_auto_dispatch"] is False and package["requires_human_approval"] is True
    assert package["projection_changed"] and package["unit_conversions"]
    assert package["source_refs"]["protocol_ag_contract"]["id"] == inputs["contract_id"]
    assert package["bench_id"] == capability["bench_id"]
    for source, projected in zip(inputs["steps"], package["projected_steps"], strict=True):
        assert projected["source_operation"] == source["operation"]
        for p, actual in zip(source["parameters"], projected["parameters"], strict=True):
            dest, factor = CONVERSIONS.get(p["unit"], (p["unit"], 1))
            assert actual["name"] == p["name"] and actual["unit"] == dest
            assert decode_rat(actual["value"]) / factor == decode_rat(p["lo"]) == decode_rat(p["hi"])
    check = package["discriminability_check"]
    assert check["status"] == "retained" and check["D_before"] == check["D_after"] == rat(score)
    assert check["separation_retention_ratio"] == rat(1)
    assert package["source_refs"]["bench_capability"] == dict(
        id=capability["capability_id"], sha256=canonical_sha256(capability))
    binding = package["compile_binding"]
    assert binding["recompile_triggered"] and binding["recompile_verdict"] == "compiled_safe"
    assert binding["compile_inputs_sha256"] == canonical_sha256(inputs)
    expected = {"inputs": canonical_sha256(inputs)}
    for key, artifact in compiled.items():
        expected[key.removeprefix("protocol_")] = canonical_sha256(artifact)
        assert binding[key + "_sha256"] == canonical_sha256(artifact)
    for part, digest in expected.items():
        assert binding["recompiled_" + part + "_sha256"] == digest, part


def dispatch(lab, case, ref, cert):
    inputs, safety = protocol(case, ref, cert)
    compiled = lab.call("protocol-compile", "--domain", case.domain, "--inputs", lab.save("inputs", inputs))
    assert compiled["protocol_cert"]["verdict"] == "compiled_safe"
    ag = compiled["protocol_ag_contract"]
    assert ag["schema"] == "protocol_ag_contract@2" and ag["system_id"] == ref["system_ref_id"]
    assert ag["discrepancy_cert_id"] == cert["cert_id"] and ag["discrepancy_cert_sha256"] == lab_sync.cert_sha256(cert)
    reconciled = lab.call("reconcile", lab.work / "system_ref.json", lab.save("ag", ag))
    assert reconciled["system_ref_id"] == reconciled["system_id"] == ref["system_ref_id"]
    assert reconciled["contract_id"] == ag["contract_id"] and reconciled["candidate_revision"] == ref["system_sha256"]
    assert not any(reconciled[k] for k in ("material_mismatches", "barrier_gaps", "unresolved_assumptions"))
    assert reconciled["protocol_admissible"] == (ref["cert_status"] == "certificate_verified"), reconciled
    positive = list(attestations(ag["operating_setpoints"]))
    assert positive
    q = case.quantity
    channel = case.point["channels"][q]
    policy = dict(require_positive_discriminability=True, min_retention_ratio=rat(1),
                  observable_scales={q: rat(channel["scale"])})
    # Obtain the real Lab projection first. A mandatory discriminability policy
    # keeps this preliminary package blocked until the new envelopes are available.
    base = dict(**compiled, compile_inputs=inputs, safety_assumptions_complete=safety,
                discriminability_policy=policy, candidate_envelopes_before=case.point["predictions"],
                measurement_epsilons={q: channel["epsilon"]}, material_compatibility_attestations=positive,
                bench_capability=bench(case, inputs, False))
    preview = lab.call("dispatch-compile", "--bundle", lab.save("projection", dict(base, now=NOW)),
                       "--allow-test-fixtures")
    assert preview["projection_status"] == "blocked"
    assert preview["discriminability_check"]["subcode"] == "discriminability_not_evaluated"
    controls = {p["name"]: decode_rat(p["value"]) for p in preview["projected_steps"][2]["parameters"]}
    u = case.u.copy()
    if case.domain == CELL:
        u.update(V_op=controls["operating_voltage_V"] / 1000, t_op=controls["operating_duration_s"],
                 t_regen=controls["regeneration_duration_s"])
    else:
        u.update(T_K=controls["temperature_K"], P_bar=controls["pressure_bar"] / 100000,
                 GHSV=controls["space_velocity_per_h"])
    assert u == case.u
    after = case.envelopes(case.predict(u))
    scenarios = {"dispatchable": [], "draft_only": ["draft_manual_step_required"],
                 "blocked": ["blocked_incompatibility_unresolved"]}
    for status, reasons in scenarios.items():
        capability = bench(case, inputs, status == "draft_only")
        request = dict(base, bench_capability=capability, candidate_envelopes_after=after,
                       material_compatibility_attestations=[] if status == "blocked" else positive)
        lab.call("dispatch-compile", "--bundle", lab.save(status, request), reject=True)
        package = lab.call("dispatch-compile", "--bundle", lab.save(status, dict(request, now=NOW)),
                           "--allow-test-fixtures")
        assert package["projection_status"] == status, package["blocked_reasons"]
        assert [r["code"] for r in package["blocked_reasons"]] == reasons
        check_projection(package, inputs, compiled, capability, case.oed.D)
        if status == "dispatchable":
            accepted = package
            assert set(package["contact_pair_ids"]) == {a["pair_id"] for a in positive}
        if status == "draft_only":
            assert package["projected_steps"][2]["manual_required"]
    binding = accepted["compile_binding"]
    report = dict(operation=inputs["steps"][2]["operation"], scenarios=scenarios,
                  recompile_verdict=binding["recompile_verdict"],
                  protocol_admissible=reconciled["protocol_admissible"], fixture_rejections=len(scenarios),
                  can_auto_dispatch=accepted["can_auto_dispatch"], requires_human_approval=accepted["requires_human_approval"],
                  discriminability_check=accepted["discriminability_check"], material_pairs=len(positive),
                  protocol_ag_contract_sha256=canonical_sha256(ag), dispatch_package_id=accepted["package_id"],
                  **{k: v for k, v in binding.items() if k.startswith("recompiled_")})
    return accepted, report


def return_bundle(case, package):
    refs = package["source_refs"]
    ag, capability = refs["protocol_ag_contract"], refs["bench_capability"]
    order = dict(protocol_ag_contract_id=ag["id"], protocol_ag_contract_sha256=ag["sha256"])
    conditions = {v.name: dict(param_state="given", value=rat(case.u[v.name]), unit=v.unit)
                  for v in case.model.operating_vars}
    artifacts, records = [], []

    def artifact(name, role, data):
        raw = canonical_json(data).encode("utf-8")
        item = dict(artifact_id="fixture:" + name, logical_name=name + ".json", role=role,
                    sha256=sha256(raw).hexdigest(), byte_size=len(raw), media_type="application/json")
        artifacts.append(item)
        return item

    blank = artifact("blank", "blank", {case.quantity: 0})
    other = case.nominals[case.other]
    center = (other.lower + other.upper) / 2
    sigma = Fraction(case.point["channels"][case.quantity]["epsilon"])
    # Both synthetic events carry two independent interpretations of the same value.
    # This gives each channel its own two replicates without lowering the Lab minimum.
    for index in (1, 2):
        event = case.domain + "-" + str(index)
        objectives = [dict(channel_id=kind, quantity=case.quantity, unit="1", value=rat(center),
                           sigma=rat(sigma), bound_interpretation=kind,
                           coverage_factor=None if kind == "hard_bound" else rat(2)) for kind in KINDS]
        raw = artifact(event, "raw_curve", [event, conditions, objectives])
        records.append(dict(
            lineage=dict(recipe_id="fixture:recipe", prep_batch_id="fixture:batch",
                         specimen_id="fixture:" + event, test_event_id=event),
            blank_control=dict(blank_verified=True, blank_ids=[blank["artifact_id"]],
                               blank_artifact_sha256=[blank["sha256"]]),
            replicate_group=dict(group_id="fixture:group", index=index, count=2, kind="replicate"),
            anomaly=dict(anomaly_preserved=True, anomaly_flags=[]), order_binding=order,
            qc_status="passed", conditions=conditions, measured_objectives=objectives,
            raw_artifact_ref=dict(artifact_id=raw["artifact_id"], sha256=raw["sha256"]),
            data_sha256=raw["sha256"], evidence_strength="replicate_measured"))
    attestation = dict(attested_lab_measured=True, attested_by="sha256:principal:" + anchor("fixture:only"),
                       attested_at=NOW, statement="Synthetic fixture only. No measurement or signature.",
                       raw_file_count=len(artifacts), raw_files_sha256={a["logical_name"]: a["sha256"] for a in artifacts})
    bundle = dict(schema="wetlab_return_bundle@1", producer_commit_sha=case.commit,
                  bundle_nonce="fixture:" + package["package_id"], system_id=package["system_id"],
                  bench_id=package["bench_id"], campaign_id="fixture:" + case.domain, contract_ref=ag["id"],
                  dispatch_package_ref=dict(package_id=package["package_id"], sha256=canonical_sha256(package)),
                  bench_capability_ref=dict(capability_id=capability["id"], sha256=capability["sha256"]),
                  source="lab_measured", provenance_tier="lab_measured", attestation=attestation,
                  raw_artifacts=artifacts, records=records, anomaly_manifest=[])
    return dict(bundle, bundle_id="fixture:" + canonical_sha256(bundle))


def receipt_digest(receipt, *, exclude=None):
    # Lab additionally treats accepted observation IDs as a set.
    ordered = dict(receipt, accepted_observation_ids=sorted(receipt["accepted_observation_ids"]))
    return canonical_sha256(ordered, exclude=exclude)


def intake_fixture(lab, case, package):
    bundle = return_bundle(case, package)
    path = lab.save("return", bundle)
    validated = lab.fixture("wetlab-validate", path, clock=True)
    intake = lab.fixture("wetlab-ingest", path, "--license", "fixture:only", clock=True)
    receipt = intake["receipt"]
    assert receipt["schema"] == "wetlab_intake_receipt@1" and receipt["verified_at"] == NOW
    assert receipt["verification_scope"] == "structural_and_digest_only_private_custody_required"
    assert receipt["custody_gate_status"] == "structural_only_pending_custody"
    assert receipt["system_id"] == package["system_id"]
    assert bundle["dispatch_package_ref"]["package_id"] == package["package_id"]
    assert bundle["dispatch_package_ref"]["sha256"] == canonical_sha256(package)
    assert receipt["bundle_id"] == validated["bundle_id"] == bundle["bundle_id"]
    assert receipt["bundle_sha256"] == validated["bundle_sha256"] == canonical_sha256(bundle)
    assert receipt["receipt_id"] == "fixture:" + receipt_digest(receipt, exclude="receipt_id")
    assert len(validated["new_event_digests"]) == 2 and len(intake["observations"]) == 4
    assert not receipt["rejected_records"] and not receipt["quarantined_test_event_ids"]
    for obs in intake["observations"]:
        oid = obs["observation_id"]
        meta = receipt["observation_metadata"][oid]
        assert obs["schema"] == "experiment_observation@2" and obs["anomaly_preserved"]
        assert obs["dataset_doi"] == "internal:wetlab/" + bundle["bundle_id"]
        assert obs["bound_interpretation"] == meta["channel_id"] and meta["blank_control"]["blank_verified"]
        assert receipt["observation_digests"][oid] == anchor(obs)
        assert meta["order_binding"] == bundle["records"][0]["order_binding"]
    return intake


def falsify_request(case, ref, intake):
    q = case.quantity
    candidate = dict(candidate_id=ref["system_ref_id"], candidate_revision=ref["system_sha256"])
    mechanisms, models, envelopes = [], {}, {}
    for name, model in case.models.items():
        source = export_system_ref_v2(model, cert_result=None)
        key = source["system_ref_id"]
        nominal = case.nominals[name]
        # No theorem about the empirical envelope has been proved.
        theorem = "fixture:nominal-" + q
        mechanisms.append(dict(
            mechanism_ref_id=key, source_type="formalchemgen", graph_sha256=source["system_sha256"],
            spec_sha256=source["spec_sha256"], equation_sha256=None, module_prefix=source["module_prefix"],
            family="catalytic_reactor" if case.domain == BED else "electrolysis_polarization",
            name=name, required_theorems=[theorem], sibling_repo_ref=key,
            screen_status="unknown", cert_status="not_run"))
        models[key] = dict(prediction=[rat(nominal.lower), rat(nominal.upper)], upstream_theorem=theorem)
        envelopes[key] = case.point["predictions"][name]
    windows = [dict(channel=v.name, lo=rat(case.u[v.name]), hi=rat(case.u[v.name]), unit=v.unit)
               for v in case.model.operating_vars]
    assert case.delta.lower == -case.delta.upper
    ledger = dict(schema="assumption_ledger@2", ledger_id="fixture:ledger", system_id=ref["system_ref_id"],
                  provenance_tier=SIM, candidates=[candidate], mechanisms=mechanisms, parameters=[], hypotheses=[],
                  operating_windows=windows, delta_bound=dict(value=rat(case.delta.upper), delta_space="linear",
                                                            unit="1", delta_semantics="observable_residual"))
    channel = case.point["channels"][q]
    design = dict(conditions=intake["observations"][0]["operating_conditions"], envelopes=envelopes,
                  errors={q: rat(channel["epsilon"])})
    return dict(**intake, **candidate, ledger=ledger, group_id="fixture:group", quantity=q,
                condition_tokens={}, models=models, designs=[design], observable_scales={q: rat(channel["scale"])})


def evaluate(lab, case, cert, request, kind):
    path = lab.save(kind, dict(request, channel_id=kind))
    result = lab.fixture("wetlab-falsify", path)
    hard = kind == "hard_bound"
    verdict = "falsified_hard_bound" if hard else "inconsistent_at_coverage"
    primary = "fcg:" + case.models[case.primary].canonical_sha256()
    rejected = [primary] if hard else []
    assert result["falsified_ref_ids"] == rejected
    assert result["inconsistent_at_coverage"] == ([] if hard else [primary])
    oed = result["falsification_oed"]
    assert oed["schema"] == "falsification_oed@2" and oed["verdict"]["falsified_ref_ids"] == rejected
    if not hard:
        assert result["design_ranking"]["scores"] == [rat(case.oed.D)]
    rows = sorted((o for o in request["observations"] if o["bound_interpretation"] == kind),
                  key=lambda o: o["observation_id"])
    assert len(rows) == 2
    envelope = case.nominals[case.primary] + case.delta
    for row in rows:
        observed = RatInterval(decode_rat(row["value_lower"]), decode_rat(row["value_upper"]))
        assert observed.gap(envelope) > 0
        assert observed.width == (2 if hard else 4) * Fraction(case.point["channels"][case.quantity]["epsilon"])
    certs = {c["mechanism_ref_id"]: c for c in result["discrepancy_certs"]}
    assert certs.keys() == request["models"].keys()
    for key, item in certs.items():
        assert item["schema"] == "discrepancy_cert@2" and item["system_id"] == cert["system_id"]
        assert item["input_digests"]["observations_sha256"] == anchor(rows)
        assert item["empirical_verdict"] == (verdict if key == primary else "consistent")
    for k in ("envelope_L", "envelope_H", "delta_bound", "domain"):
        assert certs[primary][k] == cert[k], k
    feedback = result["discovery_feedback"]
    assert feedback["schema"] == "discovery_feedback@2" and not feedback["incompatibility_evidence"]
    assert feedback["candidate_id"] == request["candidate_id"]
    assert [m["mechanism_class"] for m in feedback["falsified_mechanisms"]] == ([case.primary] if hard else [])
    assert feedback["candidate_revision"] == request["candidate_revision"]
    assert feedback["assumption_ledger_ref"]["sha256"] == anchor(request["ledger"])
    receipt = request["receipt"]
    assert feedback["evidence_ref"] == dict(doi="internal:wetlab-receipt/" + receipt["receipt_id"],
                                           manifest_sha256=receipt_digest(receipt))
    assert feedback["feedback_id"] == anchor({k: v for k, v in feedback.items() if k != "feedback_id"})
    digest = lab.validate(kind + "_feedback", feedback)
    ack = lab_sync.acknowledge_discovery_feedback_v2(
        feedback, expected_system_id=cert["system_id"], expected_feedback_sha256=digest)
    assert ack["feedback_sha256"] == digest and ack["certificates_untouched"]
    assert ack["recommended_next_action"] == ("revise_mechanisms" if hard else "no_action")
    assert ack["accepted_falsified_mechanisms"] == ((case.primary,) if hard else ())
    return dict(empirical_verdict=verdict, falsified_ref_ids=result["falsified_ref_ids"],
                inconsistent_at_coverage=result["inconsistent_at_coverage"], feedback_sha256=digest,
                accepted_falsified_mechanisms=list(ack["accepted_falsified_mechanisms"]),
                recommended_next_action=ack["recommended_next_action"])


def run_case(lab, args, domain):
    case = Case(domain)
    ref, cert, verification, exchange = export(lab, args, case)
    package, forward = dispatch(lab, case, ref, cert)
    intake = intake_fixture(lab, case, package)
    receipt = intake["receipt"]
    request = falsify_request(case, ref, intake)
    decisions = {kind: evaluate(lab, case, cert, request, kind) for kind in KINDS}
    return dict(verification=verification, exchange=exchange, dispatch=forward,
                intake=dict(receipt_id=receipt["receipt_id"], bundle_sha256=receipt["bundle_sha256"],
                            verification_scope=receipt["verification_scope"], custody_gate_status=receipt["custody_gate_status"],
                            observations=len(intake["observations"]), fixture_rejections=2 + len(KINDS)),
                feedback=decisions)


def audit_imports():
    tree = ast.parse(Path(__file__).read_text(encoding="utf-8"))
    modules = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.extend(a.name for a in node.names)
        if isinstance(node, ast.ImportFrom):
            modules.append(node.module or "")
            modules.extend(a.name for a in node.names)
    count = sum(m.split(".")[0] == "formalchemlab" for m in modules)
    assert count == 0
    return count


def audit_report(data):
    # Restrict the export to public enums, exact fractions and digest identifiers.
    # No free-form text, environment values, error streams or filesystem names.
    allowed = {
        "synthetic_fixture_e2e_only", "selected_point_stoichiometry_only", "partial_model_only",
        "certified_formal", "candidate_for_lab_protocol_review", "blocked_pending_local_validation",
        "provisional_pending_lean", "blocked_pending_lean_certification", "simulated_or_literature_only",
        "balance", "pass", "verified", "not_run", "provisional_sim_or_lit_only", "compiled_safe",
        "co2rr_cu_faradaic_efficiency_audit", "co2_hydrogenation_meoh_rwgs_equilibrium",
        "fixed_bed_catalysis", "pulsed_chronoamperometry", "draft_manual_step_required",
        "blocked_incompatibility_unresolved", "retained", "structural_only_pending_custody",
        "structural_and_digest_only_private_custody_required", "falsified_hard_bound",
        "inconsistent_at_coverage", "no_action", "revise_mechanisms", "HER and transport", "dimerization",
        "high_rwgs_penalty", "low_rwgs_penalty",
    }

    def check(value):
        if isinstance(value, dict):
            for key, item in value.items():
                assert re.fullmatch(r"[a-zA-Z][a-zA-Z_0-9]*", key)
                check(item)
        elif isinstance(value, list):
            for item in value:
                check(item)
        elif isinstance(value, str):
            assert (value in allowed or re.fullmatch(r"fixture:(?:FE_C2H4|S_MeOH)-[0-9]+", value)
                    or re.fullmatch(r"(?:(?:fcg|fixture):)?[a-f0-9]{64}|[0-9]+/[1-9][0-9]*", value))

    check(strict_loads(data))


def main():
    if not __debug__:
        raise RuntimeError("benchmark requires assertions enabled")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lab-root", type=Path, default=ROOT.parent / "FormalChemLab")
    parser.add_argument("--with-lean", action="store_true")
    parser.add_argument("--formalchem-root", type=Path)
    parser.add_argument("--out", type=Path, default=HERE / "results/bilateral_e2e_report.json")
    args = parser.parse_args()
    root = args.lab_root.resolve()
    vectors = Path("schemas/v3/canonical_vectors.json")
    identical = (ROOT / vectors).read_bytes() == (root / vectors).read_bytes()
    assert identical, "canonical vector bytes differ"
    report = dict(lab_measured=0, provenance_scope="synthetic_fixture_e2e_only",
                  private_custody_verified=False, cross_repo_python_imports=audit_imports(),
                  canonical_vectors_byte_identical=identical, benchmarks={})
    for domain in CASES:
        with TemporaryDirectory() as directory:
            result = run_case(Lab(root, Path(directory)), args, domain)
        report["benchmarks"][domain] = result
        verification = result["verification"]
        print(domain, verification["formal_status"], verification["point_id"], "D=" + verification["D"],
              "dispatchable/draft_only/blocked, coverage/hard bound, feedback passed", flush=True)
    data = (json.dumps(report, indent=2, sort_keys=True, allow_nan=False) + "\n").encode("utf-8")
    audit_report(data)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_bytes(data)
    assert args.out.read_bytes() == data
    print("PASS bilateral E2E, canonical vectors identical, cross-repo imports=0, lab_measured=0")


if __name__ == "__main__":
    main()
