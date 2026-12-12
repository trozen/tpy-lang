__tpy__ = {"mod": "macro"}
# The misuse macro(s) this case calls.
from tpyc.macro_api import ast, call_macro


@call_macro
def fresh_text(ctx):
    return ast.str_lit(f"{ast.fresh_tmp('x')}")
