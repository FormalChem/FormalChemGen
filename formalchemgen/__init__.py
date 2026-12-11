"""Public models and operations for composable chemical mechanisms."""

from importlib import import_module

from .schema import (
    CheckResult, DiagramArtifacts, Dimension7D, KineticModelSpec, LinearBound, Lineage,
    MechanismGraph, MechanismNode, Port, ReactionStep, ScreenReport, SimulationResult,
    SimulationTrajectoryResult, Species, VerificationResult, Wire,
    DiscoveryCandidate, DiscoveryReport, OERKineticSpec, ReactorKineticSpec,
    RepairAttemptRecord, RepairReport,
)

__version__ = "0.2.0"

# Keep the immutable models and diagram renderer usable without loading the solvers.
_OPERATIONS = {
    "run_discovery": "discover",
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
