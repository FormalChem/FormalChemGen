"""Immutable contracts shared by composition, screening, verification and discovery."""
from __future__ import annotations

from dataclasses import dataclass, field, make_dataclass, replace
from fractions import Fraction
import re
from functools import cache, partial
from typing import Annotated, Literal, TypeVar, get_type_hints

from .canonical import CanonicalMixin, check_lean_ident, freeze_as, frozen_items
from .intervals import Budget, RatInterval
from .units import Dimension7D

STATUS_SCREEN_FEASIBLE = "linear_relaxation_feasible"
STATUS_SCREEN_REJECTED = "rejected_by_screen"
STATUS_CERT_VERIFIED = "certificate_verified"
STATUS_CERT_NOT_RUN = STATUS_EVAL_NOT_RUN = "not_run"
STATUS_CERT_PREFLIGHT_FAILED = "rejected_by_preflight"
STATUS_CERT_IMPORT_MISMATCH = "rejected_by_import_mismatch"
STATUS_CERT_HASH_LOCK = "rejected_by_hash_lock"
STATUS_CERT_COMPILE_FAILED = "rejected_by_lean_compile"
STATUS_CERT_FORBIDDEN_DECL = "rejected_by_forbidden_statement_decl"
STATUS_CERT_TYPE_BINDING = "rejected_by_type_binding"
STATUS_CERT_AXIOM_AUDIT = "rejected_by_axiom_audit"
STATUS_CERT_NOT_PROVED = "not_proved"
STATUS_REPAIR_VERIFIED = "repaired_verified"
STATUS_REPAIR_EXHAUSTED = "repair_exhausted"
STATUS_REPAIR_TAMPER_REJECTED = "rejected_statement_tamper"
STATUS_EVAL_PASSED = "evaluation_passed"
STATUS_EVAL_FAILED = "evaluation_failed"
CHECK_SCREEN_PORT_TYPE = "screen:port_type"
CHECK_SCREEN_STOICHIOMETRY = "screen:stoichiometry"
CHECK_SCREEN_SIMPLEX_STRUCTURE = "screen:simplex_structure"
CHECK_SCREEN_PARAM_BOUNDS = "screen:param_bounds"
CHECK_SCREEN_Z3_LINEAR_FEASIBILITY = "screen:z3_linear_feasibility"
CHECK_CERT_PREFLIGHT = "certificate:preflight"
CHECK_CERT_IMPORT_MISMATCH = "certificate:import_mismatch"
CHECK_CERT_HASH_LOCK = "certificate:statement_hash_mismatch"
CHECK_CERT_COMPILE_FAILED = "certificate:compile_failed"
CHECK_CERT_FORBIDDEN_DECL = "certificate:forbidden_statement_decl"
CHECK_CERT_TYPE_BINDING = "certificate:type_binding_mismatch"
CHECK_CERT_AXIOM_AUDIT = "certificate:axiom_audit_failed"
CHECK_CERT_NOT_PROVED = "certificate:not_proved"
CHECK_REPAIR_TAMPER = "repair:statement_tamper"
CHECK_EVAL = "evaluation:result"

for _status in tuple(k[7:] for k in globals() if k.startswith("STATUS_")):
    _group, _suffix = _status.lower().split("_", 1)
    globals().setdefault("CHECK_" + _status, f"{'certificate' if _group == 'cert' else _group}:{_suffix}")

def _domain_tag(name):
    if type(name) is not str or not re.fullmatch(r"[a-z][a-z0-9_.-]*", name):
        raise ValueError("invalid domain tag")
    return name
_Tag = Annotated[str, _domain_tag]

def _fqn(name):
    if type(name) is not str:
        raise ValueError("expected a qualified declaration name")
    return ".".join(check_lean_ident(part, forbid_prefixes=()) for part in name.split("."))

_Ident = Annotated[str, check_lean_ident]
_Fqn = Annotated[str, _fqn]
_T = TypeVar("_T")
_Items = Annotated[tuple[tuple[str, _T], ...], frozen_items]
_Strings = tuple[str, ...]
_Modules = tuple[_Fqn, ...]
_Direction = Literal["increasing", "decreasing"]
_Domain = Literal["univ", "Ioi_zero", "Ioo_zero_one", "Ioc_zero_one", "rat_interval"]
_Basis = Literal["literature", "fitted", "assumed"]
ScaleLayer = Literal["electronic_dft", "elementary_surface", "microkinetic_network", "reactor_continuum"]
_record = partial(dataclass, frozen=True, slots=True)
_types = cache(partial(get_type_hints, include_extras=True))

