"""FormalChemGen exact set-membership inference and experiment design."""
from .canonical import PACKAGE_VERSION as __version__
from .optimize import evaluate_paired_gain

__all__ = ["__version__", "evaluate_paired_gain"]
