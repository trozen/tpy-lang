__tpy__ = {"mod": "macro"}
# The misuse macro(s) this case calls.
from tpyc.macro_api import ast, call_macro


@call_macro
def bind_literal(ctx, a=None):
    """A comprehension variable spelled as text in a quote."""
    e = ast.quote_expr("[0 for t in [1, 2]]")
    e.element_expr = a.expr
    return e
