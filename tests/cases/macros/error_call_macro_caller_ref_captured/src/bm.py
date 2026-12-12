__tpy__ = {"mod": "macro"}
# The misuse macro(s) this case calls.
from tpyc.macro_api import ast, call_macro


@call_macro
def captured_ref(ctx, a=None):
    """The pasted comprehension's element replaced by a caller reference to
    a name the comprehension binds."""
    e = ast.clone(a.expr)
    e.element_expr = ctx.caller_ref("sink")
    return e
