__tpy__ = {"mod": "macro"}
# Call macros emitting helpers: parameters and locals are generated names,
# caller values arrive as arguments, keywords are labelled by a parameter's
# handle. Each has a CPython fallback computing the same value.
from tpyc.macro_api import CallMacroContext, ast, call_macro, macro_deps, types

macro_deps("ndep")

_body = None


@call_macro
def cached_read(ctx=None):
    """A helper body built once, with a module form, emitted per call."""
    global _body
    if not isinstance(ctx, CallMacroContext):
        import ndep
        return ndep.val()
    if _body is None:
        _body = ast.quote("return d.val()", names={"d": ctx.module("ndep")})
    return ast.call(ctx.emit_function("cread", [], types.int32, _body))


@call_macro
def nested_read(ctx=None):
    """A helper defining a nested function of its own."""
    if not isinstance(ctx, CallMacroContext):
        import ndep
        return ndep.val()
    body = ast.quote("def inner() -> int32:\n    return d.val()\nreturn inner()",
                     names={"inner": ast.fresh_tmp("inner"),
                            "d": ctx.module("ndep")})
    return ast.call(ctx.emit_function("nread", [], types.int32, body))


@call_macro
def read_a(ctx=None):
    """A helper named `read`, like `nmb.read_b`'s, from another module."""
    if not isinstance(ctx, CallMacroContext):
        import ndep
        return ndep.val()
    body = ast.quote("return d.val()", names={"d": ctx.module("ndep")})
    return ast.call(ctx.emit_function("read", [], types.int32, body))


@call_macro
def emit_a(ctx=None, x=None):
    if not isinstance(ctx, CallMacroContext):
        return ctx + 1
    n = ast.fresh_tmp("n")
    h = ctx.emit_function("a", [(n, types.int32)], types.int32, [
        ast.return_(ast.binop(ast.name(n), "+", ast.int_lit(1)))])
    return ast.call(h, [x.expr])


@call_macro
def emit_b(ctx=None, x=None):
    if not isinstance(ctx, CallMacroContext):
        return ctx + 2
    n = ast.fresh_tmp("n")
    h = ctx.emit_function("b", [(n, types.int32)], types.int32, [
        ast.return_(ast.binop(ast.name(n), "+", ast.int_lit(2)))])
    return ast.call(h, [x.expr])


@call_macro
def inc_fn(ctx=None):
    """The helper itself as a value."""
    if not isinstance(ctx, CallMacroContext):
        return lambda v: v + 1
    x = ast.fresh_tmp("x")
    h = ctx.emit_function("inc_cb", [(x, types.int32)], types.int32, [
        ast.return_(ast.binop(ast.name(x), "+", ast.int_lit(1)))])
    return ast.name(h)


@call_macro
def h_roll(ctx=None, ok=None):
    """A refused emission records nothing: the good one is the only
    definition of `roll`."""
    if not isinstance(ctx, CallMacroContext):
        return 7
    try:
        ctx.emit_function("roll", [], types.int32,
                          [ast.return_(ast.name("illegal"))])
    except Exception:
        pass
    return ast.call(ctx.emit_function("roll", [], types.int32,
                                      [ast.return_(ast.int_lit(7))]))


def _identity(ctx):
    v = ast.fresh_tmp("v")
    return v, ctx.emit_function("identity", [(v, types.int32)], types.int32, [
        ast.return_(ast.binop(ast.name(v), "+", ast.int_lit(1)))])


@call_macro
def kw_call(ctx, arg=None):
    """`identity(v=arg)` built with ast.call."""
    if not isinstance(ctx, CallMacroContext):
        return ctx + 1
    v, h = _identity(ctx)
    return ast.call(h, [], kwargs={v: arg.expr})


@call_macro
def kw_quote(ctx, arg=None):
    """`identity(v=arg)` written in a quote."""
    if not isinstance(ctx, CallMacroContext):
        return ctx + 1
    v, h = _identity(ctx)
    return ast.quote_expr("h(v=a)", names={"h": h, "v": v, "a": arg.expr})


@call_macro
def kw_collision(ctx=None):
    """A helper local `k` passed as `ndep.fk(k=k)`: the keyword is the
    callee's, the value the local."""
    if not isinstance(ctx, CallMacroContext):
        import ndep
        return ndep.fk(k=5)
    body = ast.quote("k = 5\nreturn d.fk(k=k)",
                     names={"k": ast.fresh_tmp("k"), "d": ctx.module("ndep")})
    return ast.call(ctx.emit_function("kwc", [], types.int32, body))


@call_macro
def multi_assign(ctx=None):
    """`a = b = 5; return a + b` in a helper (the parser's own temporary)."""
    if not isinstance(ctx, CallMacroContext):
        return 10
    body = ast.quote("a = b = 5\nreturn a + b\n",
                     names={"a": ast.fresh_tmp("a"), "b": ast.fresh_tmp("b")})
    return ast.call(ctx.emit_function("ma", [], types.int32, body))


