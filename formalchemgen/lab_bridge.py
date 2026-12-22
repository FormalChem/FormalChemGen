"""FormalChemLab contract validation, interval discrimination and empirical feedback."""
from __future__ import annotations

from fractions import Fraction
import hashlib
import json
import math
import re
import tempfile
from collections.abc import Mapping, Sequence
from pathlib import Path

from .canonical import PACKAGE_VERSION, check_lean_ident
from .model import Observation
from .intervals import RatInterval, format_rat, parse_rat
STATUS_CERT_VERIFIED = "certificate_verified"

def _matches(pattern):
    return lambda value: isinstance(value, str) and re.fullmatch(pattern, value) is not None

_RATIONAL = _matches(r"-?[0-9]+(/[1-9][0-9]*)?")
_NONNEGATIVE = _matches(r"[0-9]+(/[1-9][0-9]*)?")
_DIGEST = _matches(r"[0-9a-f]{64}")
_TAG = _matches(r"[a-z][a-z0-9_.-]*")
_VECTOR_FIELDS = ("initial_bound_d0", "trajectory_bound_dX", "input_bound_dU",
                  "lipschitz_Lx", "lipschitz_Lu")
_VERDICTS = ("consistent", "inconsistent_at_coverage", "falsified_hard_bound", "not_evaluated")

def lab_canonical_sha256(obj) -> str:
    encoded = json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()

def _exact_keys(record, keys):
    if not isinstance(record, dict) or record.keys() != set(keys):
        raise ValueError(f"expected an object with exactly these fields: {', '.join(keys)}")

def _text(value):
    return isinstance(value, str) and bool(value)

def _ids(value):
    return isinstance(value, list) and all(_text(item) for item in value)

def _nullable(check):
    return lambda value: value is None or check(value)

def _interval(record, lower="lower", upper="upper"):
    return RatInterval(parse_rat(record[lower]), parse_rat(record[upper]))

def _domain(value):
    if not isinstance(value, dict):
        return False
    for name, bounds in value.items():
        _exact_keys(bounds, ("lower", "upper", "unit"))
        if not (_text(name) and _text(bounds["unit"])):
            return False
        _interval(bounds)
    return True

def _inside(witness, domain):
    for key, bounds in witness.items():
        if key not in domain or bounds["unit"] != domain[key]["unit"]:
            raise ValueError(f"unknown condition or mismatched unit: {key}")
        if not _interval(domain[key]).contains(_interval(bounds)):
            raise ValueError(f"condition outside domain: {key}")

def _digests(value):
    _exact_keys(value, ("mechanism_ref_sha256", "parameter_intervals_sha256", "observations_sha256"))
    return all(_DIGEST(digest) for digest in value.values())

_DIGEST_OR_NULL = _nullable(_DIGEST)
_DISCRIMINATION = dict(
    candidate_ref_ids=_ids, condition_domain=_domain,
    criterion=("set_disjointness", "max_interval_separation", "cost_weighted_separation"))
_FIELDS = {
    "system_ref@2": dict(system_ref_id=_text, system_sha256=_DIGEST, spec_sha256=_DIGEST,
        domain_tag=_TAG, name=_text, module_prefix=_text,
        required_theorems=_ids, screen_status=_text, cert_status=_text, producer_version=_text),
    "mechanism_ref@1": dict(mechanism_ref_id=_text, source_type=("formalchemgen", "standalone_literature"),
        graph_sha256=_DIGEST_OR_NULL, spec_sha256=_DIGEST_OR_NULL, equation_sha256=_DIGEST_OR_NULL,
        family=_TAG, name=_text, module_prefix=_nullable(_matches(r"M[0-9a-f]{12}")),
        required_theorems=_ids, sibling_repo_ref=_text,
        screen_status=("pass", "fail", "unknown", "not_applicable"), cert_status=("verified", "failed", "not_run")),
    "parameter_interval@1": dict(mechanism_ref_id=_text, graph_sha256=_DIGEST_OR_NULL, parameter=_text, lower=_RATIONAL,
        upper=_RATIONAL, unit=_text, basis=("literature", "fitted", "assumed"), provenance=_text),
    "observable_observation@1": dict(observation_id=_text, quantity=_text, operating_conditions=_domain, value_lower=_RATIONAL,
        value_upper=_RATIONAL, unit=_text,
        uncertainty_type=("reported_error_bar", "replicate_spread", "instrument_spec", "bot_eot_drift",
                          "digitized_assumed", "assumed", "simulated_benchmark"),
        bound_interpretation=("hard_bound", "expanded_uncertainty", "standard_uncertainty"),
        coverage_factor=_nullable(_matches(r"[1-9][0-9]*(/[1-9][0-9]*)?")), dataset_doi=_text, dataset_license=_text,
        data_sha256=_DIGEST, source=_text),
    "model_discrepancy_cert@1": dict(cert_id=_text, mechanism_ref_id=_text, input_digests=_digests, observation_ids=_ids,
        domain=_domain, delta_bound=_NONNEGATIVE, delta_space=("linear", "log"),
        delta_semantics=("observable_residual", "vector_field_bound"), envelope_L=_RATIONAL,
        envelope_H=_RATIONAL, **dict.fromkeys(_VECTOR_FIELDS, _nullable(_NONNEGATIVE)),
        checker_backend=("python_interval", "lean4_rat", "lean4_floatlib"),
        lean_certificate_path=_nullable(_text), proof_status=("verified", "failed", "not_run"),
        empirical_verdict=_VERDICTS),
    "discrimination_task@1": _DISCRIMINATION,
    "discrimination_result@1": dict(_DISCRIMINATION, witness_conditions=_domain, falsified_ref_ids=_ids),
}