class _Record(CanonicalMixin):
    __slots__ = ()
    def __post_init__(self):
        for name, annotation in _types(type(self)).items():
            object.__setattr__(self, name, freeze_as(annotation, getattr(self, name)))
        self._validate()

    def _validate(self):
        pass

def _schema(name, base=_Record, /, **columns):
    """Create the same frozen record for contracts consisting entirely of fields."""
    specs = [(key, *spec) if isinstance(spec, tuple) else (key, spec) for key, spec in columns.items()]
    return make_dataclass(name, specs, bases=(base,), namespace={"__module__": __name__},
                          frozen=True, slots=True)

class _Term(_Record):
    __slots__ = ()
    def to_canonical_dict(self):
        return {"node": type(self).__name__, **super().to_canonical_dict()}
@_record
class LeanVar(_Term):
    name: _Ident
    def render(self): return self.name
@_record
class LeanConst(_Term):
    fqn: _Fqn
    def render(self): return self.fqn
@_record
class LeanRat(_Term):
    p: int
    q: int = 1
    def _validate(self):
        if not self.q:
            raise ValueError("zero literal denominator")
        value = Fraction(self.p, self.q)
        object.__setattr__(self, "p", value.numerator)
        object.__setattr__(self, "q", value.denominator)
    def render(self): return f"({self.p})" if self.q == 1 else f"({self.p} / {self.q} : ℚ)"
@_record
class LeanApp(_Term):
    fn: LeanTerm
    args: tuple[LeanTerm, ...]
    def render(self): return "(" + " ".join(t.render() for t in (self.fn, *self.args)) + ")"
@_record
class LeanBinOp(_Term):
    op: Literal["+", "-", "*", "/", "^", "=", "<", "≤", ">", "≥", "∧", "∨", "↔", "→"]
    lhs: LeanTerm
    rhs: LeanTerm
    def render(self): return f"({self.lhs.render()} {self.op} {self.rhs.render()})"
@_record
class LeanLam(_Term):
    binders: tuple[tuple[_Ident, LeanTerm], ...]
    body: LeanTerm
    def _validate(self):
        if not self.binders:
            raise ValueError("a binder is required")
    def _binders(self): return " ".join(f"({n} : {t.render()})" for n, t in self.binders)
    def render(self): return f"(fun {self._binders()} => {self.body.render()})"
@_record
class LeanForall(LeanLam):
    def render(self): return f"(∀ {self._binders()}, {self.body.render()})"
@_record
class LeanLet(_Term):
    name: _Ident
    val: LeanTerm
    body: LeanTerm
    def render(self): return f"(let {self.name} := {self.val.render()}; {self.body.render()})"
@_record
class LeanDimEq(_Term):
    lhs: Dimension7D
    rhs: Dimension7D
    def render(self): return f"({self.lhs.to_lean_expr()} = {self.rhs.to_lean_expr()})"
@_record
class LeanTendstoAtTop(_Term):
    fn: LeanTerm
    limit: LeanTerm
    def render(self): return f"(Filter.Tendsto {self.fn.render()} Filter.atTop (nhds {self.limit.render()}))"
@_record
class LeanMemSet(_Term):
    value: LeanTerm
    kind: Literal["Ioi", "Ioo", "Ioc", "Icc"]
    lower: LeanTerm
    upper: LeanTerm | None = None
    def _validate(self):
        if (self.kind == "Ioi") != (self.upper is None):
            raise ValueError("invalid interval endpoint count")
    def render(self):
        upper = "" if self.upper is None else " " + self.upper.render()
        return f"({self.value.render()} ∈ Set.{self.kind} {self.lower.render()}{upper})"

LeanTerm = (LeanVar | LeanConst | LeanRat | LeanApp | LeanBinOp | LeanLam | LeanForall | LeanLet
            | LeanDimEq | LeanTendstoAtTop | LeanMemSet)

@_record
class LinearBound(_Record):
    lower: Fraction | None = None
    upper: Fraction | None = None
    strict_lower: bool = False
    strict_upper: bool = False
    def contains(self, value):
        x = freeze_as(Fraction, value)
        return ((self.lower is None or x > self.lower or x == self.lower and not self.strict_lower)
                and (self.upper is None or x < self.upper or x == self.upper and not self.strict_upper))
TypedPort = _schema("TypedPort",
    name=str, direction=Literal["in", "out"], quantity_kind=str, dimension=Dimension7D, carrier=str,
    bounds=LinearBound, required=(bool, True))

