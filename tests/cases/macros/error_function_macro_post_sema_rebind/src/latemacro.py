"""A deferred (post-sema) function macro that renames the target of an
already-analyzed binding, `tmp = [4, 5]`, to `b`."""
__tpy__ = {"mod": "macro"}
from tpyc.macro_api import function_macro, FunctionMacroContext, VarDecl


@function_macro
def late_rename(ctx: FunctionMacroContext) -> None:
    ctx.defer_until_sema_complete(_late)


def _late(ctx) -> None:
    for stmt in ctx.body:
        if isinstance(stmt, VarDecl) and stmt.name == "tmp":
            stmt.name = "b"