@call_macro
def sum_pairs(ctx=None, xs=None):
    """A helper's `for a, b in xs` loop."""
    if not isinstance(ctx, CallMacroContext):
        return sum(a + b for a, b in ctx)
    p, s, a, b = (ast.fresh_tmp(h) for h in ("xs", "s", "a", "b"))
    body = ast.quote("s = 0\nfor a, b in xs:\n    s = s + a + b\nreturn s\n",
                     names={"xs": p, "s": s, "a": a, "b": b})
    h = ctx.emit_function("sump", [(p, types.list(types.tuple(
        [types.int32, types.int32])))], types.int32, body)
    return ast.call(h, [xs.expr])


@call_macro
def outer_five(ctx=None):
    """`inner(five())`: a helper call handed to another macro of the own
    module."""
    if not isinstance(ctx, CallMacroContext):
        return 5
    h = ctx.emit_function("five", [], types.int32, [ast.return_(ast.int_lit(5))])
    return ast.method_call(ctx.module(), "inner", [ast.call(h, [])])


@call_macro
def inner(ctx, a=None):
    if not isinstance(ctx, CallMacroContext):
        return ctx
    return a.expr


# -- except / raise forms in helper bodies --------------------------------

def _try7(ctx, name, src, names):
    return ast.call(ctx.emit_function(name, [], types.int32,
                                      ast.quote(src, names=names)))


@call_macro
def exc_builtin(ctx=None):
    """`raise E()` / `except E:` with E the builtin ValueError."""
    if not isinstance(ctx, CallMacroContext):
        return 7
    return _try7(ctx, "eb", "try:\n    raise E()\nexcept E:\n    return 7\n"
                 "return 0", {"E": ctx.builtin("ValueError")})


@call_macro
def exc_dep_name(ctx=None):
    """`except E:` with E a member of the dependency's module form."""
    if not isinstance(ctx, CallMacroContext):
        return 7
    return _try7(ctx, "edn", "try:\n    raise d.MyError('e')\nexcept E:\n"
                 "    return 7\nreturn 0",
                 {"d": ctx.module("ndep"),
                  "E": ast.field_access(ctx.module("ndep"), "MyError")})


@call_macro
def exc_dep_path(ctx=None):
    """`except d.DepErr as e:` with `d` the module form."""
    if not isinstance(ctx, CallMacroContext):
        return 1
    return _try7(ctx, "edp", "try:\n    raise d.DepErr('e')\nexcept d.DepErr "
                 "as e:\n    return 1\nreturn 0",
                 {"d": ctx.module("ndep"), "e": ast.fresh_tmp("e")})


@call_macro
def exc_built(ctx=None):
    """The builder twin of `exc_builtin`: ast.raise_ / ast.except_handler
    with the builtin form, and with the dependency's class."""
    if not isinstance(ctx, CallMacroContext):
        return 14
    out = []
    for name, err in (("xb", ctx.builtin("ValueError")),
                      ("xd", ast.field_access(ctx.module("ndep"), "MyError"))):
        body = [ast.try_([ast.raise_(err, [ast.str_lit("e")])],
                         [ast.except_handler(err, ast.fresh_tmp("e"),
                                             [ast.return_(ast.int_lit(7))])]),
                ast.return_(ast.int_lit(0))]
        out.append(ast.call(ctx.emit_function(name, [], types.int32, body)))
    return ast.binop(out[0], "+", out[1])


@call_macro
def checked(ctx, a=None):
    """A helper raising the builtin ValueError on a negative argument."""
    if not isinstance(ctx, CallMacroContext):
        if ctx < 0:
            raise ValueError("neg")
        return ctx
    v = ast.fresh_tmp("v")
    body = ast.quote("if v < 0:\n    raise VE('neg')\nreturn v",
                     names={"v": v, "VE": ctx.builtin("ValueError")})
    return ast.call(ctx.emit_function("checked", [(v, types.int32)],
                                      types.int32, body), [a.expr])


@call_macro
def safe_div(ctx=None, a=None, b=None):
    """`x // y`, 0 on ZeroDivisionError (bound `as e`)."""
    if not isinstance(ctx, CallMacroContext):
        try:
            return ctx // a
        except ZeroDivisionError:
            return 0
    px, py, pe = ast.fresh_tmp("x"), ast.fresh_tmp("y"), ast.fresh_tmp("e")
    body = ast.quote("try:\n    return x // y\nexcept Z as e:\n    return 0\n",
                     names={"x": px, "y": py, "e": pe,
                            "Z": ctx.builtin("ZeroDivisionError")})
    h = ctx.emit_function("sdiv", [(px, types.int32), (py, types.int32)],
                          types.int32, body)
    return ast.call(h, [a.expr, b.expr])


@call_macro
def do_raise(ctx=None):
    """A helper whose only statement raises the builtin ValueError."""
    if not isinstance(ctx, CallMacroContext):
        raise ValueError("bad")
    body = ast.quote("raise ValueError('bad')\n",
                     names={"ValueError": ctx.builtin("ValueError")})
    return ast.call(ctx.emit_function("dr", [], types.void, body), [])



@call_macro
def lend(ctx, a=None):
    """A helper returning its parameter: a borrow of the caller's value."""
    if not isinstance(ctx, CallMacroContext):
        return ctx
    v = ast.fresh_tmp("v")
    t = types.list(types.int32)
    h = ctx.emit_function("lend", [(v, t)], t,
                          ast.quote("return v", names={"v": v}))
    return ast.call(h, [a.expr])
