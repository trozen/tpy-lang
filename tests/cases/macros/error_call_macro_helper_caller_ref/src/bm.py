__tpy__ = {"mod": "macro"}
# The misuse macro(s) this case calls.
from tpyc.macro_api import ast, call_macro, types


@call_macro
def helper_caller_ref(ctx):
    """A helper body holding a caller reference."""
    return ast.call(ctx.emit_function("hc", [], types.int32,
                                      [ast.return_(ctx.caller_ref("G"))]))
