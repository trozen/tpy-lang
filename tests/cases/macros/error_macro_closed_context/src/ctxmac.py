__tpy__ = {"mod": "macro"}
from tpyc.macro_api import ast, call_macro

KEPT = []


@call_macro
def first(ctx):
    KEPT.append(ctx)
    return ast.int_lit(1)


@call_macro
def second(ctx):
    KEPT[0].warning("from the first call")
    return ast.int_lit(2)
