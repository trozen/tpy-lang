__tpy__ = {"mod": "macro"}
# The misuse macro(s) this case calls.
from tpyc.macro_api import ast, call_macro, types


@call_macro
def yields(ctx):
    """A helper body holding a `yield` the macro wrote."""
    return ast.call(ctx.emit_function("yg", [], types.void,
                                      ast.quote("yield 1")))
