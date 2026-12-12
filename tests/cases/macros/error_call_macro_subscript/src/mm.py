__tpy__ = {"mod": "macro"}
# `m_id(x)` expands to `x`.
from tpyc.macro_api import call_macro


@call_macro
def m_id(ctx, a=None):
    return a.expr
