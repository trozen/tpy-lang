__tpy__ = {"mod": "macro"}
# The misuse macro(s) this case calls.
from tpyc.macro_api import ast, call_macro, types


@call_macro
def five(ctx):
    return ast.call(ctx.emit_function("five", [], types.int32,
                                      [ast.return_(ast.int_lit(5))]))
