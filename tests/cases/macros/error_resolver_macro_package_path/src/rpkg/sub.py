__tpy__ = {"mod": "macro"}
# `q_id(x)` answers the calling module's `ident(x)`.
from tpyc.macro_api import resolver_macro


@resolver_macro
def q_id(ctx, x):
    return ctx.function("ident")
