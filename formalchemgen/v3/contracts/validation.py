"""Semantic checks for versioned envelopes and oracle request/response pairs."""

from fractions import Fraction

from ...intervals import RatInterval, outward_round
from .candidate import check_candidate, unique
from .codec import DIGEST_FIELDS, decode_rat, self_digest, strict_loads
from .schema import check_schema
from .verdict import check_verdict


def kleene_all(atoms):
    """Conjunction of Boolean values where None represents UNKNOWN."""
    values = tuple(atoms)
    if any(v is not None and type(v) is not bool for v in values):
        raise ValueError("expected True, False or None")
    if False in values:
        return False
    return None if None in values else True


def applicability_status(rules, *, out_of_bounds=False, missing_required=False, boundary=False):
    """Reduce (severity, iterable of atom truth values) in priority order."""
    for severity, atoms in rules:
        if severity not in ("hard_ood", "boundary_warning"):
            raise ValueError("unknown rule severity")
        truth = kleene_all(atoms)
        if truth is None:
            missing_required = True
        elif truth:
            out_of_bounds |= severity == "hard_ood"
            boundary |= severity == "boundary_warning"
    if out_of_bounds:
        return "hard_ood"
    if missing_required:
        return "insufficient_evidence"
    return "boundary" if boundary else "in_domain"


def _card(card):
    if card["producer_commit_sha"] != card["source_provenance"]["producer_commit_sha"]:
        raise ValueError("producer commit mismatch")
    if card["card_ref"] != f'{card["card_id"]}@{card["version"]}':
        raise ValueError("card_ref mismatch")
    inputs, outputs = (unique(card["ports"][k], "name") for k in ("inputs", "outputs"))
    for ports in card["ports"].values():
        for port in ports:
            if "observable_scale" in port and decode_rat(port["observable_scale"]) <= 0:
                raise ValueError("nonpositive observable scale")
    domain = card["validity_domain"]
    rules = unique(domain["exclusion_rules"], "rule_id")
    unique(domain["linear_constraints"], "constraint_id")
    for key in ("continuous_bounds", "categorical_domains", "set_domains", "baseline_anchor"):
        if not domain[key].keys() <= inputs:
            raise ValueError(f"unknown input in {key}")
    for bound in domain["continuous_bounds"].values():
        if not 0 <= decode_rat(bound["boundary_margin_rel"]) < Fraction(1, 2):
            raise ValueError("invalid boundary margin")
        if min(decode_rat(bound[k]) for k in ("point_rtol", "zero_atol")) < 0:
            raise ValueError("negative domain tolerance")
        for segment in bound["segments"]:
            lo, hi = decode_rat(segment["min"]), decode_rat(segment["max"])
            if lo > hi or (lo == hi and not (segment["closed_min"] and segment["closed_max"])):
                raise ValueError("empty domain segment")
    if not card["calibration_and_uncertainty"]["discrepancy_delta"].keys() <= outputs:
        raise ValueError("unknown discrepancy target")
    for row in card["known_failure_domains"]:
        if (not set(row["affected_outputs"]) <= outputs
                or row["linked_exclusion_rule_id"] not in rules | {None}):
            raise ValueError("unknown failure domain reference")


def _request(record, card, candidate):
    if (record["hypothesis_id"] is None) != (record["candidate_sha256"] is None):
        raise ValueError("incomplete hypothesis reference")
    policy = record["evaluation_policy"]
    if min(decode_rat(policy[k]) for k in ("budget_s_per_point", "total_budget_s")) <= 0:
        raise ValueError("nonpositive evaluation budget")
    unique(record["points"], "point_id")
    if candidate is not None:
        validate_contract(candidate)
        if candidate["schema"] != "hypothesis_candidate@1" or any(
                candidate[k] != record[k] for k in ("hypothesis_id", "candidate_sha256")):
            raise ValueError("candidate mismatch")
        if not any(row["card_ref"] == record["target_card_ref"]
                   and row["card_sha256"] == record["target_card_sha256"]
                   for row in candidate["target_model_cards"]):
            raise ValueError("candidate card mismatch")
    if card is not None:
        validate_contract(card)
        if card["schema"] != "domain_model_card@1" or any(
                record["target_" + k] != card[k] for k in ("card_ref", "card_sha256")):
            raise ValueError("target card mismatch")
        if not set(record["requested_outputs"]) <= unique(card["ports"]["outputs"], "name"):
            raise ValueError("unknown requested output")
        inputs = unique(card["ports"]["inputs"], "name")
        if any(not point["inputs"].keys() <= inputs for point in record["points"]):
            raise ValueError("unknown input")


def _prediction(prediction, max_den):
    point = decode_rat(prediction["point_value"])
    radius = decode_rat(prediction["rounding_radius"])
    grid = outward_round(RatInterval.from_point(point), max_den)
    if radius != max(point - grid.lower, grid.upper - point):
        raise ValueError("incorrect rounding radius")
    bounds = prediction["uncertainty_interval"]
    method = prediction["uncertainty_method"]
    if bounds is None:
        if method != "not_provided":
            raise ValueError("missing uncertainty interval")
        return
    interval = RatInterval(decode_rat(bounds["lower"]), decode_rat(bounds["upper"]))
    if not interval.contains(grid) or max(interval.lower.denominator, interval.upper.denominator) > max_den:
        raise ValueError("invalid outward enclosure")
    if method == "rounding_only" and interval != grid:
        raise ValueError("rounding interval mismatch")


