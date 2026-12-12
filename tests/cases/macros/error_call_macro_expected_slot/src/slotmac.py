"""A call macro that would report its destination's slot."""
__tpy__ = {"mod": "macro"}
from tpyc.macro_api import call_macro, CallMacroContext, ast, Expr


@call_macro
def slot_kind(ctx: CallMacroContext) -> Expr:
    return ast.str_lit(str(ctx.expected_slot))
