__tpy__ = {"mod": "macro"}
# `inner` answers an address-taking function; `outer` the plain `take`.
from tpyc.macro_api import resolver_macro


@resolver_macro
def inner(ctx, x):
    return ctx.function("bump")


@resolver_macro
def outer(ctx, x):
    return ctx.function("take")