_MATERIAL = _matches(r"[A-Za-z0-9][A-Za-z0-9._+-]*")
_UNRESOLVED = ("default_fallbacks", "dropped_declarations", "unmodeled_gaps")
_EXTENSION = ("material_ids", "compartments", "barrier_requirements", "assumption_discharge", "claim_scope")


def _claim(cert_status, discharge):
    if cert_status != STATUS_CERT_VERIFIED or any(discharge[k] for k in _UNRESOLVED):
        return "partial_model_only"
    return "candidate_for_lab_protocol_review"


def _strings(items):
    return _ids(items) and all(s.strip() for s in items)


def _validate_extension(record):
    if not _strings([record[k] for k in ("name", "screen_status", "cert_status", "producer_version")]):
        raise ValueError("invalid system reference metadata")
    for key in ("material_ids", "compartments"):
        items = record[key]
        if not _strings(items) or items != sorted(set(items)):
            raise ValueError(f"expected sorted distinct {key}")
    if not all(map(_MATERIAL, record["material_ids"])):
        raise ValueError("invalid material ID")
    discharge = record["assumption_discharge"]
    _exact_keys(discharge, ("lean_assumptions", "literature_conditions", *_UNRESOLVED))
    if not all(map(_strings, discharge.values())) or record["claim_scope"] != _claim(record["cert_status"], discharge):
        raise ValueError("invalid discharge or inconsistent claim scope")
    if not isinstance(record["barrier_requirements"], list):
        raise ValueError("expected a list of barriers")
    for row in record["barrier_requirements"]:
        _exact_keys(row, ("constraint_id", "terms", "rhs"))
        if (not _strings([row["constraint_id"]]) or not _RATIONAL(row["rhs"])
                or not isinstance(row["terms"], list) or len(row["terms"]) < 2):
            raise ValueError("invalid barrier")
        seen = set()
        for term in row["terms"]:
            if (not isinstance(term, list) or len(term) != 2 or not _strings([term[0]])
                    or term[0] in seen or not _RATIONAL(term[1])):
                raise ValueError("invalid barrier term")
            seen.add(term[0])