_ELEMENTS = frozenset(("H He Li Be B C N O F Ne Na Mg Al Si P S Cl Ar K Ca Sc Ti V Cr Mn Fe Co Ni Cu Zn "
    "Ga Ge As Se Br Kr Rb Sr Y Zr Nb Mo Tc Ru Rh Pd Ag Cd In Sn Sb Te I Xe Cs Ba La Ce Pr Nd Pm Sm "
    "Eu Gd Tb Dy Ho Er Tm Yb Lu Hf Ta W Re Os Ir Pt Au Hg Tl Pb Bi Po At Rn Fr Ra Ac Th Pa U Np Pu "
    "Am Cm Bk Cf Es Fm Md No Lr Rf Db Sg Bh Hs Mt Ds Rg Cn Nh Fl Mc Lv Ts Og").split())
def _composition(entries):
    pairs = frozen_items(entries)
    if any(k not in _ELEMENTS or type(v) is not int or v < 1 for k, v in pairs):
        raise ValueError("expected element symbols and positive atom counts")
    return pairs
SpeciesDecl = _schema("SpeciesDecl",
    name=str, phase=str, composition=Annotated[tuple[tuple[str, int], ...], _composition], sites=(int, 0), charge=(int, 0))
ReactionDecl = _schema("ReactionDecl",
    name=str, reactants=_Items[int], products=_Items[int], rate_law=(str, ""),
    param_names=(_Strings, ()), reversible=(bool, True))

class _Calibration(_Record):
    __slots__ = ()
    def _validate(self):
        if self.lower is not None and self.upper is not None and self.upper < self.lower:
            raise ValueError("reversed calibration bounds")
CalibratedParameterSpec = _schema("CalibratedParameterSpec", _Calibration,
    parameter=str, unit=str, basis=_Basis, provenance=str, lower=(Fraction | None, None),
    upper=(Fraction | None, None))

DomainConstraint = _schema("DomainConstraint",
    constraint_id=str, kind=Literal["affine_le", "affine_eq", "simplex_pool", "conservation", "theorem_assumption"],
    terms=(_Items[Fraction], ()), rhs=(Fraction, Fraction(0)), strict=(bool, False),
    scale_layer=(ScaleLayer, "elementary_surface"),
    source_kind=(Literal["derived_theorem", "modeling_assumption", "conservation_law"], "modeling_assumption"),
    chemlib_ref=(str | None, None), description=(str, ""))
Wire = _schema("Wire",
    source_node=str, source_port=str, target_node=str, target_port=str, carrier=str)
HypothesisRef = _schema("HypothesisRef",
    name=_Ident, expr_kind=Literal["pos", "lt", "mem_Ioi", "mem_Ioo", "mem_Ioc", "is_solution", "continuous_on", "declared"],
    target_var=_Ident, discharge=Literal["port_bound", "declared_constraint", "parent_discharged"],
    lean_prop=(LeanTerm | None, None))

@_record
class MonotoneEdgeSpec(_Record):
    edge_id: str
    source_port: str
    target_port: str
    varying_param: _Ident
    fixed_parameters: Annotated[tuple[tuple[_Ident, str], ...], frozen_items]
    comparison: Literal["pointwise_lt", "fun_strictMono", "fun_strictAnti", "fun_strictMonoOn", "fun_strictAntiOn"]
    direction: _Direction
    domain_kind: _Domain
    domain_bounds: RatInterval | None = None
    codomain_kind: Literal["univ", "Ioi_zero", "Ioo_zero_one"] = "univ"
    codomain_lemma_fqn: str | None = None
    hypotheses: tuple[HypothesisRef, ...] = ()
    theorem_fqn: str | None = None
    chainable: bool = True
    not_chainable_reason: str | None = None
    def _validate(self):
        if self.comparison != "pointwise_lt" and ("Mono" in self.comparison) != (self.direction == "increasing"):
            raise ValueError("comparison disagrees with the declared direction")
        for fqn in (self.codomain_lemma_fqn, self.theorem_fqn):
            if fqn is not None: _fqn(fqn)
        if (self.domain_kind == "rat_interval") != (self.domain_bounds is not None):
            raise ValueError("rational domains require exactly one interval")
        if self.chainable == bool(self.not_chainable_reason) or (self.chainable and self.theorem_fqn is None):
            raise ValueError("invalid chainable or theorem_fqn configuration")

