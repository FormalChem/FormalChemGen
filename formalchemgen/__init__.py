"""Lazy public interface to chemical composition, certification and discovery."""
from importlib import import_module

__version__ = "1.2.0"

_exports = {
    "canonical": "CanonicalMixin check_lean_ident frozen_items items_view to_fraction",
    "units": "Dimension7D format_si_unit",
    "intervals": "Budget BudgetExceeded IntervalWork RatInterval bounded exp_interval exp_rat_bounds "
                 "format_rat log_interval log_rat_bounds outward_round parse_rat sqrt_interval",
    "krawczyk": "KrawczykBoxLeaf KrawczykResult solve_krawczyk",
    "ir": "BridgeLemma CalibratedParameterSpec CheckResult ChemicalMorphism ComposedSystem CompositionOp "
          "DiscoveryBudget DiscoveryCandidateRecord DiscoveryRun DomainConstraint EmpiricalCandidateStatus "
          "EmpiricalDiscoveryOverlay EvaluationResult HypothesisRef IntervalPrediction IntervalResidualSpec "
          "LeanApp LeanBinOp LeanConst LeanDimEq LeanForall LeanLam LeanLet LeanMemSet LeanRat LeanTendstoAtTop "
          "LeanTerm LeanVar LinearBound ModelDiscrepancySpec MonotoneEdgeSpec ParameterIntervalSpec ProofBundle "
          "ProofObligation ReactionDecl RepairAttemptRecord RepairReport ScaleLayer SpeciesDecl SystemRef TypedPort "
          "VerificationResult Wire WorkflowFeedback QuoteVerifier system_to_dict system_from_dict "
          "bundle_to_dict bundle_from_dict",
    "lean_backend": "LeanLibraryBackend detect_lean_library_backend extract_logical_module import_line "
                    "parent_namespaces qualify_root_namespace",
    "catalog": "MorphismCatalog load_default_catalog load_yaml from_morphisms",
    "compose": "seed_system seq par addition substitution substitute_node crossover subgraph_crossover ports_compatible "
               "derive_monotone_bridges",
    "physics_eval": "BUILTIN_SEMANTICS DEFAULT_CONSTANTS DEFAULT_PORT_VALUES ObjectiveSpec parse_objective_spec "
                    "evaluate_system_physics PhysicsEvaluator",
    "diagram": "DiagramArtifacts render_diagram to_json to_dot to_svg",
    "screen": "ScreenReport screen_system",
    "lean_kernel": "build_proof_bundle check_proof_source_safety generate_certificate lint_proof_lean "
                   "preflight_lean_env render_initial_proof_lean render_statement_lean resolve_formalchem_root "
                   "verify_certificate",
    "repair": "ProofStrategy LLMClient LLMProofRepairer OfflineTacticProver run_proof_repair_loop",
    "backends": "ProposerBackend SimulationBackend IntervalEvaluatorBackend ReplayLLMClient RuleBasedProposer "
                "LLMProposer RegistryEvaluatorBackend",
    "lab_bridge": "apply_falsification_feedback evaluate_empirical_verdict export_competing_ensemble "
                  "export_model_discrepancy_cert export_system_ref lab_canonical_sha256 validate_lab_bundle "
                  "validate_lab_contract ingest_discovery_feedback_v2",
    "discover": "run_discovery run_discovery_with_systems export_discovery_artifacts StructuralEvaluator",
    "llm_clients": "OpenAICompatibleClient AnthropicClient CachedLLMClient create_llm_client_from_env llm_env_status",
    "literature": "load_paper_source verify_evidence_quotes LiteratureQuoteVerifier build_system_from_extraction "
                  "compose_from_papers",
    "simulation": "detect_simulators safe_eval_formula judge_simulation run_builtin_simulation run_simulation_test "
                  "SimulationEvaluatorAdapter DEFAULT_RTOL DEFAULT_MESH_RTOL MAX_RTOL MAX_MESH_RTOL "
                  "MAX_ATTEMPTS_LIMIT DEFAULT_TIMEOUT_S MAX_SCRIPT_BYTES MAX_LOG_BYTES MAX_RESULTS_BYTES",
    "registry": "validate_registry_name list_registry publish_system load_registry_entry "
                "replay_registry_certificate export_registry_lab_sidecar",
    "supervisor": "simulation_loop supervise_discovery",
    "workflow": "doctor run_discovery_workflow run_compose_workflow run_mutate_workflow run_simulate_workflow "
                "run_registry_workflow run_draw_workflow",
}
_modules = {name: mod for mod, names in _exports.items() for name in names.split()}
_modules.update(dict.fromkeys("""
CHECK_CERT_AXIOM_AUDIT CHECK_CERT_COMPILE_FAILED CHECK_CERT_FORBIDDEN_DECL CHECK_CERT_HASH_LOCK
CHECK_CERT_IMPORT_MISMATCH CHECK_CERT_NOT_PROVED CHECK_CERT_NOT_RUN CHECK_CERT_PREFLIGHT
CHECK_CERT_PREFLIGHT_FAILED CHECK_CERT_TYPE_BINDING CHECK_CERT_VERIFIED CHECK_EVAL
CHECK_EVAL_FAILED CHECK_EVAL_NOT_RUN CHECK_EVAL_PASSED CHECK_REPAIR_EXHAUSTED
CHECK_REPAIR_TAMPER CHECK_REPAIR_TAMPER_REJECTED CHECK_REPAIR_VERIFIED CHECK_SCREEN_FEASIBLE
CHECK_SCREEN_PARAM_BOUNDS CHECK_SCREEN_PORT_TYPE CHECK_SCREEN_REJECTED
CHECK_SCREEN_SIMPLEX_STRUCTURE CHECK_SCREEN_STOICHIOMETRY CHECK_SCREEN_Z3_LINEAR_FEASIBILITY
STATUS_CERT_AXIOM_AUDIT STATUS_CERT_COMPILE_FAILED STATUS_CERT_FORBIDDEN_DECL
STATUS_CERT_HASH_LOCK STATUS_CERT_IMPORT_MISMATCH STATUS_CERT_NOT_PROVED STATUS_CERT_NOT_RUN
STATUS_CERT_PREFLIGHT_FAILED STATUS_CERT_TYPE_BINDING STATUS_CERT_VERIFIED STATUS_EVAL_FAILED
STATUS_EVAL_NOT_RUN STATUS_EVAL_PASSED STATUS_REPAIR_EXHAUSTED STATUS_REPAIR_TAMPER_REJECTED
STATUS_REPAIR_VERIFIED STATUS_SCREEN_FEASIBLE STATUS_SCREEN_REJECTED
""".split(), "ir"))
_modules.update(dict.fromkeys("""
DIM_ACTION DIM_AMOUNT DIM_AREA DIM_CHARGE DIM_CONCENTRATION DIM_CONDUCTANCE DIM_CURRENT
DIM_CURRENT_DENSITY DIM_DIFFUSIVITY DIM_ENERGY DIM_ENTROPY DIM_FLUX DIM_LENGTH
DIM_LUMINOUS_INTENSITY DIM_MASS DIM_MOLAR_CHARGE DIM_MOLAR_ENERGY DIM_MOLAR_ENTROPY DIM_ONE
DIM_POTENTIAL DIM_PRESSURE DIM_RATE_FIRST_ORDER DIM_RATE_SECOND_ORDER DIM_REACTION_RATE
DIM_RECIPROCAL_AMOUNT DIM_TEMPERATURE DIM_TIME DIM_VISCOSITY DIM_VOLUME
""".split(), "units"))
__all__ = sorted((*_modules, "__version__"))


def __getattr__(name):
    if name in _exports:
        return import_module("." + name, __name__)
    if name not in _modules:
        raise AttributeError(name)
    value = getattr(import_module("." + _modules[name], __name__), name)
    globals()[name] = value
    return value


def __dir__():
    return sorted(set(globals()) | set(__all__))