def validate_lab_contract(record: dict, *, domain_validator=None) -> None:
    """Validate without normalizing external rational strings. An optional validator(record) may raise or return False."""
    schema = record.get("schema") if isinstance(record, dict) else None
    if schema in ("discovery_feedback@2", "experiment_observation@2"):
        if schema == "experiment_observation@2":
            _validate_experiment(record)
        else:
            _feedback_rows(record)
        if domain_validator is not None and domain_validator(record) is False:
            raise ValueError("domain validator rejected the record")
        return
    if not isinstance(schema, str) or schema not in _FIELDS:
        raise ValueError(f"unknown schema: {schema}")
    fields = _FIELDS[schema]
    if schema == "system_ref@2" and record.keys() & set(_EXTENSION):
        _exact_keys(record, ("schema", *fields, *_EXTENSION))
        _validate_extension(record)
    else:
        _exact_keys(record, ("schema", *fields))
    for name, check in fields.items():
        value = record[name]
        if not (value in check if isinstance(check, tuple) else check(value)):
            raise ValueError(f"{schema}: invalid {name}")
    if schema == "system_ref@2":
        check_lean_ident(record["module_prefix"])
        for name in record["required_theorems"]:
            check_lean_ident(name)
        if record["system_ref_id"] != "fcg:" + record["system_sha256"]:
            raise ValueError("system reference digest mismatch")
    elif schema == "mechanism_ref@1":
        graph, spec, prefix = (record[k] for k in ("graph_sha256", "spec_sha256", "module_prefix"))
        if record["source_type"] == "formalchemgen":
            if graph is None or spec is None or prefix != "M" + graph[:12]:
                raise ValueError("missing graph/spec digest or mismatched module prefix")
        elif record["equation_sha256"] is None or any(v is not None for v in (graph, spec, prefix)):
            raise ValueError("standalone mechanisms require only an equation digest")
    elif schema == "parameter_interval@1":
        _interval(record)
    elif schema == "observable_observation@1":
        _interval(record, "value_lower", "value_upper")
        if (record["bound_interpretation"] == "hard_bound") != (record["coverage_factor"] is None):
            raise ValueError("coverage factor does not match bound interpretation")
    elif schema == "model_discrepancy_cert@1":
        _interval(record, "envelope_L", "envelope_H")
        if record["proof_status"] == "verified" and (record["checker_backend"] == "python_interval"
                                                     or not record["lean_certificate_path"]):
            raise ValueError("verified requires a Lean checker and a certificate")
        vector = record["delta_semantics"] == "vector_field_bound"
        if any((record[k] is not None) != vector for k in _VECTOR_FIELDS):
            raise ValueError("vector field bounds require exactly five nonnegative vector terms")
        if (not record["observation_ids"]) != (record["empirical_verdict"] == "not_evaluated"):
            raise ValueError("observation IDs and evaluation status disagree")
    else:
        ids = record["candidate_ref_ids"]
        if len(ids) < 2 or len(set(ids)) != len(ids):
            raise ValueError("expected at least two distinct candidate references")
        if schema == "discrimination_result@1":
            if not set(record["falsified_ref_ids"]).issubset(ids):
                raise ValueError("unknown falsified reference")
            _inside(record["witness_conditions"], record["condition_domain"])
    if domain_validator is not None and domain_validator(record) is False:
        raise ValueError("domain validator rejected the record")

def _expect(record, schema, domain_validator=None):
    validate_lab_contract(record, domain_validator=domain_validator)
    if record["schema"] != schema:
        raise ValueError(f"expected {schema}")

def evaluate_empirical_verdict(envelope: RatInterval, observations: Sequence[dict]) -> str:
    verdict = "consistent" if observations else "not_evaluated"
    for obs in observations:
        bracket = _interval(obs, "value_lower", "value_upper")
        kind = obs["bound_interpretation"]
        if kind not in ("hard_bound", "standard_uncertainty", "expanded_uncertainty"):
            raise ValueError("unknown bound interpretation")
        if envelope.is_disjoint(bracket):
            if kind == "hard_bound":
                return "falsified_hard_bound"
            verdict = "inconsistent_at_coverage"
    return verdict

def _ref_fields(ref):
    if ref["schema"] == "mechanism_ref@1":
        return ref["mechanism_ref_id"], ref["graph_sha256"], ref["family"]
    return ref["system_ref_id"], ref["system_sha256"], ref["domain_tag"]

def _input_digests(ref, parameters, observations):
    return dict(mechanism_ref_sha256=lab_canonical_sha256(ref), parameter_intervals_sha256=lab_canonical_sha256(parameters),
                observations_sha256=lab_canonical_sha256(observations))

def validate_lab_bundle(ref, parameters, observations, certificate, *, domain_validator=None):
    validate_lab_contract(ref, domain_validator=domain_validator)
    ref_id, digest, _ = _ref_fields(ref)
    _expect(certificate, "model_discrepancy_cert@1", domain_validator)
    if certificate["mechanism_ref_id"] != ref_id or certificate["input_digests"] != _input_digests(ref, parameters, observations):
        raise ValueError("certificate reference or input digest mismatch")
    for p in parameters:
        _expect(p, "parameter_interval@1")
        if (p["mechanism_ref_id"], p["graph_sha256"]) != (ref_id, digest):
            raise ValueError("parameter reference mismatch")
    for obs in observations:
        _expect(obs, "observable_observation@1", domain_validator)
        _inside(obs["operating_conditions"], certificate["domain"])
    ids = [o["observation_id"] for o in observations]
    if sorted(ids) != sorted(certificate["observation_ids"]) or len(set(ids)) != len(ids):
        raise ValueError("observations must identify exactly the supplied evidence")
    if len({p["parameter"] for p in parameters}) != len(parameters) or len({(o["quantity"], o["unit"]) for o in observations}) > 1:
        raise ValueError("duplicate parameter or incompatible observables")
    envelope = _interval(certificate, "envelope_L", "envelope_H")
    if evaluate_empirical_verdict(envelope, observations) != certificate["empirical_verdict"]:
        raise ValueError("empirical verdict differs from supplied observations")

