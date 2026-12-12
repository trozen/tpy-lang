__tpy__ = {"mod": "macro"}
# Call macros building every name through a form: a pasted argument,
# ast.fresh_tmp, ctx.module, ctx.builtin, ctx.caller_ref. Each has a CPython
# fallback computing the same value.
from tpyc.macro_api import CallMacroContext, ast, call_macro, macro_deps, types

macro_deps("ndep", ("tpy", "int64"), "struct")


def _in_caller(name):
    # Only CPython runs this: the caller's binding of `name`.
    import sys
    return sys._getframe(2).f_globals[name]


@call_macro
def both_dep(ctx=None):
    """`ndep.val() + ndep.val()` from one shared module form."""
    if not isinstance(ctx, CallMacroContext):
        import ndep
        return ndep.val() + ndep.val()
    shared = ctx.module("ndep")
    return ast.binop(ast.method_call(shared, "val", []), "+",
                     ast.method_call(shared, "val", []))


@call_macro
def lengths(ctx, a=None):
    """A clone of the pasted call with the builtin `len` as its callee."""
    if not isinstance(ctx, CallMacroContext):
        return len(ctx)
    e = ast.clone(a.expr)
    e.func = ctx.builtin("len")
    return e


@call_macro
def keep(ctx, x=None):
    """`keep(x)`: a helper whose parameter's hint has a `__`."""
    if not isinstance(ctx, CallMacroContext):
        return ctx
    v = ast.fresh_tmp("a__b")
    return ast.call(ctx.emit_function("keep2", [(v, types.int32)],
                                      types.int32, [ast.return_(ast.name(v))]),
                    [x.expr])


@call_macro
def m_keep(ctx, a=None):
    """`keep(x)`: a helper binding a local `t` of its own."""
    if not isinstance(ctx, CallMacroContext):
        return ctx
    v, t = ast.fresh_tmp("v"), ast.fresh_tmp("t")
    h = ctx.emit_function("keep", [(v, types.int32)], types.int32,
                          ast.quote("t = v\nreturn t", names={"t": t, "v": v}))
    return ast.call(h, [a.expr])


@call_macro
def doubled(ctx, a=None):
    """`x + x` from a clone of the argument."""
    if not isinstance(ctx, CallMacroContext):
        return ctx + ctx
    return ast.binop(a.expr, "+", ast.clone(a.expr))


@call_macro
def m_id(ctx, a=None):
    if not isinstance(ctx, CallMacroContext):
        return ctx
    return a.expr


@call_macro
def quoted_text(ctx=None):
    """A string literal that reads like a provisional name."""
    if not isinstance(ctx, CallMacroContext):
        return "<b:1:x>"
    return ast.quote_expr('"<b:1:x>"')


@call_macro
def iterator(ctx=None, a=None):
    if not isinstance(ctx, CallMacroContext):
        return iter(ctx)
    return ast.call(ctx.builtin("iter"), [a.expr])


@call_macro
def own_member(ctx=None):
    """`1 + three()`, `three` read off the macro's own module."""
    if not isinstance(ctx, CallMacroContext):
        return 4
    return ast.quote_expr("1 + r()",
                          names={"r": ast.field_access(ctx.module(), "three")})


@call_macro
def three(ctx=None):
    if not isinstance(ctx, CallMacroContext):
        return 3
    return ast.int_lit(3)


@call_macro
def nested_own(ctx=None):
    """`m_id(three())`, both through the own module form."""
    if not isinstance(ctx, CallMacroContext):
        return 3
    return ast.method_call(ctx.module(), "m_id",
                           [ast.method_call(ctx.module(), "three", [])])


@call_macro
def to64(ctx, a=None):
    """`tpy.int64(x)` through a name-filtered macro_deps entry."""
    if not isinstance(ctx, CallMacroContext):
        return ctx
    return ast.method_call(ctx.module("tpy"), "int64", [a.expr])


@call_macro
def call_kw(ctx=None, x=None, y=None):
    """`ndep.kf(a, k=b)` from a quote."""
    if not isinstance(ctx, CallMacroContext):
        import ndep
        return ndep.kf(ctx, k=x)
    return ast.quote_expr("m.kf(a, k=b)", names={"m": ctx.module("ndep"),
                                                 "a": x.expr, "b": y.expr})


@call_macro
def callkw(ctx=None, a=None):
    """`target(v=a)`, the caller's `target`."""
    if not isinstance(ctx, CallMacroContext):
        return _in_caller("target")(v=ctx)
    return ast.call(ctx.caller_ref("target"), [], kwargs={"v": a.expr})


@call_macro
def make_pt(ctx=None, x=None):
    if not isinstance(ctx, CallMacroContext):
        import ndep
        return ndep.Pt(ctx)
    return ast.method_call(ctx.module("ndep"), "Pt", [x.expr])


