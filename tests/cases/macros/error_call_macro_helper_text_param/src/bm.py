__tpy__ = {"mod": "macro"}
# The misuse macro(s) this case calls.
from tpyc.macro_api import ast, call_macro, types


@call_macro
def text_param(ctx):
    """A helper parameter spelled as text."""
    return ast.call(ctx.emit_function("tp", [("n", types.int32)], types.int32,
                                      [ast.return_(ast.int_lit(1))]),
                    [ast.int_lit(1)])
