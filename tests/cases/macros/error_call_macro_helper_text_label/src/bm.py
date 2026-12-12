__tpy__ = {"mod": "macro"}
# The misuse macro(s) this case calls.
from tpyc.macro_api import ast, call_macro, types


@call_macro
def helper_label(ctx, a=None):
    """A helper keyword spelled as text."""
    v = ast.fresh_tmp("v")
    h = ctx.emit_function("hl", [(v, types.int32)], types.int32,
                          [ast.return_(ast.name(v))])
    return ast.call(h, [], kwargs={"v": a.expr})
