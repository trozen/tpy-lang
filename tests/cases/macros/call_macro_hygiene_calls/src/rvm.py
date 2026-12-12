__tpy__ = {"mod": "macro"}
# Macros pinning review fixes: a retargeted method clone, helper keywords
# labelled by their parameter, a helper typed by a TypeInfo, a
# helper only a losing overload candidate reaches, `first_param` at `*args`.
# Each has a CPython fallback computing the same value.
from tpyc.macro_api import (CallMacroContext, TypeInfo, ast, call_macro,
                            macro_deps, types)

macro_deps("hdep")


@call_macro
def second(ctx, arg=None):
    """`p.first[0](x)` retargeted to `p.second[0](x)`."""
    if not isinstance(ctx, CallMacroContext):
        return ctx + 10
    call = ast.clone(arg.expr)
    call.method = "second"
    return call


def _kw_helper(ctx, swapped):
    a, b = ast.fresh_tmp("a"), ast.fresh_tmp("b")
    h1 = ctx.emit_function("h1", [(a, types.int32), (b, types.int32)],
                           types.int32, ast.quote("return a * 10 + b",
                                                  names={"a": a, "b": b}))
    p = ast.fresh_tmp("p")
    kw = ({b: ast.name(p), a: ast.int_lit(0)} if swapped
          else {a: ast.name(p), b: ast.int_lit(0)})
    return ctx.emit_function("h2", [(p, types.int32)], types.int32,
                             [ast.return_(ast.call(h1, [], kwargs=kw))])


@call_macro
def kw_swap(ctx, x=None):
    """Emits `h2` passing `p` as `a`, unused, then `h2` passing it as `b`:
    two definitions, told apart by which parameter each keyword labels."""
    if not isinstance(ctx, CallMacroContext):
        return ctx
    _kw_helper(ctx, False)
    return ast.call(_kw_helper(ctx, True), [x.expr])


@call_macro
def same_typed(ctx, x=None):
    """A helper whose parameter and result types are given as a TypeInfo."""
    if not isinstance(ctx, CallMacroContext):
        return ctx
    v = ast.fresh_tmp("v")
    t = TypeInfo.from_tpy_type(types.int32)
    h = ctx.emit_function("same", [(v, t)], t,
                          ast.quote("return v", names={"v": v}))
    return ast.call(h, [x.expr])


@call_macro
def emit(ctx, n=None):
    """A helper returning `n`, one definition per value."""
    if not isinstance(ctx, CallMacroContext):
        return ctx
    h = ctx.emit_function("value", [], types.int32,
                          [ast.return_(ast.int_lit(n.expr.value))])
    return ast.call(h, [])


@call_macro
def first_name(ctx=None):
    """The name of the enclosing definition's first parameter."""
    if not isinstance(ctx, CallMacroContext):
        import inspect
        frame = inspect.currentframe().f_back
        fn = frame.f_globals[frame.f_code.co_name]
        return next(iter(inspect.signature(fn).parameters))
    p = ctx.first_param
    return ast.str_lit(p[0].name if p is not None else "missing")


@call_macro
def paste(ctx, a=None):
    """The argument itself."""
    if not isinstance(ctx, CallMacroContext):
        return ctx
    return a.expr


@call_macro
def wait_ms(ctx, n=None):
    """A helper building `hdep.Wait(n)`, its default omitted."""
    if not isinstance(ctx, CallMacroContext):
        import hdep
        return hdep.Wait(ctx).g.ms
    v = ast.fresh_tmp("v")
    h = ctx.emit_function("wait_ms", [(v, types.int32)], types.int32,
                          ast.quote("return d.Wait(v).g.ms",
                                    names={"v": v, "d": ctx.module("hdep")}))
    return ast.call(h, [n.expr])
