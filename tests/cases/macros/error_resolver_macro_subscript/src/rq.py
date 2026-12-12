__tpy__ = {"mod": "macro"}
# A resolver answering the caller's `target`.
from tpyc.macro_api import resolver_macro


@resolver_macro
def pick(ctx, x):
    return ctx.function("target")