@call_macro
def m_lst(ctx=None):
    if not isinstance(ctx, CallMacroContext):
        import ndep
        return ndep.lst()
    return ast.quote_expr("d.lst()", names={"d": ctx.module("ndep")})


@call_macro
def m_opt(ctx=None):
    if not isinstance(ctx, CallMacroContext):
        import ndep
        return ndep.opt(1)
    return ast.quote_expr("d.opt(1)", names={"d": ctx.module("ndep")})


@call_macro
def m_rec(ctx=None):
    if not isinstance(ctx, CallMacroContext):
        import ndep
        return ndep.rec().n
    return ast.quote_expr("d.rec().n", names={"d": ctx.module("ndep")})


@call_macro
def unpack_effects(ctx=None):
    """`struct.unpack_from("<h", offset=offset(), buffer=buffer())`, the
    caller's two functions as keywords in that written order."""
    if not isinstance(ctx, CallMacroContext):
        import struct
        return struct.unpack_from("<h", offset=_in_caller("offset")(),
                                  buffer=_in_caller("buffer")())
    return ast.method_call(
        ctx.module("struct"), "unpack_from", [ast.str_lit("<h")],
        kwargs={"offset": ast.call(ctx.caller_ref("offset"), []),
                "buffer": ast.call(ctx.caller_ref("buffer"), [])})


@call_macro
def typed_call(ctx, x=None):
    """`ndep.id_fn[int64](x)` built as a call of an attribute."""
    if not isinstance(ctx, CallMacroContext):
        return ctx
    return ast.call(ast.field_access(ctx.module("ndep"), "id_fn"), [x.expr],
                    type_args=[types.int64])


@call_macro
def typed_method(ctx, x=None):
    """The same call built as a method call."""
    if not isinstance(ctx, CallMacroContext):
        return ctx
    return ast.method_call(ctx.module("ndep"), "id_fn", [x.expr],
                           type_args=[types.int64])


@call_macro
def get_k(ctx=None):
    """The caller's `K`."""
    if not isinstance(ctx, CallMacroContext):
        return _in_caller("K")
    return ctx.caller_ref("K")


@call_macro
def clone_arg(ctx, a=None):
    """A clone of the pasted call: still the caller's call of `get_k`."""
    if not isinstance(ctx, CallMacroContext):
        return ctx
    return ast.clone(a.expr)


@call_macro
def quote_arg(ctx, a=None):
    """The pasted call filled into a quote."""
    if not isinstance(ctx, CallMacroContext):
        return ctx + 0
    return ast.quote_expr("x + 0", names={"x": a.expr})


@call_macro
def typed_quote(ctx, x=None):
    """`ndep.id_fn[int32](x)` written in a quote (the type spelled in the
    calling module)."""
    if not isinstance(ctx, CallMacroContext):
        return ctx
    return ast.quote_expr("d.id_fn[int32](x)",
                          names={"d": ctx.module("ndep"), "x": x.expr})


@call_macro
def unpack_comp(ctx=None):
    """`[1 for _, _ in [(1, 2)]]`, a quote with no names (the parser's own
    temporary is the quote's generated name)."""
    if not isinstance(ctx, CallMacroContext):
        return [1 for _, _ in [(1, 2)]]
    return ast.quote_expr("[1 for _, _ in [(1, 2)]]")


@call_macro
def dep_size(ctx=None, fmt=None):
    """`ndep.calcsize(fmt)`: a call macro the dependency re-exports."""
    if not isinstance(ctx, CallMacroContext):
        import ndep
        return ndep.calcsize(ctx)
    return ast.method_call(ctx.module("ndep"), "calcsize", [fmt.expr])


@call_macro
def inc_lambda(ctx=None):
    """`lambda p: p + 1` built with ast.lambda_."""
    if not isinstance(ctx, CallMacroContext):
        return lambda p: p + 1
    p = ast.fresh_tmp("p")
    return ast.lambda_([p], ast.binop(ast.name(p), "+", ast.int_lit(1)))


@call_macro
def sized(ctx=None):
    """`size[int32]()` quoted over the caller's generic `size`: sema
    decides the subscript is the type argument, as for the written call."""
    if not isinstance(ctx, CallMacroContext):
        return _in_caller("size")()
    return ast.quote_expr("f[int32]()", names={"f": ctx.caller_ref("size")})


@call_macro
def each_callback(ctx, obj=None):
    """`[o.callbacks[i](1) for i in [0, 1]]`: a generated name indexes."""
    if not isinstance(ctx, CallMacroContext):
        return [ctx.callbacks[i](1) for i in [0, 1]]
    return ast.quote_expr("[o.callbacks[i](1) for i in [0, 1]]",
                          names={"o": obj.expr, "i": ast.fresh_tmp("i")})
