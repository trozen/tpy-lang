"""A deferred (post-sema) function macro that places the analyzed binding
statement `x = 1` a second time, before `print(x)`."""
__tpy__ = {"mod": "macro"}
from tpyc.macro_api import function_macro, FunctionMacroContext


@function_macro
def late_reuse(ctx: FunctionMacroContext) -> None:
    ctx.defer_until_sema_complete(_late)


def _late(ctx) -> None:
    ctx.body.insert(-1, ctx.body[0])
