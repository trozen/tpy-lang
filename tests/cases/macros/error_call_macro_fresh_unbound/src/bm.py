__tpy__ = {"mod": "macro"}
# The misuse macro(s) this case calls.
from tpyc.macro_api import ast, call_macro


@call_macro
def unbound_fresh(ctx):
    return ast.name(ast.fresh_tmp("x"))
