__tpy__ = {"mod": "macro"}
# Macros whose steps store what they are given. Under CPython each is a function that does the same:
# its first argument stands where the context does.
from tpyc.macro_api import CallMacroContext, ast, call_macro


@call_macro
def marked(ctx, s=None):
    """Gives the text with a mark and prints it."""
    if not isinstance(ctx, CallMacroContext):
        v = ctx + "?"
        print(v)
        return v
    v = ast.fresh_tmp("v")
    return ast.block(ast.quote("v = S\nv += '?'\np(v)", names={
        "v": v, "p": ctx.caller_ref("print"), "S": s.expr}), ast.name(v))


@call_macro
def peek(ctx, s=None):
    """Prints the text with two marks, and then as it is."""
    if not isinstance(ctx, CallMacroContext):
        print(ctx + "?")
        print(ctx + "!")
        print(ctx)
        return
    v, w = ast.fresh_tmp("v"), ast.fresh_tmp("w")
    return ast.block(ast.quote("v = S\nw = S\nv += '?'\nw += '!'\np(v)\np(w)\np(X)", names={
        "v": v, "w": w, "p": ctx.caller_ref("print"), "S": s.expr, "X": ctx.bind(s)}))