BridgeLemma = _schema("BridgeLemma",
    bridge_id=str, theorem_name=_Ident, chain_node_ids=_Strings,
    edge_specs=tuple[MonotoneEdgeSpec, ...], net_direction=_Direction,
    effective_domain=Literal["univ", "Ioi_zero", "Ioo_zero_one", "rat_interval"],
    imported_modules=_Modules, wrapper_statement=LeanTerm, wrapper_proof_steps=_Strings)

@_record
class ProofObligation(_Record):
    obligation_id: str
    theorem_name: _Ident
    lean_statement: LeanTerm
    tier: Literal["structural", "emergent_auto", "emergent_ref"]
    kind: str
    required_modules: _Modules
    hint_tactics: _Strings = ()
    statement_name: str = field(init=False)
    def __post_init__(self):
        object.__setattr__(self, "statement_name", f"{self.theorem_name}_stmt")
        _Record.__post_init__(self)

class _Obligations(_Record):
    __slots__ = ()
    @property
    def required_theorems(self):
        return tuple((o.theorem_name, o.statement_name) for o in self.obligations)
    def _validate(self):
        names = [name for pair in self.required_theorems for name in pair]
        if len(set(names)) != len(names):
            raise ValueError("duplicate theorem or statement identifier")
    def to_canonical_dict(self):
        return {**super().to_canonical_dict(), "required_theorems": [list(p) for p in self.required_theorems]}

ProofBundle = _schema("ProofBundle", _Obligations, module_prefix=_Ident, obligations=tuple[ProofObligation, ...],
    imported_modules=(_Modules, ()), bridges=(tuple[BridgeLemma, ...], ()))
CheckResult = _schema("CheckResult",
    check_id=str, passed=bool, message=str, details=(_Items[str], ()))

class _Verification(_Record):
    __slots__ = ()
    def _validate(self):
        if self.status == STATUS_CERT_VERIFIED and not self.canonical_regeneration_verified:
            raise ValueError("verified status requires canonical statement regeneration")
VerificationResult = _schema("VerificationResult", _Verification,
    status=str, failed_check_id=str | None, checks=tuple[CheckResult, ...],
    statement_sha256=(str, ""), verified_theorems=(_Strings, ()),
    axioms_by_theorem=(_Items[_Strings], ()), system_sha256=(str, ""), elapsed_sec=(Fraction, 0),
    canonical_regeneration_verified=(bool, False))
RepairAttemptRecord = _schema("RepairAttemptRecord",
    attempt=int, proof_sha256=str, statement_sha256_unchanged=bool, manifest_sha256_unchanged=bool,
    verification_status=str, failed_check_id=str | None, diagnostic_excerpt=str)
RepairReport = _schema("RepairReport",
    status=str, statement_sha256=str, attempts=tuple[RepairAttemptRecord, ...],
    final_verification=VerificationResult)
ChemicalMorphism = _schema("ChemicalMorphism",
    morphism_id=str, label=str, domain_tag=_Tag, chemlib_modules=_Modules, chemlib_symbols=_Modules,
    inputs=tuple[TypedPort, ...], outputs=tuple[TypedPort, ...],
    parameters=(tuple[CalibratedParameterSpec, ...], ()),
    constraints=(tuple[DomainConstraint, ...], ()), reactions=(tuple[ReactionDecl, ...], ()),
    obligations=(tuple[ProofObligation, ...], ()), semantics_ref=(str | None, None),
    monotone_edges=(tuple[MonotoneEdgeSpec, ...], ()))
CompositionOp = _schema("CompositionOp",
    op_kind=Literal["seed", "seq", "par", "loop", "addition", "substitution", "crossover"],
    parent_hashes=_Strings, changed_node_ids=_Strings, summary=str)
IntervalResidualSpec = _schema("IntervalResidualSpec",
    state_layout=_Strings, param_layout=_Strings, observable_names=_Strings, evaluator_ref=str)

@_record
class ComposedSystem(_Record):
    name: str
    domain_tag: _Tag
    nodes: _Items[ChemicalMorphism]
    wires: tuple[Wire, ...]
    species: tuple[SpeciesDecl, ...] = ()
    parameter_values: _Items[Fraction] = ()
    parameter_bounds: _Items[LinearBound] = ()
    system_constraints: tuple[DomainConstraint, ...] = ()
    lineage: CompositionOp = CompositionOp("seed", (), (), "initial")
    interval_spec: IntervalResidualSpec | None = None
    bridges: tuple[BridgeLemma, ...] = ()
    def structural_sha256(self):
        wires = tuple(sorted(self.wires, key=Wire.canonical_json))
        return replace(self, name="", lineage=CompositionOp("seed", (), (), ""),
                       parameter_values=(), wires=wires).canonical_sha256()
