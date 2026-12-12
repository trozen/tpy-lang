__tpy__ = {"mod": "macro"}
# The misuse macro(s) this case calls.
from tpyc.macro_api import ast, call_macro, types


@call_macro
def catch_builtin(ctx):
    """A helper catching the builtin ValueError."""
    body = ast.quote("try:\n    return 1\nexcept E:\n    return 0",
                     names={"E": ctx.builtin("ValueError")})
    return ast.call(ctx.emit_function("cb", [], types.int32, body))
