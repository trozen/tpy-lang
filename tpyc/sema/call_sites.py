"""What the call-macro expander (`call_expander`) found at a call site
before analysis, kept on the call node (`TpyCallLike.site`) for sema."""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any, Callable, ClassVar

from ..diagnostics import Diagnostic, SemanticError
from ..identity_map import Shared
from ..parse.nodes import MacroSite, TpyCallLike, fresh_copy, rewrite_tree


def _without_site(v: Any) -> Any:
    """What the expander found at an operand is not the macro's to see: a
    resolver site is shared by copies, so an edit of it reaches the program."""
    if isinstance(v, TpyCallLike):
        v.site = None
    return v


@dataclass(frozen=True)
class ResolverSite(MacroSite, Shared):
    """A `@resolver_macro` site: sema types its operands and commits the
    plain call the resolver answers."""
    saves_operands: ClassVar[bool] = True
    fn: Callable
    module: str
    name: str
    # The call's operands, `[args, kwargs]`, saved where the call is met:
    # after expansion (theirs, and that of the last macro that handed the
    # call over: `take_over` drops them), before analysis. Never changed:
    # every copy of the call shares them, and each run of the resolver gets
    # a copy.
    operands: Any = field(default=None, repr=False, compare=False)

    def saving(self, call: Any) -> 'ResolverSite':
        operands = fresh_copy([call.args, call.kwargs])
        rewrite_tree(operands, _without_site)
        return replace(self, operands=operands)


@dataclass
class FailedSite(MacroSite):
    """A call-macro site whose expansion failed: the error and every
    diagnostic the expansion emitted before it, reported by sema only if
    it reaches the site."""
    error: SemanticError
    diagnostics: list[Diagnostic] = field(default_factory=list)


@dataclass
class HelperUse(MacroSite):
    """A call to a helper an expansion emitted: the helper is compiled
    only once sema reaches a call to it."""
    helper: str


# The helper a use names is a generated name in a name position.
HelperUse.LEXICAL = {"helper": "read"}
