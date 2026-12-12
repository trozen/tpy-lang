__tpy__ = {"mod": "macro"}
# The misuse macro(s) this case calls.
from tpyc.macro_api import ast, call_macro


@call_macro
def no_builtin(ctx):
    return ast.call(ctx.builtin("no_such_builtin"), [])