def _encode_domain(domain):
    return {k: dict(v) if isinstance(v, Mapping) else dict(lower=format_rat(v[0]), upper=format_rat(v[1]), unit=v[2])
            for k, v in domain.items()}

_PROVENANCE = (
    "wet_lab", "real_experimental_time_series", "real_dft_benchmark", "real_curated_mechanism",
    "real_ab_initio_md", "real_xdl_protocol", "clean_room_rulebase_benchmark", "simulated_benchmark",
    "synthetic_perturbation_over_real_data", "synthetic_fault_over_real_data",
    "synthetic_fault_over_real_protocol", "synthetic_fault_over_simulated_benchmark",
)
_LEGACY = tuple(f"{name}@1" for name in (
    "discrimination_result", "discrimination_task", "fallback_event", "guardrail_cert", "guardrail_spec",
    "mechanism_ref", "model_discrepancy_cert", "observable_observation", "parameter_interval",
    "protocol_ag_contract", "protocol_cert", "protocol_spec", "runtime_monitor_cert", "safety_filter_spec"))
_PAIR_STATUS = ("not_checked", "evidence_gap", "falsified_at_conditions")


def _fields(obj, *, optional=None, **required):
    if not isinstance(obj, dict) or not required.keys() <= obj.keys():
        raise ValueError(f"expected object with fields {tuple(required)}")
    checks = required | (optional or {})
    for key, value in obj.items():
        check = checks.get(key)
        if check is None or not (value in check if isinstance(check, tuple) else check(value)):
            raise ValueError(f"invalid contract field {key!r}")
    return True


def _exact_rational(obj):
    _exact_keys(obj, ("num", "den"))
    n, d = obj["num"], obj["den"]
    return type(n) is int and type(d) is int and d > 0 and math.gcd(n, d) == 1


def _pair_rows(rows):
    if not isinstance(rows, list):
        raise ValueError("expected incompatibility evidence list")
    result = {}
    for row in rows:
        _fields(row, pair_id=_text, materials=_ids, status=_PAIR_STATUS,
                conditions=lambda x: isinstance(x, dict), evidence_ref=lambda x: x is None or isinstance(x, dict))
        key, ids, status, ref = (row[k] for k in ("pair_id", "materials", "status", "evidence_ref"))
        if (key in result or len(ids) < 2 or len(set(ids)) != len(ids) or not all(map(_MATERIAL, ids))
                or key != "::".join(sorted(ids))):
            raise ValueError(f"duplicate or inconsistent material pair {key!r}")
        _fields(row["conditions"], optional=dict(temperature_K=_exact_rational, pressure_bar=_exact_rational,
                **dict.fromkeys(("solvent", "anode_regime", "notes"), lambda x: isinstance(x, str))))
        if ref is not None:
            _fields(ref, doi=_text, manifest_sha256=_DIGEST, optional={"quote_excerpt": lambda x: isinstance(x, str)})
        if status == "falsified_at_conditions" and ref is None or status == "not_checked" and ref is not None:
            raise ValueError(f"inconsistent evidence reference for {key}")
        result[key] = dict(row, materials=sorted(ids))
    return result


def _feedback_rows(packet):
    def array(value):
        return isinstance(value, list)

    def obj(value):
        return isinstance(value, dict)

    _fields(packet, schema=("discovery_feedback@2",), feedback_id=_text, target_consumer=("FormalChemGen",),
            candidate_id=_text, candidate_revision=_text, system_id=_text, provenance_tier=_PROVENANCE,
            assumption_ledger_ref=obj, evidence_ref=obj, delta_bound=obj, falsified_mechanisms=array,
            non_identifiability_witnesses=array, runtime_breach_events=array,
            optional=dict(migration_metadata=obj, incompatibility_evidence=array))
    _fields(packet["assumption_ledger_ref"], id=_text, sha256=_DIGEST)
    _fields(packet["evidence_ref"], doi=_text, manifest_sha256=_DIGEST)
    _fields(packet["delta_bound"], value=_exact_rational, unit=_text, delta_space=_text, delta_semantics=_text)
    if "migration_metadata" in packet:
        meta = packet["migration_metadata"]
        _fields(meta, migrated_from_v1_schema=_LEGACY, migrated_from_v1_sha256=_DIGEST,
                source_benchmark_id=_nullable(_text), original_status=_nullable(_text),
                original_provenance_tier=(None, packet["provenance_tier"]), optional=dict(raw_rational_tokens=array))
        for token in meta.get("raw_rational_tokens", []):
            _fields(token, path=_text, token=_text)
    for row in packet["falsified_mechanisms"]:
        _fields(row, mechanism_class=_text, upstream_theorem=_text, proof_instance_ref=obj,
                evidence_strength=("replicate_measured", "descriptive_spread", "single_trace"),
                lean_status=("verified", "failed", "not_run"))
        verified = row["lean_status"] == "verified"
        _fields(row["proof_instance_ref"], proof_decl_ref=_text if verified else _nullable(_text),
                lean_file_sha256=_DIGEST if verified else _DIGEST_OR_NULL)
    for row in packet["non_identifiability_witnesses"]:
        _fields(row, collision_regime=_text, upstream_theorem=_text, recommended_oed_observable=_text)
    for event in packet["runtime_breach_events"]:
        _fields(event, system_id=(packet["system_id"],), event_id=_text, sha256=_DIGEST)
    return _pair_rows(packet.get("incompatibility_evidence", []))


