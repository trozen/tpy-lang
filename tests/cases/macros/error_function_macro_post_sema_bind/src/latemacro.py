"""A deferred (post-sema) function macro that splices `b = c` as an
assignment node (`ast.assign`) into the already-analyzed body."""
__tpy__ = {"mod": "macro"}
from tpyc.macro_api import function_macro, FunctionMacroContext, ast


@function_macro
def late_assign(ctx: FunctionMacroContext) -> None:
    ctx.defer_until_sema_complete(_late)


def _late(ctx) -> None:
    ctx.body.insert(1, ast.assign(ast.name("b"), ast.name("c")))
