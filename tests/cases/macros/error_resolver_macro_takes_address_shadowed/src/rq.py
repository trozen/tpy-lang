__tpy__ = {"mod": "macro"}
# A resolver answering the caller's `bump`.
from tpyc.macro_api import resolver_macro


@resolver_macro
def q_bump(ctx, x):
    """`bump(x)`: a target that takes its argument by address."""
    return ctx.function("bump")
