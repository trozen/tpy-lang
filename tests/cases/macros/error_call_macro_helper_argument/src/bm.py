__tpy__ = {"mod": "macro"}
# The misuse macro(s) this case calls.
from tpyc.macro_api import ast, call_macro, types


@call_macro
def helper_paste(ctx, a=None):
    """A helper body holding the call's argument."""
    return ast.call(ctx.emit_function("hp", [], types.int32,
                                      [ast.return_(a.expr)]))
