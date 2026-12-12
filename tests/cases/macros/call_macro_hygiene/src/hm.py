__tpy__ = {"mod": "macro"}
# Macros whose expansions bind names or refer to the caller. Each has a
# CPython fallback that computes the same value.
from tpyc.macro_api import CallMacroContext, Expr, ast, call_macro, macro_deps, types

macro_deps("hdep", ("hnames", "twice"))


@call_macro
def twice_list(ctx, a=None) -> Expr:
    """`[x for i in range(2)]`: `i` is the expansion's own binder."""
    if not isinstance(ctx, CallMacroContext):
        return [ctx, ctx]
    e = ast.quote_expr("[0 for i in r(2)]",
                       names={"i": ast.fresh_tmp("i"),
                              "r": ctx.builtin("range")})
    e.element_expr = a.expr
    return e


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
def doubled(ctx, a=None) -> Expr:
    """`x + x` built from a clone of the argument: still the caller's `x`."""
    if not isinstance(ctx, CallMacroContext):
        return ctx + ctx
    return ast.binop(a.expr, "+", ast.clone(a.expr))


@call_macro
def show_tag(ctx=None) -> Expr:
    """The innermost enclosing definition's first parameter's `tag`."""
    if not isinstance(ctx, CallMacroContext):
        import sys
        f = sys._getframe(1)
        return next(iter(f.f_locals.values())).tag
    ref, _t = ctx.first_param
    return ast.field_access(ref, "tag")


@call_macro
def peek_tag(ctx=None) -> Expr:
    """Asks for the first parameter but does not use it: a literal."""
    if not isinstance(ctx, CallMacroContext):
        return "peek"
    ctx.first_param
    return ast.str_lit("peek")


@call_macro
def count_len(ctx, a=None) -> Expr:
    """`len(x)`: a builtin the macro names."""
    if not isinstance(ctx, CallMacroContext):
        return len(ctx)
    return ast.call(ctx.builtin("len"), [a.expr])


@call_macro
def is_list(ctx, a=None) -> Expr:
    """`isinstance(x, list)`: `list` read as a value."""
    if not isinstance(ctx, CallMacroContext):
        return isinstance(ctx, list)
    return ast.call(ctx.builtin("isinstance"), [a.expr, ctx.builtin("list")])


@call_macro
def say(ctx, a=None) -> Expr:
    """`print(x)`."""
    if not isinstance(ctx, CallMacroContext):
        return print(ctx)
    return ast.call(ctx.builtin("print"), [a.expr])


@call_macro
def caller_count(ctx=None) -> Expr:
    """The caller module's unannotated `COUNT`, through ctx.caller_ref()."""
    if not isinstance(ctx, CallMacroContext):
        import sys
        return sys._getframe(1).f_globals["COUNT"]
    return ctx.caller_ref("COUNT")


_cached = None


@call_macro
def dep_ten(ctx=None) -> Expr:
    """`hdep.ten()` from an AST the macro caches across calls."""
    global _cached
    if not isinstance(ctx, CallMacroContext):
        import hdep
        return hdep.ten()
    if _cached is None:
        _cached = ast.quote_expr("d.ten()", names={"d": ctx.module("hdep")})
    return _cached


@call_macro
def dep_name(ctx, a=None) -> Expr:
    """`twice(x)` from a name-filtered macro_deps entry."""
    if not isinstance(ctx, CallMacroContext):
        import hnames
        return hnames.twice(ctx)
    return ast.method_call(ctx.module("hnames"), "twice", [a.expr])


@call_macro
def bump_helper(ctx, a=None) -> Expr:
    """A helper whose body binds a local of its own."""
    if not isinstance(ctx, CallMacroContext):
        return ctx + 1
    v = ast.fresh_tmp("v")
    n = ctx.emit_function("bump", [(v, types.int32)], types.int32,
                          ast.quote("x = v + 1\nreturn x",
                                    names={"x": ast.fresh_tmp("x"), "v": v}))
    return ast.call(n, [a.expr])


@call_macro
def const_of(ctx, a=None) -> Expr:
    """A helper per literal: equal definitions share one, and one only an
    arm sema decides dead uses reserves nothing."""
    if not isinstance(ctx, CallMacroContext):
        return ctx
    n = ctx.emit_function("const", [], types.int32,
                          [ast.return_(ast.int_lit(a.expr.value))])
    return ast.call(n)


@call_macro
def pick_n(ctx, a=None) -> Expr:
    """`x.n` over the pasted `x`: a caller parameter named like a macro_deps
    module stays the caller's."""
    if not isinstance(ctx, CallMacroContext):
        return ctx.n
    return ast.field_access(a.expr, "n")


@call_macro
def dep_twice(ctx=None) -> Expr:
    """`hdep.ten() + hdep.ten()` built from one shared `hdep` node."""
    if not isinstance(ctx, CallMacroContext):
        import hdep
        return hdep.ten() + hdep.ten()
    shared = ctx.module("hdep")
    return ast.binop(ast.method_call(shared, "ten", []), "+",
                     ast.method_call(shared, "ten", []))


@call_macro
def dep_scopes(ctx=None) -> Expr:
    """One generated name as a comprehension's variable and its element
    beside the module root: `hdep.ten() + len([h for h in [2, 4]])`."""
    if not isinstance(ctx, CallMacroContext):
        import hdep
        return hdep.ten() + len([h for h in [2, 4]])
    h = ast.fresh_tmp("hdep")
    comp = ast.quote_expr("[h for h in [2, 4]]", names={"h": h})
    return ast.binop(ast.method_call(ctx.module("hdep"), "ten", []), "+",
                     ast.call(ctx.builtin("len"), [comp]))


@call_macro
def dep_all(ctx=None) -> Expr:
    """A module constant, a class constant, a static method, a list element
    and a function of a macro_deps module."""
    if not isinstance(ctx, CallMacroContext):
        import hdep
        return hdep.K + hdep.C.V + hdep.C.sm() + hdep.xs[0] + hdep.ten()
    return ast.quote_expr(
        "hdep.K + hdep.C.V + hdep.C.sm() + hdep.xs[0] + hdep.ten()",
        names={"hdep": ctx.module("hdep")})


@call_macro
def len_shadowed_by_comp(ctx=None) -> Expr:
    """`len([len for len in [2, 4, 6]])`: the comprehension's variable is
    a generated name spelled from the hint `len`; the call is the
    builtin."""
    if not isinstance(ctx, CallMacroContext):
        return len([len for len in [2, 4, 6]])
    return ast.quote_expr("L([v for v in [2, 4, 6]])",
                          names={"L": ctx.builtin("len"),
                                 "v": ast.fresh_tmp("len")})


@call_macro
def clone_len(ctx, a=None) -> Expr:
    """A clone of the pasted call with its callee replaced by `len`: the
    replacement is macro-built."""
    if not isinstance(ctx, CallMacroContext):
        return len(ctx)
    e = ast.clone(a.expr)
    e.func = ctx.builtin("len")
    return e


@call_macro
def clone_plus_one(ctx, a=None) -> Expr:
    """A clone of a built `x + 1` over the pasted `x`."""
    if not isinstance(ctx, CallMacroContext):
        return ctx + 1
    return ast.clone(ast.binop(a.expr, "+", ast.int_lit(1)))


@call_macro
def five(ctx=None) -> Expr:
    """A helper call, whatever the caller binds."""
    if not isinstance(ctx, CallMacroContext):
        return 5
    n = ctx.emit_function("five", [], types.int32,
                          [ast.return_(ast.int_lit(5))])
    return ast.call(n)