def _unique_object(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate JSON field in feedback or evidence")
    return obj


def _merge_evidence(path, rows):
    try:
        data = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_unique_object)
    except FileNotFoundError:
        data = {}
    if not isinstance(data, dict) or any(not isinstance(v, dict) or k != v.get("pair_id") for k, v in data.items()):
        raise ValueError("expected an evidence cache keyed by pair_id")
    merged = _pair_rows(list(data.values()))
    # A weaker report must not erase a falsification. Prefer fresh evidence on ties.
    for key, row in rows.items():
        if key not in merged or _PAIR_STATUS.index(row["status"]) >= _PAIR_STATUS.index(merged[key]["status"]):
            merged[key] = row
    if rows and merged != data:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=path.parent) as directory:
            staged = Path(directory) / "evidence.json"
            staged.write_text(json.dumps(merged, sort_keys=True, allow_nan=False) + "\n", encoding="utf-8")
            staged.replace(path)
    return merged


def ingest_discovery_feedback_v2(feedback, *, system_ref=None, evidence_cache_path=None):
    """Validate Lab feedback and replay a static pair cache without changing any proof status.

    With a Gen reference, candidate_id names the reference and candidate_revision
    names the exact system digest. Lab's system_id identifies the experimental system.
    """
    if isinstance(feedback, (str, bytes, bytearray)):
        feedback = json.loads(feedback, object_pairs_hook=_unique_object)
    rows = _feedback_rows(feedback)
    if system_ref is not None:
        ref = system_ref
        _expect(ref, "system_ref@2")
        if (feedback["candidate_id"], feedback["candidate_revision"]) != (ref["system_ref_id"], ref["system_sha256"]):
            raise ValueError("feedback candidate or revision differs from system reference")
    if evidence_cache_path is not None:
        cache = _merge_evidence(Path(evidence_cache_path), rows)
        # Lab may additionally report electrode or feed IDs from the protocol.
        # Do not import unrelated cached pairs into a material-scoped replay.
        if system_ref is not None and "material_ids" in ref:
            materials = set(ref["material_ids"])
            rows = {key: row for key, row in cache.items()
                    if key in rows or materials.issuperset(row["materials"])}
        else:
            rows = cache
    groups = {status: [] for status in _PAIR_STATUS}
    for key in sorted(rows):
        groups[rows[key]["status"]].append(key)
    falsified = groups["falsified_at_conditions"]
    return dict(falsified_pairs=falsified, evidence_gap_pairs=groups["evidence_gap"],
                not_checked_pairs=groups["not_checked"], certificates_untouched=True,
                has_blocking_falsification=bool(falsified or feedback["falsified_mechanisms"]),
                incompatibility_evidence=[rows[key] for key in sorted(rows)],
                falsified_mechanisms=feedback["falsified_mechanisms"],
                non_identifiability_witnesses=feedback["non_identifiability_witnesses"],
                runtime_breach_events=feedback["runtime_breach_events"])


def _checked(record):
    validate_lab_contract(record)
    return record


def export_system_ref_v2(model, *, cert_result, screen_status="pass", evidence_block=None):
    def rational(x):
        return f"{x.numerator}/{x.denominator}"

    digest = model.canonical_sha256()
    if cert_result is not None and cert_result.system_sha256 != digest:
        raise ValueError("certificate belongs to another model")
    status = cert_result.cert_status if cert_result else "not_run"
    barriers = [dict(constraint_id=c.constraint_id, terms=[[k, rational(w)] for k, w in c.terms],
                     rhs=rational(c.rhs)) for c in model.linear_constraints if c.is_barrier and len(c.terms) >= 2]
    discharge = dict(lean_assumptions=[], **{k: list(getattr(model, k))
                                           for k in ("literature_conditions", *_UNRESOLVED)})
    if evidence_block:
        discharge["unmodeled_gaps"].append(evidence_block)
    return _checked(dict(schema="system_ref@2", system_ref_id="fcg:" + digest, system_sha256=digest,
                         spec_sha256=model.spec_sha256(), domain_tag=model.domain_tag, name=model.name,
                         module_prefix=cert_result.module_prefix if cert_result else "M" + digest[:12],
                         required_theorems=list(cert_result.required_theorems) if cert_result else [],
                         screen_status=screen_status, cert_status=status, producer_version=PACKAGE_VERSION,
                         material_ids=sorted(set(model.material_ids)), compartments=sorted(set(model.compartments)),
                         barrier_requirements=barriers, assumption_discharge=discharge,
                         claim_scope=_claim(status, discharge)))


