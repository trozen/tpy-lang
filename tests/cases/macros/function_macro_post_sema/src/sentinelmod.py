"""Function macro exercising the post-sema deferred phase.

`resolve_sentinel` runs at expansion but only schedules work: it defers a
callback via ctx.defer_until_sema_complete. The callback runs after the body
is type-checked, reads the first argument's inferred type via ctx.type_of
(impossible at expansion -- expr_types is empty there), rewrites the
`sentinel(a, b)` call to `a + b` when the arg is int32, and types the emitted
BinOp via set_expr_type so codegen sees it.

`drop_walrus` defers a callback that replaces the walrus in the body's last
statement by its value: removing a binding from the analyzed body is
accepted, unlike adding one.

`late_del` defers a callback that appends `del x`: a deletion binds no
name, so adding one is accepted.
"""
__tpy__ = {"mod": "macro"}
from tpyc.macro_api import (
    function_macro, FunctionMacroContext, ast, TpyCall, TpyName,
)


def _sentinel_calls(body):
    out = []
    for stmt in body:
        for expr in stmt.exprs():
            if (isinstance(expr, TpyCall) and isinstance(expr.func, TpyName)
                    and expr.func.name == "sentinel"):
                out.append(expr)
    return out


@function_macro
def resolve_sentinel(ctx: FunctionMacroContext) -> None:
    if _sentinel_calls(ctx.body):
        ctx.defer_until_sema_complete(_resolve)


def _resolve(ctx) -> None:
    for call in _sentinel_calls(ctx.body):
        arg0 = call.args[0]
        t = ctx.type_of(arg0)
        if t is None or not t.is_int32:
            ctx.error("post-sema macro expected an int32 first argument")
        summed = ast.binop(call.args[0], "+", call.args[1])
        ctx.set_expr_type(summed, t)
        ctx.replace_expr(call, summed)


@function_macro
def drop_walrus(ctx: FunctionMacroContext) -> None:
    ctx.defer_until_sema_complete(_drop_walrus)


def _drop_walrus(ctx) -> None:
    walrus = ctx.body[-1].expr.args[-1]
    ctx.replace_expr(walrus, walrus.value)


@function_macro
def late_del(ctx: FunctionMacroContext) -> None:
    ctx.defer_until_sema_complete(_late_del)


def _late_del(ctx) -> None:
    ctx.body.extend(ast.quote("del x"))
