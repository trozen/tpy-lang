__tpy__ = {"mod": "macro"}
# Call macros naming builtins through ctx.builtin, whatever the caller
# binds (and helpers: one named like another module's, one printing, one
# reading a local it binds). Each has a CPython
# fallback computing the same value.
from tpyc.macro_api import CallMacroContext, ast, call_macro, macro_deps, types

macro_deps(("nstar", "val22"))


@call_macro
def say(ctx=None, x=None):
    if not isinstance(ctx, CallMacroContext):
        return print(ctx)
    return ast.call(ctx.builtin("print"), [x.expr])


@call_macro
def count(ctx=None, a=None):
    if not isinstance(ctx, CallMacroContext):
        return len(ctx)
    return ast.call(ctx.builtin("len"), [a.expr])


@call_macro
def is_list(ctx, a=None):
    if not isinstance(ctx, CallMacroContext):
        return isinstance(ctx, list)
    return ast.call(ctx.builtin("isinstance"), [a.expr, ctx.builtin("list")])


@call_macro
def call_bool(ctx=None, a=None):
    if not isinstance(ctx, CallMacroContext):
        return bool(ctx)
    return ast.call(ctx.builtin("bool"), [a.expr])


@call_macro
def call_str(ctx=None, a=None):
    if not isinstance(ctx, CallMacroContext):
        return str(ctx)
    return ast.call(ctx.builtin("str"), [a.expr])


@call_macro
def call_min(ctx=None, a=None, b=None):
    if not isinstance(ctx, CallMacroContext):
        return min(ctx, a)
    return ast.call(ctx.builtin("min"), [a.expr, b.expr])


@call_macro
def make_list(ctx=None, a=None):
    if not isinstance(ctx, CallMacroContext):
        return list(ctx)
    return ast.call(ctx.builtin("list"), [a.expr])


@call_macro
def make_dict(ctx=None):
    if not isinstance(ctx, CallMacroContext):
        return dict()
    return ast.call(ctx.builtin("dict"), [])


@call_macro
def call_range(ctx=None):
    """`[i for i in range(3)]`."""
    if not isinstance(ctx, CallMacroContext):
        return [i for i in range(3)]
    return ast.quote_expr("[i for i in R(3)]",
                          names={"i": ast.fresh_tmp("i"),
                                 "R": ctx.builtin("range")})


@call_macro
def call_enum(ctx=None, a=None):
    """`[i + x for i, x in enumerate(a)]`."""
    if not isinstance(ctx, CallMacroContext):
        return [i + x for i, x in enumerate(ctx)]
    return ast.quote_expr("[i + x for i, x in E(a)]",
                          names={"i": ast.fresh_tmp("i"),
                                 "x": ast.fresh_tmp("x"),
                                 "E": ctx.builtin("enumerate"), "a": a.expr})


@call_macro
def firstof(ctx=None, e=None):
    """`max([e for x in range(1)])`, built with the builders."""
    if not isinstance(ctx, CallMacroContext):
        return max([ctx for x in range(1)])
    comp = ast.list_comprehension(e.expr, ast.comprehension_generator(
        ast.fresh_tmp("x"), ast.call(ctx.builtin("range"), [ast.int_lit(1)])))
    return ast.call(ctx.builtin("max"), [comp])


@call_macro
def read_b(ctx=None):
    """A helper named `read`, like `nmh.read_a`'s, from another module."""
    if not isinstance(ctx, CallMacroContext):
        import nstar
        return nstar.val22()
    body = ast.quote("return d.val22()", names={"d": ctx.module("nstar")})
    return ast.call(ctx.emit_function("read", [], types.int32, body))


@call_macro
def walrus_header(ctx, a=None):
    """`t = v + 1; if t > 0: return t` in a helper (a macro builds no
    `:=`: an assignment binds the generated name)."""
    if not isinstance(ctx, CallMacroContext):
        return ctx + 1 if ctx + 1 > 0 else 0
    v, t = ast.fresh_tmp("v"), ast.fresh_tmp("t")
    body = ast.quote("t = v + 1\nif t > 0:\n    return t\nreturn 0",
                     names={"t": t, "v": v})
    return ast.call(ctx.emit_function("wh", [(v, types.int32)], types.int32,
                                      body), [a.expr])


@call_macro
def helper_print(ctx, a=None):
    """A helper printing through the builtin `print`."""
    if not isinstance(ctx, CallMacroContext):
        print("helpers builtin", ctx)
        return 0
    v = ast.fresh_tmp("v")
    body = ast.quote("P('helpers builtin', v)\nreturn 0",
                     names={"P": ctx.builtin("print"), "v": v})
    return ast.call(ctx.emit_function("hpr", [(v, types.int32)], types.int32,
                                      body), [a.expr])
