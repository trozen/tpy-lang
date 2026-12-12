__tpy__ = {"mod": "macro"}
# A macro module defining a Python `len` its expansion names through
# ctx.module().
from tpyc.macro_api import CallMacroContext, Expr, ast, call_macro


def len(v):
    return 42


@call_macro
def count(ctx, a=None) -> Expr:
    if not isinstance(ctx, CallMacroContext):
        return len(ctx)
    return ast.method_call(ctx.module(), "len", [a.expr])
