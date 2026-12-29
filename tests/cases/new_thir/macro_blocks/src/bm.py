__tpy__ = {"mod": "macro"}
# Macros that give statements. Under CPython each is a function that does the same: its first
# argument stands where the context does.
from tpyc.macro_api import CallMacroContext, ast, call_macro


@call_macro
def show(ctx, x=None):
    if not isinstance(ctx, CallMacroContext):
        print(ctx)
        return
    return ast.block(ast.quote("p(X)", names={"p": ctx.caller_ref("print"), "X": ctx.bind(x)}))


@call_macro
def pair(ctx, x=None, y=None):
    """Prints both, the first one last."""
    if not isinstance(ctx, CallMacroContext):
        print(x)
        print(ctx)
        return
    return ast.block(ast.quote("p(Y)\np(X)", names={
        "p": ctx.caller_ref("print"), "X": ctx.bind(x), "Y": ctx.bind(y)}))


@call_macro
def nothing(ctx, x=None):
    if not isinstance(ctx, CallMacroContext):
        return
    ctx.bind(x)
    return ast.block([])


@call_macro
def same(ctx, x=None):
    if not isinstance(ctx, CallMacroContext):
        return ctx
    return ast.block([], ctx.bind(x))


@call_macro
def clamp(ctx, x=None):
    if not isinstance(ctx, CallMacroContext):
        return min(ctx, 10)
    v = ast.fresh_tmp("v")
    return ast.block(ast.quote("v = X\nif v > 10:\n    v = 10",
                               names={"v": v, "X": ctx.bind(x)}), ast.name(v))


@call_macro
def is_small(ctx, x=None):
    """What it gives is a chained comparison."""
    if not isinstance(ctx, CallMacroContext):
        return 0 < ctx + 1 < 10
    return ast.block([], ast.quote_expr("0 < X + 1 < 10", names={"X": ctx.bind(x)}))


@call_macro
def count(ctx, n=None):
    """Prints 0 and 2, as far as `n` goes."""
    if not isinstance(ctx, CallMacroContext):
        for i in range(ctx):
            if i in (0, 2):
                print(i)
        return
    return ast.block(ast.quote(
        "for i in r(N):\n    if i == 1:\n        continue\n    if i > 2:\n        break\n    p(i)",
        names={"i": ast.fresh_tmp("i"), "r": ctx.builtin("range"), "p": ctx.caller_ref("print"),
               "N": ctx.bind(n)}))


@call_macro
def halved(ctx, n=None):
    """How often `n` can be halved."""
    if not isinstance(ctx, CallMacroContext):
        return max(ctx, 1).bit_length() - 1
    v, k = ast.fresh_tmp("v"), ast.fresh_tmp("k")
    return ast.block(ast.quote("v = N\nk = 0\nwhile v > 1:\n    v = v // 2\n    k += 1",
                               names={"v": v, "k": k, "N": ctx.bind(n)}), ast.name(k))


@call_macro
def said(ctx, p=None, x=None):
    """Calls the function that it is given. A macro in another one cannot name it itself."""
    if not isinstance(ctx, CallMacroContext):
        ctx(p)
        return
    return ast.block(ast.quote("p(X)", names={"p": p.expr, "X": ctx.bind(x)}))


@call_macro
def show_twice(ctx, x=None):
    """Two blocks of another macro in one."""
    if not isinstance(ctx, CallMacroContext):
        print(ctx)
        print(ctx)
        return
    return ast.block(ast.quote("said(p, X)\nsaid(p, X)", names={
        "said": ctx.caller_ref("said"), "p": ctx.caller_ref("print"), "X": ctx.bind(x)}))


@call_macro
def shown_clamp(ctx, x=None):
    """The value of another macro is its own."""
    if not isinstance(ctx, CallMacroContext):
        print(ctx)
        return min(ctx, 10)
    x = ctx.bind(x)
    return ast.block(ast.quote("said(p, X)", names={
        "said": ctx.caller_ref("said"), "p": ctx.caller_ref("print"), "X": x}),
                     ast.call(ctx.caller_ref("clamp"), [x]))


@call_macro
def ended(ctx, s=None):
    """`s` with two marks behind it."""
    if not isinstance(ctx, CallMacroContext):
        return ctx + "!" + "?"
    v = ast.fresh_tmp("v")
    return ast.block(ast.quote("v = S + '!'\nv += '?'", names={"v": v, "S": ctx.bind(s)}),
                     ast.name(v))


@call_macro
def grow(ctx, s=None, n=None):
    """A second name of the text is printed after the text got longer."""
    if not isinstance(ctx, CallMacroContext):
        v = ctx
        for i in range(s):
            v += "ab"
            w = v
            v += "."
            print(w)
        print(v)
        return
    v, w = ast.fresh_tmp("v"), ast.fresh_tmp("w")
    return ast.block(ast.quote(
        "v = S\nfor i in r(N):\n    v += 'ab'\n    w = v\n    v += '.'\n    p(w)\np(v)",
        names={"v": v, "w": w, "i": ast.fresh_tmp("i"), "r": ctx.builtin("range"),
               "p": ctx.caller_ref("print"), "S": ctx.bind(s), "N": ctx.bind(n)}))


@call_macro
def longer_twice(ctx, s=None):
    """Reads the argument as it is written, not a variable that looks at it."""
    if not isinstance(ctx, CallMacroContext):
        print(ctx + "!")
        print(ctx + "?")
        return
    return ast.block(ast.quote("p(S + '!')\np(S + '?')", names={
        "p": ctx.caller_ref("print"), "S": s.expr}))
