"""Call macros that tell whether the slot they expand at gives them a type,
and how often a call site expanded."""
__tpy__ = {"mod": "macro"}
from tpyc.macro_api import call_macro, CallMacroContext, ast, Expr, MacroArg


@call_macro
def hinted(ctx: CallMacroContext) -> Expr:
    return ast.int_lit(9 if ctx.expected_type is not None else 3)


_expanded: dict[str, int] = {}


@call_macro
def expansions(ctx: CallMacroContext, site: MacroArg) -> Expr:
    """How many times the call site labelled `site` (a string literal) has
    expanded so far, this one included."""
    key = site.expr.value
    _expanded[key] = _expanded.get(key, 0) + 1
    return ast.int_lit(_expanded[key])
