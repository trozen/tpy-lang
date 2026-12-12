__tpy__ = {"mod": "macro"}
# A macro using a module form another macro module kept.
from tpyc.macro_api import ast, call_macro

import bm


@call_macro
def use_form(ctx):
    return ast.method_call(bm._kept["form"], "val", [])
