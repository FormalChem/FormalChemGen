"""Public models and operations for composable chemical mechanisms."""

from importlib import import_module

from .schema import (
    CheckResult, DiagramArtifacts, Dimension7D, KineticModelSpec, LinearBound, Lineage,
    MechanismGraph, MechanismNode, Port, ReactionStep, ScreenReport, SimulationResult,
    SimulationTrajectoryResult, Species, VerificationResult, Wire,
    DiscoveryCandidate, DiscoveryReport, OERKineticSpec, ReactorKineticSpec,
    RepairAttemptRecord, RepairReport,
)

__version__ = "0.4.1"

# Keep the immutable models and diagram renderer usable without loading the solvers.
_OPERATIONS = {
    "LeanLibraryBackend": "lean_backend",
    "DEFAULT_V04_BACKEND": "lean_backend",
    "KNOWN_LOGICAL_MODULES": "lean_backend",
    "NH3_ALLOWED_LOGICAL_MODULES": "lean_backend",
    "detect_lean_library_backend": "lean_backend",
    "import_line": "lean_backend",
    "qualify_root_namespace": "lean_backend",
    "extract_logical_module": "lean_backend",
    "run_discovery": "discover",
    "run_nh3_discovery": "discover",
    "nh3_objectives": "discover",
    "generate_nh3_thermal_candidates": "nh3_thermal_models",
    "generate_nh3_electro_candidates": "nh3_electro_models",
    "build_nh3_thermal": "nh3_thermal_models",
    "build_nh3_electro": "nh3_electro_models",
    "NH3ThermalKineticSpec": "schema",
    "NH3ElectroKineticSpec": "schema",
    "verify_disjointness_lean_witness": "cert_nh3",
    "run_proof_repair_loop": "repair",
    "DiagnosticProofRepairer": "repair",
    "screen_mechanism": "screen",
    "addition": "mutate",
    "substitution": "mutate",
    "crossover": "mutate",
    "generate_certificate": "certificate",
    "verify_certificate": "certificate",
    "render_diagram": "diagram",
    "simulate_mechanism": "simulate",
    "polarization_sweep": "simulate",
    "AssumedConstraint": "schema",
    "CalibratedParameterSpec": "schema",
    "EmpiricalCandidateStatus": "schema",
    "EmpiricalDiscoveryOverlay": "schema",
    "OPERATING_CONDITION_PARAMS": "schema",
    "dimension_to_si_unit": "schema",
    "structural_sha256": "schema",
    "collect_multiscale_assumptions": "schema",
    "RatInterval": "intervals",
    "exp_interval": "intervals",
    "log_interval": "intervals",
    "outward_round": "intervals",
    "parse_rat": "intervals",
    "format_rat": "intervals",
    "ParameterIntervalSpec": "uncertainty",
    "ModelDiscrepancySpec": "uncertainty",
    "IntervalPrediction": "uncertainty",
    "predict_interval": "uncertainty",
    "apply_discrepancy": "uncertainty",
    "check_interval_encloses_nominal": "uncertainty",
    "lab_canonical_sha256": "lab_bridge",
    "validate_lab_contract": "lab_bridge",
    "validate_lab_bundle": "lab_bridge",
    "evaluate_empirical_verdict": "lab_bridge",
    "export_mechanism_ref": "lab_bridge",
    "export_parameter_intervals": "lab_bridge",
    "export_model_discrepancy_cert": "lab_bridge",
    "export_competing_ensemble": "lab_bridge",
    "apply_falsification_feedback": "lab_bridge",
}

__all__ = (
    "__version__", "CheckResult", "DiagramArtifacts", "Dimension7D", "KineticModelSpec",
    "LinearBound", "Lineage", "MechanismGraph", "MechanismNode", "Port", "ReactionStep",
    "ScreenReport", "SimulationResult", "SimulationTrajectoryResult", "Species",
    "VerificationResult", "Wire", "DiscoveryCandidate", "DiscoveryReport", "OERKineticSpec",
    "ReactorKineticSpec", "RepairAttemptRecord", "RepairReport", *_OPERATIONS,
)


def __getattr__(name):
    if name not in _OPERATIONS:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    operation = getattr(import_module(f".{_OPERATIONS[name]}", __name__), name)
    globals()[name] = operation
    return operation


def __dir__():
    return sorted(set(globals()).union(__all__))
