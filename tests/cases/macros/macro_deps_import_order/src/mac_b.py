__tpy__ = {"mod": "macro"}
from tpyc.macro_api import ast, call_macro, macro_deps

macro_deps("dep_b")


@call_macro
def label_b(ctx=None):
    # Under CPython the call runs this body (ctx is None); compiled, it
    # expands to `dep_b.label()`.
    if ctx is None:
        import dep_b
        return dep_b.label()
    return ast.method_call(ctx.module("dep_b"), "label", [])
