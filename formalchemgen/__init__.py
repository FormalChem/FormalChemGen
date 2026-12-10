"""Shared contracts for composable chemical mechanisms."""

from .schema import (
    CheckResult, DiagramArtifacts, Dimension7D, KineticModelSpec, LinearBound, Lineage,
    MechanismGraph, MechanismNode, Port, ReactionStep, ScreenReport, SimulationResult,
    SimulationTrajectoryResult, Species, VerificationResult, Wire,
)

__version__ = "0.1.0"

__all__ = (
    "__version__", "CheckResult", "DiagramArtifacts", "Dimension7D", "KineticModelSpec",
    "LinearBound", "Lineage", "MechanismGraph", "MechanismNode", "Port", "ReactionStep",
    "ScreenReport", "SimulationResult", "SimulationTrajectoryResult", "Species",
    "VerificationResult", "Wire",
)
