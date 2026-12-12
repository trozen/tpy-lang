__tpy__ = {"mod": "macro"}
# The misuse macro(s) this case calls.
from tpyc.macro_api import ast, call_macro


@call_macro
def handle_label(ctx, a=None):
    """A generated name as the keyword of a call that is not a helper's."""
    return ast.call(ctx.caller_ref("target"), [],
                    kwargs={ast.fresh_tmp("v"): a.expr})