def _response(record, request, card, candidate):
    if not isinstance(request, dict) or request.get("schema") != "simulation_oracle_request@1":
        raise ValueError("a matching oracle request is required")
    validate_contract(request, card=card, candidate=candidate)
    for k in ("request_id", "request_sha256", "target_card_ref", "target_card_sha256"):
        if record[k] != request[k]:
            raise ValueError(f"{k} mismatch")
    if unique(record["results"], "point_id") != unique(request["points"], "point_id"):
        raise ValueError("point IDs do not match")
    policy = request["evaluation_policy"]
    outputs = set(request["requested_outputs"])
    if card is not None:
        rules = {rule["rule_id"]: rule["severity"] for rule in card["validity_domain"]["exclusion_rules"]}
        bindings = {port["name"]: port["unit_binding"] for port in card["ports"]["outputs"]}
        required = {port["name"] for port in card["ports"]["inputs"] if port["required"]}
        missing = {p["point_id"] for p in request["points"] if not required <= p["inputs"].keys()}
    statuses = {row["status_code"] for row in record["results"]}
    if (record["overall_status"] == "ok") != (statuses == {"ok"}):
        raise ValueError("inconsistent overall success")
    if record["overall_status"] == "all_ood_rejected" and statuses != {"ood_rejected"}:
        raise ValueError("inconsistent OOD status")
    for row in record["results"]:
        app = row["applicability"]
        status = app["ood_status"]
        allowed = app["allow_prediction"]
        if status in ("hard_ood", "insufficient_evidence") and allowed:
            raise ValueError("prediction allowed outside applicability")
        if app["indeterminate_exclusions"] and status not in ("hard_ood", "insufficient_evidence"):
            raise ValueError("indeterminate rule must block predictions")
        if app["violations"] and status != "hard_ood":
            raise ValueError("domain violations require hard_ood")
        if card is not None:
            triggered = set(app["triggered_rule_ids"])
            unknown = set(app["indeterminate_exclusions"])
            if triggered & unknown or not (triggered | unknown) <= rules.keys():
                raise ValueError("invalid exclusion references")
            if any(rules[key] == "hard_ood" for key in triggered) and status != "hard_ood":
                raise ValueError("hard exclusion ignored")
            if triggered and status == "in_domain":
                raise ValueError("boundary warning ignored")
            if row["point_id"] in missing and status not in ("hard_ood", "insufficient_evidence"):
                raise ValueError("missing required input")
        if status == "boundary" and allowed and not policy.get("allow_boundary_prediction", True):
            raise ValueError("boundary prediction disabled")
        ok = row["status_code"] == "ok"
        predictions = row["predictions"]
        if ok and not allowed:
            raise ValueError("success requires applicability")
        if set(predictions) != (outputs if ok else set()):
            raise ValueError("unexpected or missing predictions")
        if not row["envelope_consistency"].keys() <= outputs:
            raise ValueError("unknown envelope output")
        for name, pred in predictions.items():
            if card is not None and pred["unit_binding"] != bindings[name]:
                raise ValueError("prediction unit mismatch")
            _prediction(pred, policy["outward_round_max_den"])


def _verdict(record, request, response, card, candidate):
    check_verdict(record)
    digests = record["input_digests"]
    for source, schema, field in (
            (card, "domain_model_card@1", "model_card_sha256s"),
            (request, "simulation_oracle_request@1", "oracle_request_sha256s"),
            (response, "simulation_oracle_response@1", "oracle_response_sha256s")):
        if source is not None:
            if source.get("schema") != schema or source.get(DIGEST_FIELDS[schema]) not in digests[field]:
                raise ValueError(f"unbound {field}")
    if candidate is not None:
        if (candidate.get("schema") != "hypothesis_candidate@1"
                or candidate.get("hypothesis_id") != record["hypothesis_id"]
                or candidate.get("candidate_sha256") != digests["candidate_sha256"]):
            raise ValueError("unbound candidate")
    if request is not None and request.get("hypothesis_id") is not None:
        if (request["hypothesis_id"] != record["hypothesis_id"]
                or request.get("candidate_sha256") != digests["candidate_sha256"]):
            raise ValueError("request refers to a different candidate")
    if response is not None:
        validate_contract(response, request=request, card=card, candidate=candidate)
    elif request is not None:
        validate_contract(request, card=card, candidate=candidate)
    else:
        for source in (candidate, card):
            if source is not None:
                validate_contract(source)


def validate_contract(record, *, request=None, response=None, card=None, candidate=None):
    """Validate wire JSON or an exact dict. Responses require the original request."""
    if isinstance(record, (str, bytes)):
        record = strict_loads(record)
    if any(source is not None and type(source) is not dict for source in
           (request, response, card, candidate)):
        raise ValueError("expected decoded context envelopes")
    check_schema(record)
    name = record["schema"]
    if record[DIGEST_FIELDS[name]] != self_digest(record):
        raise ValueError("envelope digest mismatch")
    if name == "domain_model_card@1":
        _card(record)
    elif name == "hypothesis_candidate@1":
        check_candidate(record)
    elif name == "simulation_oracle_request@1":
        _request(record, card, candidate)
    elif name == "simulation_oracle_response@1":
        _response(record, request, card, candidate)
    elif name == "verification_verdict@1":
        _verdict(record, request, response, card, candidate)
    return record
