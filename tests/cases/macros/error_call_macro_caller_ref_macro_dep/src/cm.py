__tpy__ = {"mod": "macro"}
# A macro naming `bdep` through ctx.caller_ref(), a name only its macro_deps
# binds.
from tpyc.macro_api import ast, call_macro, macro_deps

macro_deps("bdep")


@call_macro
def peek(ctx):
    return ast.method_call(ctx.caller_ref("bdep"), "target", [ast.int_lit(1)])