def export_parameter_intervals_v2(system_ref, feasible_set, model):
    _expect(system_ref, "system_ref@2")
    if system_ref["system_sha256"] != model.canonical_sha256():
        raise ValueError("parameter reference mismatch")
    bounds = feasible_set.outer_hull
    return [_checked(dict(schema="parameter_interval@1", mechanism_ref_id=system_ref["system_ref_id"],
                          graph_sha256=system_ref["system_sha256"], parameter=p.name,
                          lower=str(bounds[p.name].lower), upper=str(bounds[p.name].upper), unit=p.unit,
                          basis="fitted", provenance=p.provenance + " / outer hull")) for p in model.parameters]


def export_observations_v2(observations, model):
    units = {v.name: v.unit for v in model.operating_vars}
    result = []
    for o in observations:
        if o.unit != model.observable(o.observable_name).unit or o.operating_point.keys() != units.keys():
            raise ValueError("observation model mismatch")
        domain = _encode_domain({k: (x, x, units[k]) for k, x in o.operating_point.items()})
        result.append(_checked(dict(schema="observable_observation@1", observation_id=o.observation_id,
            quantity=o.observable_name, operating_conditions=domain, value_lower=str(o.measured_interval.lower),
            value_upper=str(o.measured_interval.upper), unit=o.unit, uncertainty_type=o.uncertainty_type,
            bound_interpretation=o.bound_interpretation, data_sha256=o.canonical_sha256(),
            coverage_factor=None if o.coverage_factor is None else str(o.coverage_factor),
            dataset_doi=o.dataset_doi, dataset_license=o.dataset_license, source=o.source)))
    return result


def export_model_discrepancy_cert_v2(system_ref, parameter_intervals, observations, *, cert_id,
                                     operating_domain, prediction, discrepancy_delta):
    envelope = prediction + discrepancy_delta
    bound = max(abs(discrepancy_delta.lower), abs(discrepancy_delta.upper))
    record = dict(schema="model_discrepancy_cert@1", cert_id=cert_id,
                  mechanism_ref_id=system_ref["system_ref_id"], domain=_encode_domain(operating_domain),
                  input_digests=_input_digests(system_ref, parameter_intervals, observations),
                  observation_ids=[o["observation_id"] for o in observations], delta_bound=str(bound),
                  delta_space="linear", delta_semantics="observable_residual",
                  envelope_L=str(envelope.lower), envelope_H=str(envelope.upper),
                  checker_backend="python_interval", lean_certificate_path=None, proof_status="not_run",
                  empirical_verdict=evaluate_empirical_verdict(envelope, observations), **dict.fromkeys(_VECTOR_FIELDS))
    validate_lab_bundle(system_ref, parameter_intervals, observations, record)
    return record


def export_discrimination_task_v2(refs, oed_result):
    if not oed_result or not oed_result.discriminating or oed_result.max_gap <= 0:
        raise ValueError("no discriminating experiment")
    ids = []
    for ref in refs:
        _expect(ref, "system_ref@2")
        ids.append(ref["system_ref_id"])
    if tuple(ids) != oed_result.candidate_ref_ids:
        raise ValueError("OED hypotheses differ from references")
    domain = _encode_domain({k: (x, x, oed_result.units[k]) for k, x in oed_result.recommended_point.items()})
    return _checked(dict(schema="discrimination_task@1", candidate_ref_ids=ids, condition_domain=domain,
                         criterion="max_interval_separation"))


def _fraction(value):
    return Fraction(value["num"], value["den"])


