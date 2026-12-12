__tpy__ = {"mod": "macro"}
from tpyc.macro_api import ast, call_macro, macro_deps

macro_deps("dep_a")


@call_macro
def label_a(ctx=None):
    # Under CPython the call runs this body (ctx is None); compiled, it
    # expands to `dep_a.label()`.
    if ctx is None:
        import dep_a
        return dep_a.label()
    return ast.method_call(ctx.module("dep_a"), "label", [])
