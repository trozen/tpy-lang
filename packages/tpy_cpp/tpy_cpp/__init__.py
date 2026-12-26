"""From THIR and the answers of the analysis to C++."""

from .errors import NotPrinted
from .program import Home, Source, Sources, print_program

__all__ = ["Home", "NotPrinted", "Source", "Sources", "print_program"]
