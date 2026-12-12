__tpy__ = {"mod": "macro"}
from tpyc.macro_api import CallMacroContext, Expr, ast, call_macro


@call_macro
def is_text(ctx, a=None) -> Expr:
    """`isinstance(x, str)`: `str` read as a type operand."""
    if not isinstance(ctx, CallMacroContext):
        return isinstance(ctx, str)
    return ast.call(ctx.builtin("isinstance"), [a.expr, ctx.builtin("str")])
