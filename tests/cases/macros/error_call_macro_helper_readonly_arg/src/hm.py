__tpy__ = {"mod": "macro"}
from tpyc.macro_api import CallMacroContext, Expr, ast, call_macro, types


@call_macro
def push(ctx, a=None) -> Expr:
    """A helper appending to its list parameter."""
    if not isinstance(ctx, CallMacroContext):
        ctx.append(9)
        return len(ctx)
    v = ast.fresh_tmp("v")
    h = ctx.emit_function("push", [(v, types.list(types.int32))], types.int32,
                          ast.quote("v.append(9)\nreturn L(v)",
                                    names={"v": v, "L": ctx.builtin("len")}))
    return ast.call(h, [a.expr])
