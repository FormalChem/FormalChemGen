"""FormalChemGen exact set-membership inference and experiment design."""
from .canonical import PACKAGE_VERSION as __version__
from .io_spec import compile_formula, init_project, load_project, run_project
from .optimize import evaluate_paired_gain

_V3_EXPORTS = ("verify_candidate_workflow", "discover_mechanisms_workflow", "oed_design_workflow",
               "validate_candidate", "select_discriminative_design")

__all__ = ["__version__", "evaluate_paired_gain", "compile_formula", "init_project", "load_project",
           "run_project", *_V3_EXPORTS]


def __getattr__(name):
    # Keep v2 imports independent of v3 schema discovery.
    if name in _V3_EXPORTS:
        from formalchemgen.v3 import workflow
        return getattr(workflow, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
