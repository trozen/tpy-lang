"""A deferred (post-sema) function macro that replaces the argument of the
body's last call by a walrus, `(y := 3)`, in the already-analyzed body."""
__tpy__ = {"mod": "macro"}
from tpyc.macro_api import function_macro, FunctionMacroContext, ast


@function_macro
def late_walrus(ctx: FunctionMacroContext) -> None:
    ctx.defer_until_sema_complete(_late)


def _late(ctx) -> None:
    arg = ctx.body[-1].expr.args[-1]
    ctx.replace_expr(arg, ast.quote_expr("(y := 3)"))
