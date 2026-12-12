__tpy__ = {"mod": "macro"}
# The misuse macro(s) this case calls.
from tpyc.macro_api import ast, call_macro


@call_macro
def undeclared_module(ctx):
    return ast.method_call(ctx.module("ndep_missing"), "f", [])
