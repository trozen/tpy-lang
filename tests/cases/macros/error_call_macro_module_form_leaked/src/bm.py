__tpy__ = {"mod": "macro"}
# The misuse macro(s) this case calls.
from tpyc.macro_api import ast, call_macro, macro_deps

macro_deps("bdep")

_kept: dict = {}


@call_macro
def save_form(ctx):
    """Keeps a module form for another macro module to use."""
    _kept["form"] = ctx.module("bdep")
    return ast.int_lit(1)
