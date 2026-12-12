__tpy__ = {"mod": "macro"}
# The misuse macro(s) this case calls.
from tpyc.macro_api import ast, call_macro, types

_kept: dict = {}


@call_macro
def kept_helper(ctx):
    """A helper handle kept from an earlier call."""
    if "h" not in _kept:
        _kept["h"] = ctx.emit_function("kh", [], types.int32,
                                       [ast.return_(ast.int_lit(1))])
    return ast.call(_kept["h"])
