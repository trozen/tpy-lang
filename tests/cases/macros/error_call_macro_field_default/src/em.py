__tpy__ = {"mod": "macro"}
# `twice(x)`: a helper doubling `x`.
from tpyc.macro_api import CallMacroContext, ast, call_macro, types


@call_macro
def twice(ctx, x=None):
    if not isinstance(ctx, CallMacroContext):
        return ctx * 2
    v = ast.fresh_tmp("v")
    h = ctx.emit_function("twice", [(v, types.int32)], types.int32,
                          ast.quote("return v * 2", names={"v": v}))
    return ast.call(h, [x.expr])
