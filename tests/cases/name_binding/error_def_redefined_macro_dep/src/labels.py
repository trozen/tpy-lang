__tpy__ = {"mod": "macro"}
# `label()` expands to `dep.label()`; `dep` is loaded through `macro_deps`.
from tpyc.macro_api import ast, call_macro, macro_deps

macro_deps("dep")


@call_macro
def label(ctx=None):
    return ast.method_call(ctx.module("dep"), "label", [])
