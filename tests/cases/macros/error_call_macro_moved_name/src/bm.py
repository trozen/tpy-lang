__tpy__ = {"mod": "macro"}
# The misuse macro(s) this case calls.
from tpyc.macro_api import ast, call_macro


@call_macro
def moved_body(ctx, a=None):
    """The pasted lambda's body, outside the lambda."""
    return ast.clone(a.expr.body)
