"""What the call-macro expander (`call_expander`) found at a call site
before analysis, kept on the call node (`TpyCallLike.site`) for sema."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from ..diagnostics import Diagnostic, SemanticError


@dataclass(frozen=True)
class ResolverSite:
    """A `@resolver_macro` site: sema types its operands and commits the
    plain call the resolver answers."""
    fn: Callable
    module: str
    name: str


@dataclass
class FailedSite:
    """A call-macro site whose expansion failed: the error and every
    diagnostic the expansion emitted before it, reported by sema only if
    it reaches the site."""
    error: SemanticError
    diagnostics: list[Diagnostic] = field(default_factory=list)


@dataclass
class HelperUse:
    """A call to a helper an expansion emitted: the helper is compiled
    only once sema reaches a call to it."""
    helper: str


# The helper a use names is a generated name in a name position.
HelperUse.LEXICAL = {"helper": "read"}