def _validate_experiment(record):
    legacy = _FIELDS["observable_observation@1"]
    _fields(record, schema=("experiment_observation@2",), system_id=_text, provenance_tier=_PROVENANCE,
            observation_id=_text, quantity=_text, operating_conditions=lambda x: isinstance(x, dict),
            value_lower=_exact_rational, value_upper=_exact_rational, unit=_text,
            uncertainty_type=legacy["uncertainty_type"], bound_interpretation=legacy["bound_interpretation"],
            coverage_factor=_nullable(_exact_rational), dataset_doi=_text, dataset_license=_text,
            data_sha256=_DIGEST, source=_text, anomaly_preserved=lambda x: type(x) is bool,
            evidence_strength=("replicate_measured", "descriptive_spread", "single_trace"),
            optional=dict(migration_metadata=lambda x: isinstance(x, dict)))
    if "migration_metadata" in record:
        meta = record["migration_metadata"]
        _fields(meta, migrated_from_v1_schema=_LEGACY, migrated_from_v1_sha256=_DIGEST,
                source_benchmark_id=_nullable(_text), original_status=_nullable(_text),
                original_provenance_tier=(None, *_PROVENANCE),
                optional=dict(raw_rational_tokens=lambda x: isinstance(x, list)))
        for token in meta.get("raw_rational_tokens", []):
            _fields(token, path=_text, token=_text)
    for key, limits in record["operating_conditions"].items():
        if not isinstance(key, str) or "\n" in key:
            raise ValueError("invalid operating coordinate")
        _fields(limits, lower=_exact_rational, upper=_exact_rational, unit=_text)
        RatInterval(_fraction(limits["lower"]), _fraction(limits["upper"]))
    RatInterval(_fraction(record["value_lower"]), _fraction(record["value_upper"]))
    factor = record["coverage_factor"]
    if ((record["bound_interpretation"] == "hard_bound") != (factor is None)
            or factor is not None and _fraction(factor) <= 0):
        raise ValueError("invalid coverage factor")


def _tier(provenance):
    if provenance == "wet_lab":
        return "wet_lab_local"
    return "literature" if provenance.startswith("real_") else "simulated_benchmark"


def export_experiment_observation_v2(obs, model, *, system_id, provenance_tier, anomaly_preserved=True):
    def rational(x):
        return dict(num=x.numerator, den=x.denominator)

    if _tier(provenance_tier) != obs.evidence_tier:
        raise ValueError("incompatible observation provenance")
    units = {v.name: v.unit for v in model.operating_vars}
    if obs.operating_point.keys() != units.keys() or model.observable(obs.observable_name).unit != obs.unit:
        raise ValueError("observation model mismatch")
    conditions = {k: dict(lower=rational(x), upper=rational(x), unit=units[k])
                  for k, x in obs.operating_point.items()}
    return _checked(dict(schema="experiment_observation@2", system_id=system_id, provenance_tier=provenance_tier,
        observation_id=obs.observation_id, quantity=obs.observable_name, operating_conditions=conditions,
        value_lower=rational(obs.measured_interval.lower), value_upper=rational(obs.measured_interval.upper),
        unit=obs.unit, uncertainty_type=obs.uncertainty_type, bound_interpretation=obs.bound_interpretation,
        coverage_factor=None if obs.coverage_factor is None else rational(obs.coverage_factor),
        dataset_doi=obs.dataset_doi, dataset_license=obs.dataset_license, data_sha256=obs.canonical_sha256(),
        source=obs.source, evidence_strength=obs.evidence_strength, anomaly_preserved=anomaly_preserved))


def import_experiment_observation_v2(record, *, evidence_tier=None, batch_id="", blank_verified=False,
                                     duration_s=None, conditions_meta=(), expected_data_sha256=None):
    _expect(record, "experiment_observation@2")
    if not record["anomaly_preserved"]:
        raise ValueError("observations with dropped anomalies are rejected")
    if expected_data_sha256 is not None and record["data_sha256"] != expected_data_sha256:
        raise ValueError("observation data digest mismatch")
    tier = _tier(record["provenance_tier"])
    if evidence_tier is not None and evidence_tier != tier:
        raise ValueError("incompatible observation provenance")
    point = {}
    for name, bounds in record["operating_conditions"].items():
        if bounds["lower"] != bounds["upper"]:
            raise ValueError("observation requires point operating conditions")
        point[name] = _fraction(bounds["lower"])
    factor = record["coverage_factor"]
    return Observation(record["observation_id"], record["quantity"], point,
        RatInterval(_fraction(record["value_lower"]), _fraction(record["value_upper"])),
        record["unit"], record["uncertainty_type"], record["bound_interpretation"],
        None if factor is None else _fraction(factor), record["dataset_doi"], record["dataset_license"],
        record["source"], batch_id, tier, record["evidence_strength"], blank_verified, duration_s, conditions_meta)


