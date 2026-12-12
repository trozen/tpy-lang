__tpy__ = {"mod": "macro"}
# A helper called with a keyword labelled by another helper's parameter.
from tpyc.macro_api import ast, call_macro, types


@call_macro
def wrong_label(ctx, a=None):
    v, w = ast.fresh_tmp("v"), ast.fresh_tmp("w")
    h1 = ctx.emit_function("h1", [(v, types.int32)], types.int32,
                           [ast.return_(ast.name(v))])
    ctx.emit_function("h2", [(w, types.int32)], types.int32,
                      [ast.return_(ast.name(w))])
    return ast.call(h1, [], kwargs={w: a.expr})