SystemRef = _schema("SystemRef", _Obligations,
    system_sha256=str, spec_sha256=str, domain_tag=_Tag, name=str, module_prefix=_Ident,
    obligations=tuple[ProofObligation, ...], screen_status=str, cert_status=str,
    producer_version=str)

@_record
class ParameterIntervalSpec(_Record):
    parameter: str
    lower: Fraction
    upper: Fraction
    unit: str
    basis: _Basis
    provenance: str
    def _validate(self): RatInterval(self.lower, self.upper)

@_record
class ModelDiscrepancySpec(_Record):
    delta_bound: Fraction
    delta_semantics: Literal["observable_residual", "vector_field_bound"]
    delta_space: Literal["linear", "log"]
    observable_quantity: str
    observable_unit: str
    domain_note: str
    initial_bound_d0: Fraction | None = None
    trajectory_bound_dX: Fraction | None = None
    input_bound_dU: Fraction | None = None
    lipschitz_Lx: Fraction | None = None
    lipschitz_Lu: Fraction | None = None
    def _validate(self):
        bounds = (self.initial_bound_d0, self.trajectory_bound_dX, self.input_bound_dU,
                  self.lipschitz_Lx, self.lipschitz_Lu)
        if self.delta_bound < 0 or any((b is not None) != (self.delta_semantics == "vector_field_bound")
                                       or b is not None and b < 0 for b in bounds):
            raise ValueError("invalid model discrepancy bounds")

@_record
class IntervalPrediction(_Record):
    observable_quantity: str
    observable_unit: str
    operating_condition: _Items[RatInterval]
    model_lower: Fraction
    model_upper: Fraction
    total_lower: Fraction
    total_upper: Fraction
    delta_bound: Fraction
    delta_semantics: str
    delta_space: str
    parameter_box_width: Fraction
    discrepancy_width_increment: Fraction
    def _validate(self):
        if not self.total_lower <= self.model_lower <= self.model_upper <= self.total_upper:
            raise ValueError("total bounds must enclose the model interval")
        if min(self.delta_bound, self.parameter_box_width, self.discrepancy_width_increment) < 0:
            raise ValueError("negative discrepancy or width")
EvaluationResult = _schema("EvaluationResult",
    status=str, checks=(tuple[CheckResult, ...], ()), objectives=(_Items[Fraction], ()),
    predictions=(tuple[IntervalPrediction, ...], ()))

@_record
class DiscoveryBudget(_Record):
    max_rounds: int = 4
    max_candidates: int = 64
    max_lean_compiles: int = 32
    max_repair_attempts: int = 3
    max_wall_sec: Fraction = Fraction(300)
    interval_budget: Budget = Budget()
    def _validate(self):
        if min(self.max_rounds, self.max_candidates, self.max_lean_compiles,
               self.max_repair_attempts, self.max_wall_sec) < 0:
            raise ValueError("negative discovery budget")

DiscoveryCandidateRecord = _schema("DiscoveryCandidateRecord",
    system_sha256=str, structural_sha256=str, lineage=CompositionOp, screen_status=str,
    cert_status=(str, STATUS_CERT_NOT_RUN), eval_status=(str, STATUS_EVAL_NOT_RUN),
    objectives=(_Items[Fraction], ()))
DiscoveryRun = _schema("DiscoveryRun",
    run_id=str, budget=DiscoveryBudget, total_proposed=int, unique_topologies=int,
    pruned_by_screen=int, cert_verified_count=int, evaluated_count=int,
    stop_reason=Literal["completed", "max_rounds", "max_candidates", "max_lean_compiles", "wall_clock"],
    objective_directions=_Items[Literal["maximize", "minimize"]],
    candidates=tuple[DiscoveryCandidateRecord, ...], pareto_front=_Strings)
EmpiricalCandidateStatus = _schema("EmpiricalCandidateStatus",
    system_ref_id=str,
    status=Literal["falsified_hard_bound", "inconsistent_at_coverage", "claimed_falsified_unverified", "consistent", "not_evaluated"],
    cert_status=(str | None, None))
EmpiricalDiscoveryOverlay = _schema("EmpiricalDiscoveryOverlay",
    domain_tag=_Tag, source_schema=str, witness_conditions=_Items[_Items[str]],
    candidate_statuses=tuple[EmpiricalCandidateStatus, ...], falsified_hard_bound_ids=_Strings,
    inconsistent_at_coverage_ids=_Strings, claimed_unverified_ids=_Strings, surviving_ids=_Strings,
    certificates_untouched=(Literal[True], True))