def export_discrepancy_cert_v2(system_ref, parameter_intervals, observations, *, cert_id,
                               operating_domain, prediction, discrepancy_delta, provenance_tier,
                               lean_status="not_run", proof_decl_ref=None, lean_file_sha256=None,
                               lean_verifier=None):
    """Export the same validated bundle as @1, with exact Lab @2 wire values.

    A trusted lean_verifier(record, declaration) must replay the discrepancy
    proof for this exact record and return the checked Lean file bytes on success.
    A system-level proof or caller-supplied reference alone cannot attest it.
    """
    from copy import deepcopy
    from formalchemgen.v3.contracts.codec import encode_rat

    tiers = {"lab_measured": "wet_lab", "simulated_benchmark": "simulated_benchmark",
             "real_experimental_time_series": "real_experimental_time_series"}
    if not isinstance(provenance_tier, str) or provenance_tier not in tiers:
        raise ValueError("no lossless Lab @2 encoding for this provenance tier")
    _expect(system_ref, "system_ref@2")
    record = export_model_discrepancy_cert_v2(
        system_ref, parameter_intervals, observations, cert_id=cert_id,
        operating_domain=operating_domain, prediction=prediction, discrepancy_delta=discrepancy_delta)
    if provenance_tier != "simulated_benchmark" and any(
            row["uncertainty_type"] == "simulated_benchmark" for row in observations):
        raise ValueError("simulated observations cannot attest experimental provenance")
    del record["proof_status"]
    record.update(schema="discrepancy_cert@2", system_id="fcg:" + system_ref["system_sha256"],
                  provenance_tier=tiers[provenance_tier], lean_status="not_run",
                  proof_decl_ref=None, lean_file_sha256=None)
    for key in ("delta_bound", "envelope_L", "envelope_H"):
        record[key] = encode_rat(parse_rat(record[key]))
    for name, bounds in record["domain"].items():
        if "\n" in name:
            raise ValueError("invalid operating coordinate")
        for key in ("lower", "upper"):
            bounds[key] = encode_rat(parse_rat(bounds[key]))
    if lean_status == "verified":
        if not _text(proof_decl_ref) or not proof_decl_ref.strip() or not _DIGEST(lean_file_sha256):
            raise ValueError("verified requires proof_decl_ref and lean_file_sha256")
        if not callable(lean_verifier):
            raise ValueError("verified requires a discrepancy proof verifier")
        proof = lean_verifier(deepcopy(record), proof_decl_ref)
        if not isinstance(proof, bytes) or not proof or hashlib.sha256(proof).hexdigest() != lean_file_sha256:
            raise ValueError("verified proof file digest mismatch")
        record.update(checker_backend="lean4_rat", lean_status="verified",
                      proof_decl_ref=proof_decl_ref, lean_file_sha256=lean_file_sha256)
    elif lean_status not in ("not_run", "failed") or proof_decl_ref is not None or lean_file_sha256 is not None:
        raise ValueError("invalid Lean status or unverified proof reference")
    else:
        record["lean_status"] = lean_status
    return record


def acknowledge_discovery_feedback_v2(feedback, *, expected_system_id=None, expected_feedback_sha256=None):
    """Consume a Lab packet without replaying a cache or modifying certificates.

    Lab @2 has no self-digest field. Check the detached SHA-256 when supplied.
    Only the producer's explicit falsifications identify rejected mechanisms.
    """
    from types import MappingProxyType
    from formalchemgen.v3.contracts.codec import canonical_json, strict_loads

    if isinstance(feedback, (str, bytes, bytearray)):
        feedback = strict_loads(feedback)
    else:
        canonical_json(feedback)  # Enforce exact JSON and the same integer budget.
    result = ingest_discovery_feedback_v2(feedback)
    if expected_system_id is not None and feedback["system_id"] != expected_system_id:
        raise ValueError("feedback system mismatch")
    digest = lab_canonical_sha256(feedback)
    if expected_feedback_sha256 is not None and digest != expected_feedback_sha256:
        raise ValueError("feedback digest mismatch")
    mechanisms = tuple(sorted({row["mechanism_class"] for row in result["falsified_mechanisms"]}))
    pairs = tuple(result["falsified_pairs"])
    witnesses = len(result["non_identifiability_witnesses"])
    if result["runtime_breach_events"]:
        action = "review_runtime_breaches"
    elif mechanisms:
        action = "revise_mechanisms"
    elif pairs:
        action = "review_incompatibilities"
    elif witnesses:
        action = "design_discriminating_experiment"
    elif result["evidence_gap_pairs"] or result["not_checked_pairs"]:
        action = "collect_evidence"
    else:
        action = "no_action"
    return MappingProxyType(dict(feedback_sha256=digest, accepted_falsified_mechanisms=mechanisms,
                                 incompatibility_pairs=pairs, non_identifiability_count=witnesses,
                                 certificates_untouched=True, recommended_next_action=action))
